"""Costing > Conversion cost: a table for each unit on the chosen date.

    Cost head      Total Amt    A.P (kgs)          T.P (kgs)
    Labour salary  50000        50000 / A.P = 25   50000 / T.P = 21.7
    ...
    Total          170000       85                 73.9
    C.C                         85 / average count  73.9 / average count

A.P (actual production) = the spinning kgs of that unit's Production entries on the date.
Average count = sum of count x spinning kgs / the spinning kgs, of the same entries ("60s" counts 60, "2/50" counts 25).
T.P (target production), the total spindles and the costs are typed in on the entry page. A cost is typed as its total, or as
an Amount: then its total = the total spindles of the unit x the Amount; for the Mill staff the unit's total mill staff salary
x the Amount and for the Labour salary the unit's total labour salary x the Amount, both of the Daily attendance entry page.
The Amount of the Office staff starts as the total Salary per spindle of the unit's office staff there. Only the totals are stored.
"""
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from core.exports import export
from core.models import Unit, full_control, has_perm, user_unit_ids
from core.views import need
from daily_attendance.models import MillStaff
from daily_attendance.views import labour_salary, office_per_spindle, staff_salary
from doubling.views import unit_no
from spinning.models import ProductionEntry

from .models import CostAmount, CostHead, CostSheet

ZERO = Decimal("0")
NEW_HEADS = 1        # blank rows on the entry page for new cost heads; "+ Add cost head" adds more


OFFICE, MILL, LABOUR = "Office staff", "Mill staff", "Labour salary"
FIRST = [OFFICE, MILL, LABOUR]      # these heads first, then the others in the order they were added
RETIRED = {"Staff salary"}      # now Office staff and Mill staff: shown only on the days that have an amount of it


def head_order(name):
    return FIRST.index(name) if name in FIRST else len(FIRST)


def count_number(name):
    """60s -> 60, 2/50 -> 25 (the resultant count), 40 -> 40; None when there is no number."""
    found = re.findall(r"\d+(?:\.\d+)?", name or "")
    if not found:
        return None
    if "/" in name and len(found) >= 2 and Decimal(found[0]):
        return Decimal(found[1]) / Decimal(found[0])
    return Decimal(found[0])


def production(unit, day):
    """(A.P spinning kgs, average count or None) of the unit's production entries on the day."""
    kgs = weighted = counted = ZERO
    for count, spun in (ProductionEntry.objects.filter(unit_id=unit, date=day).order_by()
                        .values_list("count_id").annotate(Sum("spinning_kgs"))):
        kgs += spun
        number = count_number(count)
        if number is not None:
            weighted += number * spun
            counted += spun
    return kgs, (weighted / counted if counted else None)


def _per(amount, kgs):
    return amount / kgs if kgs else None


def _day(request):
    try:
        return parse_date(request.GET.get("date", "")) or timezone.localdate()
    except ValueError:
        return timezone.localdate()


def my_units(request):
    return Unit.objects.filter(pk__in=user_unit_ids(request.user), active=True).order_by("code")


def unit_sheet(unit, day):
    """Everything one unit's table shows."""
    sheet = CostSheet.objects.filter(unit=unit, date=day).first()
    actual, count = production(unit.code, day)
    target = sheet.target_kgs if sheet else ZERO
    amounts = list(sheet.amounts.order_by("head__id").values_list("head_id", "amount", "pk")) if sheet else []
    amounts.sort(key=lambda a: head_order(a[0]))
    rows = [(head, amount, _per(amount, actual), _per(amount, target), pk) for head, amount, pk in amounts]
    total = sum((a for _, a, _ in amounts), ZERO)
    per_actual, per_target = _per(total, actual), _per(total, target)
    return {
        "unit": unit, "unit_no": unit_no(unit.code), "sheet": sheet, "spindles": sheet.spindles if sheet else 0,
        "actual": actual, "target": target, "count": count, "rows": rows, "total": total,
        # when the day has no production: the latest day before it that has, to jump to
        "last_production": None if actual else (ProductionEntry.objects.filter(unit_id=unit.code, date__lt=day, spinning_kgs__gt=0)
                                                 .order_by("-date").values_list("date", flat=True).first()),
        "per_actual": per_actual if rows else None, "per_target": per_target if rows else None,
        "cc_actual": per_actual / count if rows and per_actual is not None and count else None,
        "cc_target": per_target / count if rows and per_target is not None and count else None,
    }


