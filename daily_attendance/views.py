"""HR & Attendance > Daily attendance entry."""
from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.forms import modelform_factory
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from core.exports import export
from core.forms import formfield_callback, style
from core.models import Unit, full_control, has_perm
from core.views import need
from doubling.views import unit_no

from .models import MillStaff, OfficeStaff, TotalSpindles

STAFF = {"office_staff": OfficeStaff, "mill_staff": MillStaff}      # the tables, and the start of their url names


def staff_tables(spindles, unit=""):
    """What each staff table shows; the mill staff of one unit only when it is given. Only the office staff has the salary per spindle: None without the total spindles."""
    tables = []
    for key, model in STAFF.items():
        has_unit = model is MillStaff
        staff = list(model.objects.filter(unit=unit) if has_unit and unit else model.objects.all())
        for o in staff:
            o.unit_no = unit_no(o.unit_id or "") if has_unit else ""
        total = sum((o.salary for o in staff), Decimal("0"))
        tables.append({
            "title": model._meta.verbose_name, "per_spindle": model is OfficeStaff, "has_unit": has_unit, "new_url": reverse(f"{key}_new"),
            "rows": [(o, o.salary / spindles if spindles else None, reverse(f"{key}_edit", args=[o.pk]),
                      reverse(f"{key}_delete", args=[o.pk])) for o in staff],
            "total": total, "total_per": total / spindles if spindles else None})
    return tables


def attendance(request, pk=None):
    """The page. A POST saves the total spindles: the first time, or with pk a change."""
    need(request, "attendance", "edit" if request.method == "POST" else "view")
    if pk and request.method != "POST":
        return redirect("daily_attendance")
    saved = get_object_or_404(TotalSpindles, pk=pk) if pk else TotalSpindles.objects.first()
    if request.method == "POST" and saved and not pk:       # entered in another window meanwhile
        messages.warning(request, f"Already entered: {saved}. Use Edit to change it.")
        return redirect("daily_attendance")
    units = [(code, unit_no(code)) for code in Unit.objects.filter(active=True).order_by("code").values_list("code", flat=True)]
    unit = request.GET.get("unit") if request.GET.get("unit") in dict(units) else ""
    tables = staff_tables(saved.spindles if saved else 0, unit)
    if request.GET.get("export"):
        lines = []
        for t in tables:
            def per(v):
                return "" if v is None or not t["per_spindle"] else round(v, 3)
            lines += [[t["title"], i, o.name, o.unit_no, o.salary, per(p)] for i, (o, p, *_) in enumerate(t["rows"], 1)]
            if t["rows"]:
                lines.append([t["title"], "", "Total", "", t["total"], per(t["total_per"])])
        return export(request.GET["export"], "Daily attendance entry", ["Table", "S.No", "Name", "Unit", "Salary", "Salary per spindle"],
                      lines, (f"Total spindles {saved.spindles:,}" if saved else "Total spindles not entered")
                      + (f", mill staff of unit {unit_no(unit)}" if unit else ""))
    Form = modelform_factory(TotalSpindles, fields=["spindles"], formfield_callback=formfield_callback)
    form = style(Form(request.POST or None, instance=saved))
    if request.method == "POST" and form.is_valid():
        messages.success(request, f"Saved: {form.save()}.")
        return redirect("daily_attendance")
    can_edit = has_perm(request.user, "attendance", "edit")
    return render(request, "daily_attendance/entry.html", {
        "title": "Daily attendance entry", "field": form["spindles"], "saved": saved, "tables": tables, "units": units, "unit": unit, "can_edit": can_edit,
        "can_delete": can_edit and full_control(request.user)})


@require_POST
def spindles_delete(request, pk):
    need(request, "attendance", "edit")
    if not full_control(request.user):
        raise PermissionDenied("Only the administrator can delete.")
    saved = get_object_or_404(TotalSpindles, pk=pk)
    label = str(saved)
    saved.delete()
    messages.success(request, f"Deleted: {label}.")
    return redirect("daily_attendance")


def staff_form(request, kind, pk=None):
    """A row of the office staff or the mill staff table."""
    need(request, "attendance", "edit")
    model = STAFF[kind]
    obj = get_object_or_404(model, pk=pk) if pk else None
    fields = ["name", "unit", "salary"] if model is MillStaff else ["name", "salary"]
    form = style(modelform_factory(model, fields=fields, formfield_callback=formfield_callback)(request.POST or None, instance=obj))
    if "unit" in fields:
        form.fields["unit"].queryset = Unit.objects.filter(Q(active=True) | Q(code=obj.unit_id if obj else None)).order_by("code")
        form.fields["unit"].label_from_instance = lambda u: unit_no(u.code)
    if request.method == "POST" and form.is_valid():
        messages.success(request, f"Saved: {form.save()}.")
        return redirect("daily_attendance")
    saved = TotalSpindles.objects.first()
    return render(request, "daily_attendance/staff_form.html", {
        "title": f"{'Edit' if pk else 'New'} {model._meta.verbose_name.lower()}", "form": form,
        "per_spindle": model is OfficeStaff, "spindles": saved.spindles if saved else None})


@require_POST
def staff_delete(request, kind, pk):
    need(request, "attendance", "edit")
    if not full_control(request.user):
        raise PermissionDenied("Only the administrator can delete.")
    obj = get_object_or_404(STAFF[kind], pk=pk)
    label = str(obj)
    obj.delete()
    messages.success(request, f"Deleted: {label}.")
    return redirect("daily_attendance")
