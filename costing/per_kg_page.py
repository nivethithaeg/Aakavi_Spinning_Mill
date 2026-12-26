"""The page of costing.per_kg: Cost & Power per kg. The administrator also saves the power rate and the targets here."""
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date

from core.exports import export
from core.models import Config, full_control, has_perm
from core.views import need
from doubling.views import unit_no

from .per_kg import PARTS, RATE_KEY, Book, settings_of, target_key
from .views import my_units

TREND_DAYS = 7


def _date(text):
    try:
        return parse_date(text or "")
    except ValueError:
        return None


def _save_settings(request, units):
    """The power rate and the target of each unit. An empty box removes the figure."""
    need(request, "costing", "edit")
    if not full_control(request.user):
        raise PermissionDenied("Only the administrator can change the power rate and targets.")
    fields = [(RATE_KEY, "Power rate", "EB rate, Rs a unit, with demand and other charges")]
    fields += [(target_key(u), f"Unit {unit_no(u)} target", f"Target EB units for a kg of yarn, unit {unit_no(u)}") for u in units]
    values, wrong = [], []
    for key, label, about in fields:
        text = (request.POST.get(key) or "").strip().replace(",", "")
        try:
            value = Decimal(text) if text else None
        except InvalidOperation:
            value = Decimal("-1")
        if value is not None and not (value.is_finite() and 0 < value < 100000):
            wrong.append(f"{label}: enter a number above 0.")
        values.append((key, "" if value is None else f"{value:f}", about))
    if wrong:
        messages.error(request, "Not saved. " + " ".join(wrong))
        return
    for key, value, about in values:
        old = Config.objects.filter(key=key).first()
        if (old.value if old else "") != value:
            Config.objects.update_or_create(key=key, defaults={"value": value, "description": about})
    messages.success(request, "Saved: power rate and targets.")


def _missing(f, rate, dates):
    """[(what is not entered, page to enter it on, label of the link)]"""
    out, busy = [], [u for u in f["units"] if u["kgs"]]

    def days(found):
        shown = ", ".join(f"{d:%d-%m}" for d in found[:4])
        return shown + (f" and {len(found) - 4} more" if len(found) > 4 else "")

    if not f["counts"]:
        return [("No Production entries with Autoconer Kgs on these dates.", reverse("production_list"), "Production entries")]
    fibre = [c["name"] for c in f["counts"] if "Fibre" in c["missing"]]
    if fibre and f["bale"] is not None:
        out.append((f"Processing Kgs of {', '.join(fibre)}: without it the fibre cost is not known.",
                    reverse("production_list") + dates, "Production entries"))
    if f["bale"] is None:
        out.append(("No bales bought yet (category Material payable), so there is no fibre rate.", reverse("purchase_list"), "Purchase orders"))
    for u in busy:
        if u["unread"]:
            out.append((f"EB units of unit {u['no']}: {days(u['unread'])}.", reverse("electricity"), "Electricity"))
        if u["unpaid"]:
            out.append((f"Labour and staff salary of unit {u['no']}: {days(u['unpaid'])}.",
                        f"{reverse('conversion_cost')}?date={u['unpaid'][0]:%Y-%m-%d}", "Conversion cost"))
    if not rate and any(u["power"] is None for u in busy):
        out.append(("Power rate (Rs a unit).", "#rate", "Power rate"))
    charge = [c["name"] for c in f["counts"] if "Doubling" in c["missing"]]
    if charge:
        out.append((f"Doubling charge of {', '.join(charge)}: no yarn of this count received from doubling yet.",
                    reverse("doubling_list"), "Doubling"))
    price = [c["name"] for c in f["counts"] if c["price"] is None]
    if price:
        out.append((f"Selling price of {', '.join(price)}: no sale of this count yet.", reverse("sales_list"), "Sales Record"))
    packs = [m.lower() for m, r in f["packs"].items() if r is None]
    if packs:
        out.append((f"Purchase rate of {', '.join(packs)}: counted as 0 in the packing cost.", reverse("purchase_list"), "Purchase orders"))
    return out


def _alerts(f):
    """[(severity, title, text)]"""
    out = []
    for u in f["units"]:
        if u["state"] in ("watch", "high"):
            text = f"{u['upk']:.2f} units/kg, target {u['target']:.2f} (+{u['over']:.1f}%)."
            if u["power"] is not None:
                text += f" About Rs {u['power'] * (u['upk'] - u['target']) / u['upk']:.2f} more on every kg."
            out.append(("critical" if u["state"] == "high" else "warning",
                        f"Unit {u['no']} power {'high' if u['state'] == 'high' else 'slightly above target'}", text))
    for c in f["counts"]:
        if c["margin"] is not None and c["margin"] < 0:
            out.append(("critical", f"{c['name']} sold below cost", f"Loses Rs {-c['margin']:.2f} on every kg at Rs {c['price']:.2f}."))
    if f["best"] and f["best"]["margin"] > 0:
        out.append(("good", f"Best margin: {f['best']['name']}", f"Rs {f['best']['margin']:.2f} a kg."))
    return out


