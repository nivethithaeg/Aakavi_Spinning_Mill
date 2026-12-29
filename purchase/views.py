from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Q, Sum
from django.forms import modelform_factory
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from core import stock
from core.exports import export
from core.forms import formfield_callback, style
from core.grouping import by_name, grouped_page, only_name
from core.models import full_control, has_perm, user_unit_ids
from core.names import name_dropdown
from spinning.counts import count_dropdown
from core.views import add_option, need
from doubling.views import between_dates, my_units, unit_no

from .models import Item, PurchaseCategory, PurchaseOrder, Supplier

FIELDS = ["unit", "date", "supplier", "item", "description", "quantity", "bag", "rate", "gst_percent", "category", "packaging_material",
          "count", "invoice_number", "remarks"]
COLUMNS = [("Date", "date"), ("Unit", "unit_id"), ("Supplier Name", "supplier_id"), ("Invoice Number", "invoice_number"),
           ("Category", "category_id"), ("Packaging Material", "packaging_material"), ("Count", "count"), ("Item Name", "item_id"), ("Description", "description"), ("Quantity", "quantity"),
           ("Bag", "bag"), ("Rate", "rate"), ("GST (%)", "gst_percent"), ("Total Payment", "total_payment"), ("Remarks", "remarks")]
LISTS = {"supplier": Supplier, "item": Item, "category": PurchaseCategory}


def records(request):
    return PurchaseOrder.objects.filter(unit__pk__in=user_unit_ids(request.user))


def purchase_list(request):
    need(request, "purchase")
    g, qs = request.GET, records(request)
    q = g.get("q", "").strip()
    if q:
        qs = qs.filter(Q(supplier__name__icontains=q) | Q(item__name__icontains=q) | Q(invoice_number__icontains=q)
                       | Q(description__icontains=q) | Q(remarks__icontains=q))
    qs = between_dates(qs, g)
    for name in ("unit", "category", "item"):
        if g.get(name):
            qs = qs.filter(**{f"{name}_id": g[name]})
    qs = only_name(qs, "supplier_id", request)
    if g.get("export"):
        return export(g["export"], "Purchase Orders", [c[0] for c in COLUMNS],
                      [[unit_no(o.unit_id) if c[1] == "unit_id" else getattr(o, c[1]) for c in COLUMNS] for o in by_name(qs, "supplier_id", oldest_first=bool(g.get("name")))[:20000]])
    params = g.copy()
    params.pop("page", None)
    page = grouped_page(qs, "supplier_id", g.get("page"), oldest_first=bool(g.get("name")))
    categories = list(PurchaseCategory.objects.all())
    tones = {c.name: i % 5 for i, c in enumerate(categories)}      # each category keeps one colour
    for o in page:
        o.unit_no, o.tone = unit_no(o.unit_id), tones.get(o.category_id, 0)
    totals = qs.aggregate(payment=Sum("total_payment"), bag=Sum("bag"))
    return render(request, "purchase/list.html", {
        "title": "Purchase Orders", "page": page, "query": params.urlencode(), "totals": totals,
        "units": [(u.code, unit_no(u.code)) for u in my_units(request)], "categories": categories, "items": Item.objects.all(),
        "can_edit": has_perm(request.user, "purchase", "edit"), "can_delete": full_control(request.user),
    })


def purchase_form(request, pk=None):
    need(request, "purchase", "edit")
    obj = get_object_or_404(records(request), pk=pk) if pk else None
    Form = modelform_factory(PurchaseOrder, fields=FIELDS, formfield_callback=formfield_callback)
    form = count_dropdown(name_dropdown(style(Form(request.POST or None, instance=obj)), "supplier", model=Supplier), "count")
    form.fields["count"].help_text = "Needed for the categories Single yarn stock and Double yarn stock"
    form.fields["unit"].queryset = my_units(request)
    form.fields["unit"].label_from_instance = lambda u: unit_no(u.code)
    if request.method == "POST" and form.is_valid() and stock.allowed(request, form):
        rec = form.save()
        stock.saved(request, form, rec)
        messages.success(request, f"Saved: {rec}. Total payment Rs {rec.total_payment:,.2f}.")
        return redirect("purchase_list")
    return render(request, "purchase/form.html", {"form": form, "title": f"{'Edit' if pk else 'New'} Purchase Order"})


@require_POST
def purchase_delete(request, pk):
    need(request, "purchase", "edit")
    if not full_control(request.user):
        raise PermissionDenied("Only the owner or administrator can delete.")
    rec = get_object_or_404(records(request), pk=pk)
    label = str(rec)
    short = stock.after_delete(rec)
    rec.delete()
    messages.success(request, f"Deleted: {label}.")
    for text in short:
        messages.warning(request, text)
    return redirect("purchase_list")


@require_POST
def option_add(request, kind):
    need(request, "purchase", "edit")
    return add_option(request, LISTS[kind])
