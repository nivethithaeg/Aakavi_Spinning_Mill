from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.forms import modelform_factory
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from core import stock
from core.exports import export
from core.forms import formfield_callback, style
from core.models import Unit, full_control, has_perm, user_unit_ids
from core.views import add_option, need
from doubling.views import between_dates, my_units, unit_no

from spinning.counts import count_dropdown

from .models import Transfer, TransferCategory


def records(request):
    """Transfers sent from or received in the user's units."""
    ids = user_unit_ids(request.user)
    return Transfer.objects.filter(Q(from_unit__pk__in=ids) | Q(to_unit__pk__in=ids))


def all_units():
    return Unit.objects.filter(active=True).order_by("code")


def transfer_list(request):
    need(request, "transfers")
    g, qs = request.GET, records(request)
    if g.get("q", "").strip():
        qs = qs.filter(reason__icontains=g["q"].strip())
    qs = between_dates(qs, g)
    for name in ("from_unit", "to_unit", "category"):
        if g.get(name):
            qs = qs.filter(**{f"{name}_id": g[name]})
    if g.get("export"):
        return export(g["export"], "Transfers", ["Date", "From", "To", "Category", "Packaging Material", "Count", "Quantity", "Bags", "Reason"],
                      [[o.date, unit_no(o.from_unit_id), unit_no(o.to_unit_id), o.category_id, o.packaging_material, o.count, o.quantity,
                        o.bags, o.reason]
                       for o in qs[:20000]])
    params = g.copy()
    params.pop("page", None)
    page = Paginator(qs, 50).get_page(g.get("page"))
    for o in page:
        o.from_no, o.to_no = unit_no(o.from_unit_id), unit_no(o.to_unit_id)
    return render(request, "stock_transfer/list.html", {
        "title": "Transfers", "page": page, "query": params.urlencode(), "total": qs.aggregate(s=Sum("quantity"))["s"],
        "units": [(u.code, unit_no(u.code)) for u in all_units()], "categories": TransferCategory.objects.all(),
        "can_edit": has_perm(request.user, "transfers", "edit"), "can_delete": full_control(request.user),
    })


def transfer_form(request, pk=None):
    need(request, "transfers", "edit")
    obj = get_object_or_404(records(request), pk=pk) if pk else None
    Form = modelform_factory(Transfer, fields=["date", "from_unit", "to_unit", "category", "packaging_material", "count", "quantity", "bags", "reason"],
                             formfield_callback=formfield_callback)
    form = count_dropdown(style(Form(request.POST or None, instance=obj)), "count")
    form.fields["count"].help_text = form.fields["bags"].help_text = "For Single yarn stock and Double yarn stock"
    for name, units in (("from_unit", my_units(request)), ("to_unit", all_units())):
        form.fields[name].queryset = units
        form.fields[name].label_from_instance = lambda u: unit_no(u.code)
    if request.method == "POST" and form.is_valid() and stock.allowed(request, form):
        rec = form.save()
        stock.saved(request, form, rec)
        messages.success(request, f"Saved: {rec}, {rec.quantity.normalize():f} from unit {unit_no(rec.from_unit_id)} "
                                  f"to unit {unit_no(rec.to_unit_id)}.")
        return redirect("transfer_list")
    return render(request, "stock_transfer/form.html", {"form": form, "title": f"{'Edit' if pk else 'New'} Transfer"})


@require_POST
def transfer_delete(request, pk):
    need(request, "transfers", "edit")
    if not full_control(request.user):
        raise PermissionDenied("Only the owner or administrator can delete.")
    rec = get_object_or_404(records(request), pk=pk)
    label = str(rec)
    short = stock.after_delete(rec)
    rec.delete()
    messages.success(request, f"Deleted: {label}.")
    for text in short:
        messages.warning(request, text)
    return redirect("transfer_list")


@require_POST
def category_add(request):
    need(request, "transfers", "edit")
    return add_option(request, TransferCategory)