def _r(value, places=2):
    return None if value is None else round(value, places)


def cost_per_kg(request):
    need(request, "costing")
    units = list(my_units(request).values_list("code", flat=True))
    if request.method == "POST":
        _save_settings(request, units)
        return redirect(request.get_full_path())
    today = timezone.localdate()
    first, last = _date(request.GET.get("date_from")), _date(request.GET.get("date_to"))
    last = min(last or today, today)
    first = first or last.replace(day=1)
    if first > last:
        first = last
    chosen = request.GET.get("unit") if request.GET.get("unit") in units else ""
    length = (last - first).days + 1
    before = first - timedelta(days=length), first - timedelta(days=1)
    book = Book([chosen] if chosen else units, min(before[0], last - timedelta(days=TREND_DAYS - 1)), last)
    f, old = book.figures(first, last), book.figures(*before)

    if request.GET.get("export"):
        rows = [["Count", c["name"], _r(c["kgs"], 3), *(_r(c["parts"][p]) for p, _, _ in PARTS), _r(c["cost"]),
                 f"without {', '.join(c['missing']).lower()}" if c["missing"] else "", _r(c["price"]), _r(c["margin"]), _r(c["margin_pct"])] for c in f["counts"]]
        blank = [""] * (len(PARTS) - 2)
        rows += [["Power", f"Unit {u['no']}", _r(u["kgs"], 3), "", _r(u["power"]), *blank, "",
                  "" if u["upk"] is None else f"{u['units']:.2f} EB units, {u['upk']:.2f} units/kg"
                  + (f", target {u['target']:.2f}" if u["target"] else ""), "", "", ""] for u in f["units"]]
        return export(request.GET["export"], "Cost and Power per kg",
                      ["", "Count / Unit", "Yarn kg", *(f"{label} Rs/kg" for _, label, _ in PARTS), "Cost Rs/kg", "Note", "Price Rs/kg", "Margin Rs/kg", "Margin %"],
                      rows, subtitle=f"{first:%d-%m-%Y} to {last:%d-%m-%Y}" + (f", unit {unit_no(chosen)}" if chosen else ", all units"))

    def change(now, then):
        return round((now - then) / then * 100, 1) if now is not None and then else None

    rate, dates = book.settings[RATE_KEY], f"?date_from={first:%Y-%m-%d}&date_to={last:%Y-%m-%d}"
    trend = book.trend(last, TREND_DAYS)
    targets = {u["target"] for u in f["units"] if u["target"] and (u["kgs"] or not f["kgs"])}     # one line: only when it is one target
    week = today - timedelta(days=today.weekday())
    saved = settings_of(units) if chosen else book.settings
    can_set = has_perm(request.user, "costing", "edit") and full_control(request.user)
    return render(request, "costing/cost_per_kg.html", {
        "title": "Cost & Power per kg", "f": f, "first": first, "last": last, "today": today, "unit": chosen,
        "unit_choices": [(u, unit_no(u)) for u in units], "parts": PARTS,
        "presets": [(label, a, today, (a, today) == (first, last)) for label, a in
                    (("Today", today), ("This week", week), ("This month", today.replace(day=1)))],
        "changes": {"cost": change(f["cost"], old["cost"]), "upk": change(f["upk"], old["upk"])},
        "power_share": round(f["power"] / f["cost"] * 100, 1) if f["power"] is not None and f["cost"] else None,
        "rate": rate, "missing": _missing(f, rate, dates), "alerts": _alerts(f), "can_set": can_set, "dates": dates,
        "settings": [(RATE_KEY, "Power rate (Rs a unit, with all charges)", saved[RATE_KEY])]
                    + [(target_key(u), f"Unit {unit_no(u)} target (units/kg)", saved[target_key(u)]) for u in units],
        "trend_cost": [[f"{d:%d-%m}", None if c is None else float(round(c, 2))] for d, c, _, _ in trend],
        "trend_power": [[f"{d:%d-%m}", None if p is None else float(round(p, 2))] for d, _, p, _ in trend],
        "trend_lacks": [label for _, label, _ in PARTS if any(c is not None and label in lacks for _, c, _, lacks in trend)],
        "trend_target": float(targets.pop()) if len(targets) == 1 else None,
        "calc": [{"name": c["name"], "kgs": float(round(c["kgs"], 3)), "price": None if c["price"] is None else float(round(c["price"], 2)),
                  "parts": {p: None if v is None else float(round(v, 2)) for p, v in c["parts"].items()}} for c in f["counts"]],
    })
