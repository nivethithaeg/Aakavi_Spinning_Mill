"""Electricity: select a date and type the consumption of unit 1, 2 and 3. "Overall consumptions till date" is the total
of the three units of that date and of every date before it.

The entries go to the page as JSON, so that a selected date opens at once with its figures (templates/electricity).
"""
from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.forms import modelform_factory
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from core.exports import export
from core.forms import formfield_callback, style
from core.models import full_control, has_perm
from core.views import need

from .models import ElectricityEntry

FIELDS = ["unit_1", "unit_2", "unit_3"]


def _entries():
    """Newest first, each with `till_date`: the consumption up to and including its date."""
    found, till_date = list(ElectricityEntry.objects.order_by("date")), Decimal("0")
    for entry in found:
        till_date += entry.total
        entry.till_date = till_date
    return found[::-1]


def _day(text):
    try:
        return parse_date(text or "")
    except ValueError:
        return None


def electricity(request, pk=None):
    """The page. A POST adds a date, or with pk changes it."""
    need(request, "electricity", "edit" if request.method == "POST" else "view")
    can_edit = has_perm(request.user, "electricity", "edit")
    if pk and request.method != "POST":
        return redirect(f"{reverse('electricity')}?date={get_object_or_404(ElectricityEntry, pk=pk).date:%Y-%m-%d}")
    entry = get_object_or_404(ElectricityEntry, pk=pk) if pk else None
    Form = modelform_factory(ElectricityEntry, fields=["date", *FIELDS], formfield_callback=formfield_callback)
    form = style(Form(request.POST or None, instance=entry, initial={"date": _day(request.GET.get("date"))}))
    if request.method == "POST" and form.is_valid():
        entry = form.save()
        messages.success(request, f"Saved: {entry}.")
        return redirect(f"{reverse('electricity')}?date={entry.date:%Y-%m-%d}")
    if not can_edit:
        for name in FIELDS:
            form.fields[name].disabled = True
    entries = _entries()
    # From / To: only the table and the export; the overall box and the "till date" figures still count every date
    first, last = _day(request.GET.get("date_from")), _day(request.GET.get("date_to"))
    listed = [e for e in entries if (not first or e.date >= first) and (not last or e.date <= last)]
    dates = request.GET.copy()
    for name in [name for name in dates if name not in ("date_from", "date_to")]:
        del dates[name]
    if request.GET.get("export"):
        return export(request.GET["export"], "Electricity", ["Date", "Unit 1", "Unit 2", "Unit 3", "Total", "Overall till date"],
                      [[e.date, e.unit_1, e.unit_2, e.unit_3, e.total, e.till_date] for e in listed])
    return render(request, "electricity/electricity.html", {
        "title": "Electricity", "form": form, "unit_fields": [form[name] for name in FIELDS], "entries": listed,
        "sums": [sum(getattr(e, name) for e in listed) for name in [*FIELDS, "total"]], "filtered": first or last, "dates": dates.urlencode(),
        "saved": [{"date": e.date.isoformat(), "units": [str(getattr(e, name)) for name in FIELDS],
                   "url": reverse("electricity_edit", args=[e.pk])} for e in entries],
        "can_edit": can_edit, "can_delete": can_edit and full_control(request.user)})


@require_POST
def electricity_delete(request, pk):
    need(request, "electricity", "edit")
    if not full_control(request.user):
        raise PermissionDenied("Only the administrator can delete.")
    entry = get_object_or_404(ElectricityEntry, pk=pk)
    label = str(entry)
    entry.delete()
    messages.success(request, f"Deleted: {label}.")
    return redirect("electricity")
