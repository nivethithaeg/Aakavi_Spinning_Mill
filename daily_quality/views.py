from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.forms import modelform_factory
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from core.exports import export
from core.forms import formfield_callback, style
from core.models import full_control, has_perm, user_unit_ids
from core.views import need
from doubling.views import my_units, unit_no
from machine_maintenance.views import _day, yesterday

from .models import DEPARTMENTS, QualityEntry


def records(request):
    return QualityEntry.objects.filter(unit__pk__in=user_unit_ids(request.user))


def _list_url(day=None):
    return reverse("quality_list") + (f"?date={day.isoformat()}" if day else "")


def quality_list(request):
    """Yesterday's quality (or the day chosen): Unit 1, then Unit 2, then Unit 3, each by department."""
    need(request, "quality")
    g = request.GET
    day = _day(g.get("date")) or yesterday()
    qs = records(request).filter(date=day)
    if g.get("department"):
        qs = qs.filter(department=g["department"])
    rows = sorted(qs, key=lambda o: (o.unit_id, DEPARTMENTS.index(o.department) if o.department in DEPARTMENTS else 99, o.id))
    if g.get("export"):
        return export(g["export"], "Yesterday's Work - Quality", ["Unit", "Date", "Department", "Average Hank", "Average CV%"],
                      [[unit_no(o.unit_id), o.date, o.department, o.average_hank, o.average_cv] for o in rows],
                      f"Date {day:%d-%m-%Y}")
    return render(request, "daily_quality/list.html", {
        "title": "Yesterday's Work", "day": day, "is_yesterday": day == yesterday(), "departments": DEPARTMENTS,
        "units": [dict(no=unit_no(u.code), rows=[o for o in rows if o.unit_id == u.code]) for u in my_units(request)],
        "can_edit": has_perm(request.user, "quality", "edit"), "can_delete": full_control(request.user),
    })


def quality_form(request, pk=None):
    need(request, "quality", "edit")
    obj = get_object_or_404(records(request), pk=pk) if pk else QualityEntry(date=yesterday())
    Form = modelform_factory(QualityEntry, fields=["date", "unit", "department", "average_hank", "average_cv"],
                             formfield_callback=formfield_callback)
    form = style(Form(request.POST or None, instance=obj))
    form.fields["unit"].queryset = my_units(request)
    form.fields["unit"].label_from_instance = lambda u: unit_no(u.code)
    if request.method == "POST" and form.is_valid():
        rec = form.save()
        messages.success(request, f"Saved: unit {unit_no(rec.unit_id)}, {rec.department}, {rec.date:%d-%m-%Y}.")
        return redirect(_list_url(rec.date))
    return render(request, "daily_quality/form.html", {
        "form": form, "title": f"{'Edit' if pk else 'New'} Quality entry", "back": _list_url(obj.date)})


@require_POST
def quality_delete(request, pk):
    need(request, "quality", "edit")
    if not full_control(request.user):
        raise PermissionDenied("Only the owner or administrator can delete.")
    rec = get_object_or_404(records(request), pk=pk)
    label, day = f"unit {unit_no(rec.unit_id)}, {rec.department}, {rec.date:%d-%m-%Y}", rec.date
    rec.delete()
    messages.success(request, f"Deleted: {label}.")
    return redirect(_list_url(day))
