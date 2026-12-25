import datetime

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.forms import inlineformset_factory, modelform_factory
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from core.exports import export
from core.forms import LineFormSet, formfield_callback, style
from core.models import full_control, has_perm, user_unit_ids
from core.views import need
from doubling.views import my_units, unit_no

from .models import CATEGORIES, DEPARTMENTS, STATUSES, MaintenanceEntry, MaintenanceLine

COLUMNS = ["Unit", "Date", "Machine No", "Department", "Category", "Status", "Description / remarks"]


def records(request):
    return MaintenanceEntry.objects.filter(unit__pk__in=user_unit_ids(request.user))


def yesterday():
    return timezone.localdate() - datetime.timedelta(days=1)


def _day(text):
    try:
        return parse_date(text or "")
    except ValueError:
        return None


def maintenance_list(request):
    """Yesterday's work (or the day chosen): Unit 1, then Unit 2, then Unit 3, each with its machines by department."""
    need(request, "maintenance")
    g = request.GET
    day = _day(g.get("date")) or yesterday()
    lines = MaintenanceLine.objects.filter(entry__in=records(request), entry__date=day).select_related("entry")
    if g.get("department"):
        lines = lines.filter(entry__department=g["department"])
    if g.get("category"):
        lines = lines.filter(category=g["category"])
    if g.get("status"):
        lines = lines.filter(status=g["status"])
    lines = sorted(lines, key=lambda o: (o.entry.unit_id, DEPARTMENTS.index(o.entry.department)
                                         if o.entry.department in DEPARTMENTS else 99, o.entry_id, o.id))
    if g.get("export"):
        return export(g["export"], "Maintenance report", COLUMNS,
                      [[unit_no(o.entry.unit_id), o.entry.date, o.machine_no, o.entry.department, o.category, o.status, o.remarks]
                       for o in lines], f"Date {day:%d-%m-%Y}")
    units = []
    for unit in my_units(request):
        rows = [o for o in lines if o.entry.unit_id == unit.code]
        for i, o in enumerate(rows):     # Edit / Delete of an entry on its first machine, across its machines
            o.entry_first = i == 0 or rows[i - 1].entry_id != o.entry_id
            o.entry_rows = sum(1 for r in rows if r.entry_id == o.entry_id)
        units.append(dict(no=unit_no(unit.code), rows=rows,
                          pending=sum(1 for o in rows if o.status == "Pending")))
    return render(request, "machine_maintenance/list.html", {
        "title": "Maintenance report", "day": day, "is_yesterday": day == yesterday(), "units": units,
        "departments": DEPARTMENTS, "categories": CATEGORIES, "statuses": STATUSES,
        "can_edit": has_perm(request.user, "maintenance", "edit"), "can_delete": full_control(request.user),
    })


def maintenance_form(request, pk=None):
    need(request, "maintenance", "edit")
    obj = get_object_or_404(records(request), pk=pk) if pk else MaintenanceEntry(date=yesterday())
    Form = modelform_factory(MaintenanceEntry, fields=["date", "unit", "department"], formfield_callback=formfield_callback)
    form = style(Form(request.POST or None, instance=obj))
    form.fields["unit"].queryset = my_units(request)
    form.fields["unit"].label_from_instance = lambda u: unit_no(u.code)
    Lines = inlineformset_factory(MaintenanceEntry, MaintenanceLine, formset=LineFormSet,
                                  fields=["machine_no", "category", "status", "remarks"],
                                  extra=0, min_num=1, validate_min=True, can_delete=bool(pk),
                                  formfield_callback=formfield_callback)
    lines = Lines(request.POST or None, instance=obj, prefix="lines")
    for f in [*lines.forms, lines.empty_form]:
        style(f)
        f.fields["machine_no"].widget.attrs.setdefault("placeholder", "Machine No")
    if request.method == "POST" and form.is_valid() and lines.is_valid():
        entry = form.save()
        lines.instance = entry
        lines.save()
        n = entry.lines.count()
        messages.success(request, f"Saved: unit {unit_no(entry.unit_id)}, {entry.department}, {entry.date:%d-%m-%Y}, "
                                  f"{n} machine{'' if n == 1 else 's'}.")
        return redirect(f"{_list_url()}?date={entry.date.isoformat()}")
    return render(request, "machine_maintenance/form.html", {
        "form": form, "lines": lines, "title": f"{'Edit' if pk else 'New'} Maintenance entry",
        "back": f"{_list_url()}?date={obj.date.isoformat()}" if obj.date else _list_url(),
    })


def _list_url():
    return reverse("maintenance_list")


@require_POST
def maintenance_delete(request, pk):
    need(request, "maintenance", "edit")
    if not full_control(request.user):
        raise PermissionDenied("Only the owner or administrator can delete.")
    entry = get_object_or_404(records(request), pk=pk)
    label, day = f"unit {unit_no(entry.unit_id)}, {entry.department}, {entry.date:%d-%m-%Y}", entry.date
    entry.delete()
    messages.success(request, f"Deleted: {label}.")
    return redirect(f"{_list_url()}?date={day.isoformat()}")
