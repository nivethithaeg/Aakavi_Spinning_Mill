from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.forms import modelform_factory
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from core.exports import export
from core.forms import formfield_callback, style
from core.grouping import by_name, grouped_page, only_name
from core.models import full_control, has_perm
from core.names import name_dropdown
from core.views import add_option, need
from doubling.views import (JobWorkPage, WastagePage, jobwork_delete, jobwork_form, jobwork_list, jobwork_wastage_delete,
                            jobwork_wastage_form, jobwork_wastage_list)

from spinning.models import YarnCount

from .models import ConversionRecord, ConversionWastage, PackagingMaterial
from .norms import CONVERSION_NORM
from .packaging import balances, known_names, name_key, with_pending

CONVERSION = JobWorkPage(
    ConversionRecord, "conversion", "Conversion", "conversion",
    ["date", "name", "dc_no", "unit", "bales", "issued_kgs", "count", "received_kgs", "received_bags", "job_charge", "remarks"],
    [("Name", "name"), ("Date", "date"), ("DC No.", "dc_no"), ("Unit", "unit_id"),
     ("Issued Kgs", "issued_kgs"), ("Issued Bales", "bales"),
     ("Received Count", "count"), ("Received Bags", "received_bags"), ("Received Kgs", "received_kgs"),
     ("Pending Kgs", "pending_kgs"), ("Due Days", "due_days"), ("Job Charge", "job_charge"), ("Payment", "payment"),
     ("Remarks", "remarks")],
    groups=[("Issued", {"issued_kgs": "Kgs", "bales": "Bales"}),
            ("Received", {"count": "Count", "received_bags": "Bags", "received_kgs": "Kgs"})],
    count_add="conversion_count_add")
WASTAGE = WastagePage(ConversionWastage, "conversion", "Conversion Wastage", "conversion_wastage", CONVERSION_NORM)


@require_POST
def conversion_count_add(request):
    """"+ Add" and Delete beside Count: the one count list of every page."""
    need(request, "conversion", "edit")
    return add_option(request, YarnCount)


def conversion_list(request):
    return jobwork_list(request, CONVERSION)


def conversion_form(request, pk=None):
    return jobwork_form(request, CONVERSION, pk)


@require_POST
def conversion_delete(request, pk):
    return jobwork_delete(request, CONVERSION, pk)


def wastage_list(request):
    return jobwork_wastage_list(request, WASTAGE)


def wastage_form(request, pk=None):
    return jobwork_wastage_form(request, WASTAGE, pk)


@require_POST
def wastage_delete(request, pk):
    return jobwork_wastage_delete(request, WASTAGE, pk)


# ------------------------------------------------------------------ packaging materials
def _day(text):
    try:
        return parse_date(text or "")
    except ValueError:
        return None


def packaging_list(request):
    need(request, "conversion")
    g, rows = request.GET, with_pending()
    q, start, end = name_key(g.get("q", "")), _day(g.get("date_from")), _day(g.get("date_to"))
    rows = [r for r in rows if (not q or q in name_key(r.conversion_name)) and (not start or r.date >= start)
            and (not end or r.date <= end) and g.get("material") in (None, "", r.packaging_material)]
    rows = only_name(rows, "conversion_name", request)
    if g.get("export"):
        return export(g["export"], "Packaging Materials",
                      ["Date", "Conversion Name", "Packaging Material", "Quantity", "Used in received bags", "Pending"],
                      [[r.date, r.conversion_name, r.packaging_material, r.quantity, r.used, r.pending] for r in by_name(rows, "conversion_name", oldest_first=bool(g.get("name")))])
    params = g.copy()
    params.pop("page", None)
    summary = [(m, n, sum(r.quantity for r in rows if r.packaging_material == m),
                sum(r.pending for r in rows if r.packaging_material == m)) for m, n in PackagingMaterial.PER_BAG.items()]
    look = {"Cone": ("blue", "bi-cone"), "Cone Cover": ("teal", "bi-shield-check"), "Sack": ("amber", "bi-bag")}
    return render(request, "conversion/packaging_list.html", {
        "cards": [{"label": f"{m} pending", "value": pending, "sub": f"given {given:,} · {n} per bag" + (" · below zero" if pending < 0 else ""),
                   "tone": "red" if pending < 0 else look[m][0], "icon": look[m][1]} for m, n, given, pending in summary],
        "title": "Packaging Materials", "page": grouped_page(rows, "conversion_name", g.get("page"), oldest_first=bool(g.get("name"))), "query": params.urlencode(),
        "summary": summary,
        "can_edit": has_perm(request.user, "conversion", "edit"), "can_delete": full_control(request.user),
    })


def packaging_form(request, pk=None):
    need(request, "conversion", "edit")
    obj = get_object_or_404(PackagingMaterial, pk=pk) if pk else None
    Form = modelform_factory(PackagingMaterial, fields=["conversion_name", "date", "packaging_material", "quantity"],
                             formfield_callback=formfield_callback)
    form = name_dropdown(style(Form(request.POST or None, instance=obj)), "conversion_name")
    if request.method == "POST" and form.is_valid():
        messages.success(request, f"Saved: {form.save()}.")
        return redirect("packaging_list")
    return render(request, "conversion/packaging_form.html", {
        "form": form, "title": f"{'Edit' if pk else 'New'} Packaging Material", "names": known_names(), "balances": balances(pk)})


@require_POST
def packaging_delete(request, pk):
    need(request, "conversion", "edit")
    if not full_control(request.user):
        raise PermissionDenied("Only the owner or administrator can delete.")
    rec = get_object_or_404(PackagingMaterial, pk=pk)
    label = str(rec)
    rec.delete()
    messages.success(request, f"Deleted: {label}.")
    return redirect("packaging_list")
