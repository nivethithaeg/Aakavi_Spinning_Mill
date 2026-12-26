"""Costing > Cost & Power per kg: what a kg of each count costs, and the EB units each unit used for a kg.

Everything is worked out live from the entries of the other pages; only the power rate and the targets are typed in
(core.models.Config). A kg is a kg of finished yarn: Autoconer Kgs of the Production entries, as on the dashboard.

Fibre     Processing Kgs / yarn kgs (so the waste is in it) x the average rate of the bales bought (Purchase orders,
          "Material payable", without GST)
Power     EB units (Electricity) / yarn kgs x the power rate; or the Power amount of the Conversion cost page if typed there
Labour    labour and staff salary amounts of the Conversion cost page / yarn kgs
Doubling  average job charge of the yarn received back from doubling; only for ply counts such as 2/50
Packing   bags x (40 cones + 40 cone covers + 1 sack) at their average purchase rate / yarn kgs
Overhead  every other cost head of the Conversion cost page / yarn kgs
Price     average rate of the Sales Record without GST, else the last sale before the dates

Amounts of a unit (power, labour, overhead) are divided only by the yarn of the days they were entered for, so a day that
is not entered yet does not make a kg look cheap. They are the same for every count of the unit: nothing says which
count used them. A figure that cannot be worked out is None, never 0, and the count then has no margin.
"""
import re
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from conversion.models import PackagingMaterial
from core.grouping import name_key
from core.models import Config
from core.stock import BALE_CATEGORY, is_ply, is_wastage_sale
from doubling.models import DoublingRecord
from doubling.views import unit_no
from electricity.models import ElectricityEntry
from purchase.models import PurchaseCategory, PurchaseOrder
from sales.models import SalesRecord
from spinning.models import ProductionEntry

from .models import CostAmount

ZERO = Decimal("0")
PARTS = [("fibre", "Fibre", "blue"), ("power", "Power", "amber"), ("labour", "Labour", "indigo"),
         ("doubling", "Doubling", "violet"), ("packing", "Packing", "pink"), ("overhead", "Overhead", "slate")]
NEEDED = ("fibre", "power", "labour", "doubling")       # without one of these a count has no full cost and no margin
METERS = {"U1": "unit_1", "U2": "unit_2", "U3": "unit_3"}       # unit code -> its column of the Electricity page
HIGH = Decimal("5")     # % above the target from which the power is high

RATE_KEY = "power_rate"


def target_key(code):
    return f"power_target_{code}"


def settings_of(units):
    """{key: Decimal or None} of the power rate and the target of each unit."""
    keys = [RATE_KEY, *(target_key(u) for u in units)]
    saved, out = dict(Config.objects.filter(key__in=keys).values_list("key", "value")), {}
    for key in keys:
        try:
            value = Decimal(saved.get(key) or "0")
        except InvalidOperation:
            value = ZERO
        out[key] = value if value.is_finite() and value > 0 else None
    return out


def head_part(name):
    """The part of the cost a head of the Conversion cost page belongs to; None: left out, its cost comes from other pages."""
    text = (name or "").casefold()
    if re.search(r"\bpower\b|electric|\beb\b|current bill", text):
        return "power"
    if re.search(r"labou?r|staff|salar|wage", text):
        return "labour"
    if re.search(r"fibre|fiber|cotton|\bbales?\b|doubling|packing|packag|\bcones?\b|\bsacks?\b", text):
        return None
    return "overhead"


def _div(a, b):
    return a / b if a is not None and b else None


def _average(rows):
    """Weighted average of (kgs, rate), None without kgs."""
    rows = list(rows)
    kgs = sum((k for k, _ in rows), ZERO)
    return _div(sum((k * r for k, r in rows), ZERO), kgs)