def conversion_cost(request):
    need(request, "costing")
    day = _day(request)
    tables = [unit_sheet(u, day) for u in my_units(request)]
    if request.GET.get("export"):
        def r(v):
            return None if v is None else round(v, 2)
        lines = []
        for t in tables:
            lines.append([f"Unit {t['unit_no']} (Total spindles {t['spindles']})",
                          f"Average count {r(t['count']) if t['count'] is not None else '-'}", "",
                          f"A.P {t['actual'].normalize():f}", f"T.P {t['target'].normalize():f}"])
            lines += [["", head, amount, r(pa), r(pt)] for head, amount, pa, pt, _ in t["rows"]]
            lines.append(["", "Total", t["total"], r(t["per_actual"]), r(t["per_target"])])
            lines.append(["", "C.C", "", r(t["cc_actual"]), r(t["cc_target"])])
        return export(request.GET["export"], "Conversion Cost", ["Unit", "Cost head", "Total Amt", "A.P (Rs/kg)", "T.P (Rs/kg)"],
                      lines, subtitle=f"Date {day:%d-%m-%Y}")
    return render(request, "costing/conversion_cost.html", {
        "title": "Conversion cost", "day": day, "tables": tables, "can_edit": has_perm(request.user, "costing", "edit"),
        "can_delete": has_perm(request.user, "costing", "edit") and full_control(request.user),
    })


def _amount(text, label, errors):
    text = (text or "").strip().replace(",", "")
    if not text:
        return None
    try:
        value = Decimal(text)
    except InvalidOperation:
        errors.append(f"{label}: enter a number.")
        return None
    if value < 0 or not value.is_finite():
        errors.append(f"{label}: cannot be less than 0.")
        return None
    return value


def amount_of(total, base, places):
    """The Amount that gives this total, None when it needs more decimal places (then the total itself was typed)."""
    for n in range(places + 1):
        rate = (total / base).quantize(Decimal(1).scaleb(-n), ROUND_HALF_UP) if base else ZERO
        if rate and (rate * base).quantize(Decimal("0.01"), ROUND_HALF_UP) == total:
            return f"{rate:f}"
    return None


