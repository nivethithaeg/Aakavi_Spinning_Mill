import datetime
from decimal import ROUND_HALF_UP, Decimal
from types import SimpleNamespace

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.forms import modelform_factory
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from core.exports import export
from core.forms import formfield_callback, style
from core import roles
from core.models import full_control, get_profile, has_perm, user_unit_ids
from core.views import need
from doubling.views import my_units, unit_no
from machine_maintenance.views import _day, yesterday

from .models import DEPARTMENTS, QualityEntry


def records(request):
    return QualityEntry.objects.filter(unit__pk__in=user_unit_ids(request.user))


def _list_url(day=None):
    return reverse("quality_list") + (f"?date={day.isoformat()}" if day else "")


def _owner_or_admin(user):
    return user.is_superuser or get_profile(user).role in (roles.OWNER, roles.ADMIN)


def _averaged(rows):
    """One row per unit and department: the mean of its Average Hank and of its Average CV% over the entries."""
    groups = {}
    for o in rows:
        groups.setdefault((o.unit_id, o.department), []).append(o)
    out = []
    for (unit, dept), items in groups.items():
        n = len(items)
        out.append(SimpleNamespace(
            unit_id=unit, department=dept, entries=n, date=max(o.date for o in items),
            average_hank=(sum(o.average_hank for o in items) / n).quantize(Decimal("0.0001"), ROUND_HALF_UP),
            average_cv=(sum(o.average_cv for o in items) / n).quantize(Decimal("0.01"), ROUND_HALF_UP)))
    return sorted(out, key=lambda o: (o.unit_id, DEPARTMENTS.index(o.department) if o.department in DEPARTMENTS else 99))


def _cv_charts(units, department=None):
    """Performance graph of each unit: the average CV% of each department over the entries shown (lower is better).
    A department without entries has no bar (None)."""
    depts = [department] if department else DEPARTMENTS
    charts = []
    for u in units:
        points = []
        for d in depts:
            cvs = [o.average_cv for o in u["rows"] if o.department == d]
            points.append([d, round(float(sum(cvs) / len(cvs)), 2) if cvs else None])
        charts.append({"no": u["no"], "points": points, "entries": len(u["rows"])})
    return charts


def quality_list(request):
    """Yesterday's quality (or the day chosen): Unit 1, then Unit 2, then Unit 3, each by department.
    Owner and Admin may pick a From / To date range instead of one day."""
    need(request, "quality")
    g = request.GET
    ranged = _owner_or_admin(request.user)
    date_from, date_to = (_day(g.get("date_from")), _day(g.get("date_to"))) if ranged else (None, None)
    days = g.get("days", "").strip()
    days = int(days) if ranged and days.isdigit() and 0 < int(days) <= 3660 else None
    if days:        # Last N days: yesterday and the N-1 days before it, each department averaged to one value
        date_to = yesterday()
        date_from = date_to - datetime.timedelta(days=days - 1)
    if date_from and date_from == date_to and not days:      # one day: shown as that day, as without a range
        date_from = date_to = None
        day_given = g.get("date_from")
    else:
        day_given = g.get("date")
    if date_from or date_to:
        if date_from and date_to and date_from > date_to:
            date_from, date_to = date_to, date_from
        day = None
        qs = records(request)
        if date_from:
            qs = qs.filter(date__gte=date_from)
        if date_to:
            qs = qs.filter(date__lte=date_to)
        period = f"{date_from:%d-%m-%Y}" if date_from else "Start"
        period += f" to {date_to:%d-%m-%Y}" if date_to else " onwards"
        if days:
            period = f"Last {days} day{'s' if days > 1 else ''} average · {period}"
    else:
        day = _day(day_given) or yesterday()
        qs = records(request).filter(date=day)
        period = f"Date {day:%d-%m-%Y}"
    if g.get("department"):
        qs = qs.filter(department=g["department"])
    rows = sorted(qs, key=lambda o: (o.unit_id, -o.date.toordinal(),
                                     DEPARTMENTS.index(o.department) if o.department in DEPARTMENTS else 99, o.id))
    if days:
        rows = _averaged(rows)
        if g.get("export"):
            return export(g["export"], "Quality report", ["Unit", "Department", "Entries", "Average Hank", "Average CV%"],
                          [[unit_no(o.unit_id), o.department, o.entries, o.average_hank, o.average_cv] for o in rows], period)
    if g.get("export"):
        return export(g["export"], "Quality report", ["Unit", "Date", "Department", "Average Hank", "Average CV%", "Remarks"],
                      [[unit_no(o.unit_id), o.date, o.department, o.average_hank, o.average_cv, o.remarks] for o in rows], period)
    units = [dict(no=unit_no(u.code), rows=[o for o in rows if o.unit_id == u.code]) for u in my_units(request)]
    return render(request, "daily_quality/list.html", {
        "title": "Quality report", "day": day, "charts": _cv_charts(units, g.get("department")), "is_yesterday": day == yesterday(), "departments": DEPARTMENTS,
        "ranged": ranged, "days": days, "date_from": date_from, "date_to": date_to, "period": period,
        "units": units,
        "can_edit": has_perm(request.user, "quality", "edit"), "can_delete": full_control(request.user),
    })


def quality_form(request, pk=None):
    need(request, "quality", "edit")
    obj = get_object_or_404(records(request), pk=pk) if pk else QualityEntry(date=yesterday())
    Form = modelform_factory(QualityEntry, fields=["date", "unit", "department", "average_hank", "average_cv", "remarks"],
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
