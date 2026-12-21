from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Q, Sum
from django.forms import modelform_factory
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from core.exports import export
from core.forms import formfield_callback, style
from core.grouping import by_name, grouped_page, name_key, only_name
from core.menu import PAGES
from core.models import Unit, full_control, has_perm, user_unit_ids
from core.views import add_option
from doubling.views import unit_no
from core.names import name_dropdown
from spinning.counts import count_dropdown, count_names

from .models import SalesCategory, SalesRecord

FORM_FIELDS = ["date", "unit", "name", "invoice", "phone_number", "count", "kgs", "bags", "rate", "cgst_percent", "sgst_percent",
               "payment_terms_status", "category"]
COLUMNS = [("Invoice Date", "date"), ("Unit", "unit_id"), ("Name", "name"), ("Invoice Number", "invoice"), ("Phone Number", "phone_number"),
           ("Count", "count"), ("Kgs", "kgs"), ("Bags", "bags"), ("Rate", "rate"), ("Basic Amount", "basic_amount"), ("CGST %", "cgst_percent"),
           ("SGST %", "sgst_percent"), ("CGST Rs", "cgst"), ("SGST Rs", "sgst"), ("Total Amount", "total_amount"), ("Category", "category_id"),
           ("Payment Terms Status", "payment_terms_status")]


def need(request, level="view"):
    if not has_perm(request.user, "sales", level):
        raise PermissionDenied(f"You do not have {level} access to sales.")


def page(request, slug):
    """Menu entries whose page has not been built yet."""
    if slug not in PAGES:
        raise Http404
    label, module = PAGES[slug]
    if not has_perm(request.user, module):
        raise PermissionDenied(f"You do not have access to {label}.")
    return render(request, "sales/not_ready.html", {"title": label})


def sales_list(request):
    need(request)
    g, qs = request.GET, SalesRecord.objects.all()
    q = g.get("q", "").strip()
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(invoice__icontains=q) | Q(phone_number__icontains=q) | Q(count__icontains=q))
    for param, lookup in (("date_from", "date__gte"), ("date_to", "date__lte")):
        try:
            day = parse_date(g.get(param, ""))
        except ValueError:
            day = None
        if day:
            qs = qs.filter(**{lookup: day})
    if g.get("category"):
        qs = qs.filter(category_id=g["category"])
    if g.get("unit"):
        qs = qs.filter(unit__isnull=True) if g["unit"] == "none" else qs.filter(unit_id=g["unit"])
    if g.get("payment"):
        qs = qs.filter(payment_terms_status=g["payment"])
    if g.get("count"):
        qs = qs.filter(count__iexact=g["count"].strip())
    qs = only_name(qs, "name", request)
    if g.get("export"):
        return export(g["export"], "Sales Record", [c[0] for c in COLUMNS],
                      [[unit_no(o.unit_id or "") if c[1] == "unit_id" else getattr(o, c[1]) for c in COLUMNS] for o in by_name(qs, "name", oldest_first=bool(g.get("name")))[:20000]])
    params = g.copy()
    params.pop("page", None)
    page = grouped_page(qs, "name", g.get("page"), oldest_first=bool(g.get("name")))
    for o in page:
        o.unit_no = unit_no(o.unit_id or "")
    return render(request, "sales/list.html", {
        "title": "Sales Record", "page": page, "units": [(u.code, unit_no(u.code)) for u in Unit.objects.filter(active=True).order_by("code")],
        "query": params.urlencode(),
        "totals": qs.aggregate(kgs=Sum("kgs"), bags=Sum("bags"), basic=Sum("basic_amount"),
                               total=Sum("total_amount")),
        "categories": SalesCategory.objects.all(), "can_edit": has_perm(request.user, "sales", "edit"),
        # the count list, and counts typed in sales before Count became a dropdown
        "counts": sorted({*count_names(), *(c for c in SalesRecord.objects.values_list("count", flat=True).distinct() if c)},
                         key=str.casefold),
        "can_delete": full_control(request.user),
    })


def sales_form(request, pk=None):
    need(request, "edit")
    obj = get_object_or_404(SalesRecord, pk=pk) if pk else None
    Form = modelform_factory(SalesRecord, fields=FORM_FIELDS, formfield_callback=formfield_callback)
    form = name_dropdown(count_dropdown(style(Form(request.POST or None, instance=obj)), "count"), "name")
    units = Q(pk__in=user_unit_ids(request.user), active=True)
    form.fields["unit"].queryset = Unit.objects.filter(units | Q(code=obj.unit_id) if obj else units).order_by("code")
    form.fields["unit"].label_from_instance = lambda u: unit_no(u.code)
    if request.method == "POST" and form.is_valid():
        rec = form.save()
        messages.success(request, f"Saved: {rec}.")
        return redirect("sales_list")
    return render(request, "sales/form.html", {"form": form, "title": "Edit Sales Record" if pk else "New Sales Record",
                                               "phones": last_phones()})


def last_phones():
    """{name, whatever the capitals and spacing: its phone number in its latest Sales Record that has one}, for the
    form to fill the phone number when a name is chosen."""
    phones = {}
    for name, phone in SalesRecord.objects.exclude(phone_number="").order_by("-date", "-id").values_list("name", "phone_number"):
        phones.setdefault(name_key(name), phone)
    return phones


@require_POST
def sales_paid(request, pk):
    need(request, "edit")
    rec = get_object_or_404(SalesRecord, pk=pk)
    rec.payment_terms_status = SalesRecord.PAID
    rec.save()
    messages.success(request, f"{rec} marked as paid.")
    return redirect("sales_list")


@require_POST
def sales_delete(request, pk):
    need(request, "edit")
    if not full_control(request.user):
        raise PermissionDenied("Only the owner or administrator can delete.")
    rec = get_object_or_404(SalesRecord, pk=pk)
    label = str(rec)
    rec.delete()
    messages.success(request, f"Deleted: {label}.")
    return redirect("sales_list")


@require_POST
def category_add(request):
    need(request, "edit")
    return add_option(request, SalesCategory)