def cost_entry(request):
    """The typed-in figures of one unit on one date: spindles, T.P and the amount of each cost head."""
    need(request, "costing", "edit")
    day = _day(request)
    unit = get_object_or_404(my_units(request), code=request.GET.get("unit", ""))
    sheet = CostSheet.objects.filter(unit=unit, date=day).first()
    last = sheet or CostSheet.objects.filter(unit=unit, date__lt=day).order_by("-date").first()
    saved = dict(sheet.amounts.values_list("head_id", "amount")) if sheet else {}
    heads = [h for h in CostHead.objects.all() if h.name not in RETIRED - set(saved)]
    missing = [name for name in FIRST if name not in {h.name for h in heads}]       # added with their first amount
    heads = sorted(heads + [CostHead(name=name) for name in missing], key=lambda h: head_order(h.name))
    for h in heads:
        h.key = h.pk or f"first{FIRST.index(h.name)}"       # of its box on the page
    office = office_per_spindle(day, unit.code)        # None without office staff or total spindles there
    # what the Amount of these heads is multiplied by, and its date; of the other heads it is the total spindles
    salary = {MILL: staff_salary(MillStaff, day, unit.code), LABOUR: labour_salary(day, unit.code)}
    for h in heads:
        h.salary, h.salary_date = salary.get(h.name, (None, None))
        h.on_salary = h.name in salary
    back = reverse("conversion_cost") + f"?date={day:%Y-%m-%d}"
    errors, data = [], request.POST
    # the new-head rows sent: new_name_1, new_name_2, ... ("+ Add cost head" numbers them on)
    numbers = sorted({int(k[9:]) for k in data if k.startswith("new_name_") and k[9:].isdigit()}) or list(range(1, NEW_HEADS + 1))
    if request.method == "POST":
        spindles = _amount(data.get("spindles"), "Total spindles", errors)
        target = _amount(data.get("target_kgs"), "T.P", errors)
        if spindles is not None and spindles != int(spindles):
            errors.append("Total spindles: enter a whole number.")

        def total(key, rate_key, label):
            rate = _amount(data.get(rate_key), f"{label}, Amount", errors)
            if rate is None:
                return _amount(data.get(key), label, errors)
            base = salary[label][0] if label in salary else spindles
            if not base:
                errors.append(f"{label}: enter the {label} of unit {unit_no(unit.code)} in Daily attendance entry, or only the Total Amt."
                              if label in salary else f"{label}: enter the Total spindles, or only the Total Amt.")
                return None
            return (base * rate).quantize(Decimal("0.01"), ROUND_HALF_UP)

        amounts = {h.name: total(f"head_{h.key}", f"rate_{h.key}", h.name) for h in heads}
        new = []
        known = {h.name.casefold(): h.name for h in heads}
        for i in numbers:
            name = " ".join(data.get(f"new_name_{i}", "").split())
            amount = total(f"new_amount_{i}", f"new_rate_{i}", name or f"New cost head {i}")
            if name and name.casefold() in known:
                amounts[known[name.casefold()]] = amount if amount is not None else amounts.get(known[name.casefold()])
            elif name:
                new.append((name, amount))
            elif amount is not None:
                errors.append(f"New cost head {i}: type the name of the cost head.")
        if not errors:
            with transaction.atomic():
                sheet = sheet or CostSheet(unit=unit, date=day)
                sheet.spindles, sheet.target_kgs = int(spindles or 0), target or ZERO
                sheet.save()
                for name, amount in new:
                    CostHead.objects.get_or_create(name=name)
                    amounts[name] = amount
                for name, amount in amounts.items():
                    if amount is None:
                        CostAmount.objects.filter(sheet=sheet, head_id=name).delete()
                    else:
                        if name in missing:
                            CostHead.objects.get_or_create(name=name)
                        CostAmount.objects.update_or_create(sheet=sheet, head_id=name, defaults={"amount": amount})
            messages.success(request, f"Saved: Unit {unit_no(unit.code)} conversion cost, {day:%d-%m-%Y}.")
            return redirect(back)
    actual, count = production(unit.code, day)

    def rate_of(name):
        if name in saved:
            base, places = (salary[name][0], 4) if name in salary else (sheet.spindles, 8 if name == OFFICE else 3)
            return amount_of(saved[name], base, places) or ""
        return f"{office.quantize(Decimal('0.000001'), ROUND_HALF_UP).normalize():f}" if name == OFFICE and office else ""

    return render(request, "costing/cost_entry.html", {
        "title": f"Conversion cost · Unit {unit_no(unit.code)} · {day:%d-%m-%Y}", "back": back, "errors": errors,
        "spindles": data.get("spindles", last.spindles if last else ""),
        "target_kgs": data.get("target_kgs", (sheet.target_kgs.normalize() if sheet else "")),
        "heads": [(h, data.get(f"head_{h.key}", saved.get(h.name, "")), data.get(f"rate_{h.key}", rate_of(h.name))) for h in heads],
        "new_rows": [(i, data.get(f"new_name_{i}", ""), data.get(f"new_amount_{i}", ""), data.get(f"new_rate_{i}", "")) for i in numbers],
        "actual": actual, "count": count, "office": office, "unit_label": unit_no(unit.code), "office_head": OFFICE,
    })


def _may_delete(request):
    need(request, "costing", "edit")
    if not full_control(request.user):
        raise PermissionDenied("Only the owner or administrator can delete.")


def _back(sheet):
    return redirect(reverse("conversion_cost") + f"?date={sheet.date:%Y-%m-%d}")


@require_POST
def sheet_delete(request, pk):
    """A unit's whole conversion cost of the day: spindles, T.P and every amount."""
    _may_delete(request)
    sheet = get_object_or_404(CostSheet, pk=pk, unit__pk__in=user_unit_ids(request.user))
    label = f"Unit {unit_no(sheet.unit_id)} conversion cost, {sheet.date:%d-%m-%Y}"
    sheet.delete()
    messages.success(request, f"Deleted: {label}.")
    return _back(sheet)


@require_POST
def amount_delete(request, pk):
    """One cost head of a unit's day."""
    _may_delete(request)
    row = get_object_or_404(CostAmount, pk=pk, sheet__unit__pk__in=user_unit_ids(request.user))
    sheet = row.sheet
    row.delete()
    messages.success(request, f"Deleted: {row.head_id} of Unit {unit_no(sheet.unit_id)}, {sheet.date:%d-%m-%Y}.")
    return _back(sheet)