class Book:
    """The entries needed for any dates between `first` and `last`, read once; figures(a, b) works out some of them."""

    def __init__(self, units, first, last):
        self.units = list(units)
        between = {"date__gte": first, "date__lte": last}
        self.made = list(ProductionEntry.objects.filter(unit__in=self.units, **between).order_by()
                         .values_list("date", "unit_id", "count_id", "autoconer_kgs", "processing_kgs", "bags"))
        self.meter = {}
        for e in ElectricityEntry.objects.filter(**between).order_by():
            for code, field in METERS.items():
                if code in self.units and getattr(e, field):        # 0: the unit was not read that day
                    self.meter[e.date, code] = getattr(e, field)
        self.typed = defaultdict(lambda: ZERO)      # (part, day, unit) -> Rs
        for day, unit, head, amount in (CostAmount.objects.filter(sheet__unit__in=self.units, sheet__date__gte=first, sheet__date__lte=last)
                                        .order_by().values_list("sheet__date", "sheet__unit_id", "head_id", "amount")):
            part = head_part(head)
            if part and amount:
                self.typed[part, day, unit] += amount
        # rates: everything bought and doubled in the whole mill (bales and cones move between units), and sold. No dates in
        # these queries: figures() looks at the dates, so other dates find the same rows kept (core.querycache)
        bought = list(PurchaseOrder.objects.filter(category__in=(BALE_CATEGORY, PurchaseCategory.PACKAGING)).order_by()
                      .values_list("date", "category_id", "packaging_material", "quantity", "rate"))
        self.bales = [(d, q, r) for d, c, _, q, r in bought if c == BALE_CATEGORY]
        self.packs = [(d, m, q, r) for d, c, m, q, r in bought if c == PurchaseCategory.PACKAGING]
        self.doubled = [(d, name_key(got or sent), kgs, charge) for d, got, sent, kgs, charge in
                        DoublingRecord.objects.filter(received_kgs__gt=0).order_by()
                        .values_list("date", "received_count", "count", "received_kgs", "job_charge")]
        self.sold = [(s.date, name_key(s.count), s.kgs, s.basic_amount) for s in
                     SalesRecord.objects.filter(unit__in=self.units).exclude(count="").order_by("date", "id")
                     .only("date", "count", "kgs", "basic_amount", "category_id") if s.kgs and not is_wastage_sale(s)]
        self.settings = settings_of(self.units)

    # ---------------------------------------------------------------- one unit
    def _unit(self, code, made):
        """Power, labour and overhead of a kg of the unit, from its Production entries `made`."""
        kgs = defaultdict(lambda: ZERO)
        for day, _, _, yarn, _, _ in made:
            kgs[day] += yarn
        days = [d for d in kgs if kgs[d]]

        def per_kg(amounts):        # {day: amount} of the days entered
            return _div(sum(amounts.values(), ZERO), sum((kgs[d] for d in amounts), ZERO))

        read = {d: self.meter[d, code] for d in days if (d, code) in self.meter}
        paid = {part: {d: self.typed[part, d, code] for d in days if (part, d, code) in self.typed}
                for part in ("power", "labour", "overhead")}
        rate, upk = self.settings[RATE_KEY], per_kg(read)
        power = per_kg(paid["power"])
        if power is None and upk is not None and rate:
            power = upk * rate
        target = self.settings[target_key(code)]
        over = (upk - target) / target * 100 if upk is not None and target else None
        return {"code": code, "no": unit_no(code), "kgs": sum(kgs.values(), ZERO), "units": sum(read.values(), ZERO) if read else None,
                "read_kgs": sum((kgs[d] for d in read), ZERO), "upk": upk, "target": target, "over": over,
                "state": "" if over is None else "ok" if over <= 0 else "watch" if over <= HIGH else "high",
                "power": power, "labour": per_kg(paid["labour"]), "overhead": per_kg(paid["overhead"]) or ZERO,
                "days": len(days), "unread": [d for d in sorted(days) if d not in read],
                "unpaid": [d for d in sorted(days) if d not in paid["labour"]]}

    def _price(self, key, first, last):
        """(Rs a kg, date of the sale when it is older than the dates)"""
        sales = [s for s in self.sold if s[1] == key and s[0] <= last]
        inside = [s for s in sales if s[0] >= first]
        if inside:
            return sum(s[3] for s in inside) / sum(s[2] for s in inside), None
        return (sales[-1][3] / sales[-1][2], sales[-1][0]) if sales else (None, None)

    # ---------------------------------------------------------------- the page
    def figures(self, first, last):
        by_unit, cells, names = defaultdict(list), defaultdict(list), {}
        for row in self.made:
            if first <= row[0] <= last:
                by_unit[row[1]].append(row)
                cells[name_key(row[2]), row[1]].append(row)
                names.setdefault(name_key(row[2]), row[2])
        units = {code: self._unit(code, by_unit[code]) for code in self.units}
        bale = _average((q, r) for d, q, r in self.bales if d <= last)
        packs = {m: _average((q, r) for d, k, q, r in self.packs if k == m and d <= last) for m in PackagingMaterial.PER_BAG}
        bag = sum((n * packs[m] for m, n in PackagingMaterial.PER_BAG.items() if packs[m] is not None), ZERO) \
            if any(v is not None for v in packs.values()) else None

        counts = []
        for key, name in names.items():
            total, sums, lacks = ZERO, defaultdict(lambda: ZERO), set()
            charge = _average((k, c) for d, n, k, c in self.doubled if n == key and d <= last) if is_ply(name) else ZERO
            used = made_from = ZERO
            for code in self.units:
                rows = cells.get((key, code), [])
                kgs = sum((r[3] for r in rows), ZERO)
                if not kgs:
                    continue
                total += kgs
                known = [r for r in rows if r[4] is not None]       # Processing Kgs may be left empty
                fibre = sum((r[4] for r in known), ZERO)
                yarn = sum((r[3] for r in known), ZERO)
                per = {"fibre": _div(fibre, yarn) * bale if fibre and yarn and bale is not None else None,
                       "power": units[code]["power"], "labour": units[code]["labour"], "doubling": charge,
                       "packing": _div(sum(r[5] for r in rows) * bag, kgs) if bag is not None else None,
                       "overhead": units[code]["overhead"]}
                if fibre and yarn:
                    used, made_from = used + fibre, made_from + yarn
                for part, value in per.items():
                    if value is None:
                        lacks.add(part)
                    else:
                        sums[part] += value * kgs
            if not total:
                continue
            parts = {p: None if p in lacks else sums[p] / total for p, _, _ in PARTS}
            cost = sum((v for v in parts.values() if v is not None), ZERO)
            missing = [label for p, label, _ in PARTS if p in lacks and p in NEEDED]
            price, sold_on = self._price(key, first, last)
            margin = price - cost if price is not None and not missing else None
            counts.append({"name": name, "kgs": total, "parts": parts, "cost": cost, "missing": missing, "price": price, "sold_on": sold_on,
                           "margin": margin, "margin_pct": _div(margin * 100, price) if margin is not None else None,
                           "realisation": _div(made_from * 100, used),
                           "bars": [(label, color, parts[p], float(parts[p] / cost * 100)) for p, label, color in PARTS if parts[p]] if cost else []})
        counts.sort(key=lambda c: (is_ply(c["name"]), name_key(c["name"])))

        full = [c for c in counts if not c["missing"]]
        full_kgs = sum((c["kgs"] for c in full), ZERO)
        priced = [c for c in full if c["margin"] is not None]
        read = [u for u in units.values() if u["upk"] is not None]
        powered = [u for u in units.values() if u["power"] is not None and u["kgs"]]
        return {
            "counts": counts, "units": [units[code] for code in self.units], "kgs": sum((c["kgs"] for c in counts), ZERO),
            "full_kgs": full_kgs, "cost": _div(sum((c["cost"] * c["kgs"] for c in full), ZERO), full_kgs),
            "margin": _div(sum((c["margin"] * c["kgs"] for c in priced), ZERO), sum((c["kgs"] for c in priced), ZERO)),
            "used_units": sum((u["units"] for u in read), ZERO) if read else None,
            "upk": _div(sum((u["units"] for u in read), ZERO), sum((u["read_kgs"] for u in read), ZERO)),
            "power": _div(sum((u["power"] * u["kgs"] for u in powered), ZERO), sum((u["kgs"] for u in powered), ZERO)),
            "best": max(priced, key=lambda c: c["margin"], default=None), "worst": min(priced, key=lambda c: c["margin"], default=None),
            "bale": bale, "packs": packs,
        }

    def trend(self, last, days=7):
        """[(day, cost a kg, EB units a kg, costs not entered)] of the last days. The cost is that of what is entered so
        far; None without production, or when nothing is entered."""
        out = []
        for i in range(days - 1, -1, -1):
            day = last - timedelta(days=i)
            f = self.figures(day, day)
            cost = _div(sum((c["cost"] * c["kgs"] for c in f["counts"]), ZERO), f["kgs"])
            lacks = {part for c in f["counts"] for part in c["missing"]}
            out.append((day, cost or None, f["upk"], [label for _, label, _ in PARTS if label in lacks]))
        return out
