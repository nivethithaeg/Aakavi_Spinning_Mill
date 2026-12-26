"""HR & Attendance > Daily attendance entry."""
from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Max, Q, Sum
from django.forms import modelform_factory
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from core.exports import export
from core.forms import formfield_callback, style
from core.models import Unit, full_control, has_perm
from core.views import need
from doubling.views import unit_no

from .models import LabourSalary, MillStaff, OfficeStaff, TotalSpindles

STAFF = {"office_staff": OfficeStaff, "mill_staff": MillStaff}      # the tables, and the start of their url names


LABOUR = ["unit_1", "unit_2", "unit_3"]


def _day(text):
    try:
        return parse_date(text or "")
    except ValueError:
        return None


def between(rows, first, last):
    """The rows of the dates picked with From / To. Staff rows without a date only show when no date is picked."""
    if first:
        rows = rows.filter(date__gte=first)
    if last:
        rows = rows.filter(date__lte=last)
    return rows


def labour_table(first, last):
    """The labour salary of each date, newest first, of the dates picked, and the total of each unit."""
    rows = list(between(LabourSalary.objects.all(), first, last))
    return {"rows": rows, "totals": [sum((getattr(o, name) for o in rows), Decimal("0")) for name in LABOUR],
            "heads": [LabourSalary._meta.get_field(name).verbose_name for name in LABOUR]}


def staff_of(model, unit):
    """The rows of one unit. The office staff of all the units belongs to every unit."""
    if not unit:
        return model.objects.all()
    return model.objects.filter(Q(unit=unit) | Q(unit=None)) if model is OfficeStaff else model.objects.filter(unit=unit)


def staff_tables(spindles, unit="", first=None, last=None):
    """What each staff table shows, of one unit only when it is given. Only the office staff has the salary per spindle: None without the total spindles."""
    tables = []
    for key, model in STAFF.items():
        staff = list(between(staff_of(model, unit), first, last))
        for o in staff:
            o.unit_no = unit_no(o.unit_id) if o.unit_id else "All" if model is OfficeStaff else ""
        total = sum((o.salary for o in staff), Decimal("0"))
        tables.append({
            "title": model._meta.verbose_name, "per_spindle": model is OfficeStaff, "new_url": reverse(f"{key}_new"),
            "rows": [(o, o.salary / spindles if spindles else None, reverse(f"{key}_edit", args=[o.pk]),
                      reverse(f"{key}_delete", args=[o.pk])) for o in staff],
            "total": total, "total_per": total / spindles if spindles else None})
    return tables


def staff_salary(model, day, unit):
    """(total salary, its date) of a unit's staff for the day (Conversion cost uses it): the entries of the day, else those of
    the last date before it, else the rows without a date. The total is None without staff."""
    staff = staff_of(model, unit).order_by()
    last = staff.filter(date__lte=day).aggregate(d=Max("date"))["d"]
    return staff.filter(date=last).aggregate(s=Sum("salary"))["s"], last


def office_per_spindle(day, unit):
    """The total Salary per spindle of a unit's office staff for the day. None without staff or total spindles."""
    spindles, total = TotalSpindles.objects.first(), staff_salary(OfficeStaff, day, unit)[0]
    return total / spindles.spindles if spindles and total else None


def labour_salary(day, unit):
    """(total labour salary, its date) of a unit for the day: the entry of the day, else the last one before it. A unit left
    empty on a date (0) is not entered on it."""
    name = f"unit_{unit_no(unit)}"
    if name not in LABOUR:
        return None, None
    row = LabourSalary.objects.filter(date__lte=day, **{f"{name}__gt": 0}).order_by("-date").first()
    return (getattr(row, name), row.date) if row else (None, None)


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
    first, last = _day(request.GET.get("date_from")), _day(request.GET.get("date_to"))
    tables = staff_tables(saved.spindles if saved else 0, unit, first, last)
    labour = labour_table(first, last)
    if request.GET.get("export"):
        lines = []
        for t in tables:
            def per(v):
                return "" if v is None or not t["per_spindle"] else round(v, 3)
            lines += [[t["title"], i, o.date, o.name, o.unit_no, o.salary, per(p)] for i, (o, p, *_) in enumerate(t["rows"], 1)]
            if t["rows"]:
                lines.append([t["title"], "", "", "Total", "", t["total"], per(t["total_per"])])
        for i, o in enumerate(labour["rows"], 1):
            lines += [["Labour salary", i, o.date, "", no, getattr(o, name), ""] for no, name in enumerate(LABOUR, 1)]
        if labour["rows"]:
            lines += [["Labour salary", "", "", "Total", no, v, ""] for no, v in enumerate(labour["totals"], 1)]
        return export(request.GET["export"], "Daily attendance entry", ["Table", "S.No", "Date", "Name", "Unit", "Salary", "Salary per spindle"],
                      lines, (f"Total spindles {saved.spindles:,}" if saved else "Total spindles not entered")
                      + (f", from {first:%d-%m-%Y}" if first else "") + (f", to {last:%d-%m-%Y}" if last else "")
                      + (f", staff of unit {unit_no(unit)}" if unit else ""))
    Form = modelform_factory(TotalSpindles, fields=["spindles"], formfield_callback=formfield_callback)
    form = style(Form(request.POST or None, instance=saved))
    if request.method == "POST" and form.is_valid():
        messages.success(request, f"Saved: {form.save()}.")
        return redirect("daily_attendance")
    can_edit = has_perm(request.user, "attendance", "edit")
    return render(request, "daily_attendance/entry.html", {
        "title": "Daily attendance entry", "field": form["spindles"], "saved": saved, "tables": tables, "labour": labour, "first": first, "last": last, "units": units, "unit": unit, "can_edit": can_edit,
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
    fields = ["date", "name", "unit", "salary"]
    form = style(modelform_factory(model, fields=fields, formfield_callback=formfield_callback)(request.POST or None, instance=obj))
    form.fields["unit"].queryset = Unit.objects.filter(Q(active=True) | Q(code=obj.unit_id if obj else None)).order_by("code")
    form.fields["unit"].label_from_instance = lambda u: unit_no(u.code)
    if model is OfficeStaff:
        form.fields["unit"].empty_label = "All"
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


def _to_labour():
    return redirect(reverse("daily_attendance") + "#labour-salary")


def labour_form(request, pk=None):
    """The labour salary of the three units on a date."""
    need(request, "attendance", "edit")
    obj = get_object_or_404(LabourSalary, pk=pk) if pk else None
    Form = modelform_factory(LabourSalary, fields=["date", *LABOUR], formfield_callback=formfield_callback)
    form = style(Form(request.POST or None, instance=obj))
    if not pk:
        for name in LABOUR:
            form.initial[name] = None       # empty boxes, not 0
    if request.method == "POST" and form.is_valid():
        messages.success(request, f"Saved: {form.save()}.")
        return _to_labour()
    return render(request, "daily_attendance/labour_form.html", {"title": f"{'Edit' if pk else 'New'} labour salary", "form": form})


@require_POST
def labour_delete(request, pk):
    need(request, "attendance", "edit")
    if not full_control(request.user):
        raise PermissionDenied("Only the administrator can delete.")
    obj = get_object_or_404(LabourSalary, pk=pk)
    label = str(obj)
    obj.delete()
    messages.success(request, f"Deleted: {label}.")
    return _to_labour()
