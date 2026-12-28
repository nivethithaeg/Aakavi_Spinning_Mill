"""Costing > Profit & Loss: a month in three views - the whole mill (with stock), each unit, each count.

Every line is either typed in for the month (ProfitLossEntry) or worked out from the entries of the other pages; a typed
figure is used instead of the worked-out one. Totals, rates and Rs/kg are always calculated, never typed.

Whole mill  income (closing stock + sales + other income) - expenses (opening stock + purchase + costs). Opening stock is
            last month's closing stock. Stock counts only when both are known; until then it is the profit before stock.
Own unit    kgs produced x selling price - its own costs. No stock: the same count may run in two units, and nothing says
            whose kg was sold.
Conversion  a conversion unit has stock of its own: a count with (P), such as 42s(P), is yarn from conversion. Its sales and
            doubling go to the conversion unit that gave yarn of that count, by the kgs received when there are several.
Count       staff, workers, power, canteen and overhead of a unit are shared by kgs x count: a finer count takes more
            spindle hours and power a kg.
Power       provisional = EB units x the power rate; final once the EB bill of the unit is entered.

A figure that cannot be worked out is None, never 0, and is listed in `missing`.
"""
import calendar
import re
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from conversion.models import ConversionRecord, ConversionWastage, PackagingMaterial
from core.grouping import name_key
from core.models import Config, DocStatus
from core.stock import BALE_CATEGORY, is_ply, is_wastage_sale
from doubling.models import DoublingRecord
from doubling.views import unit_no
from expenses.models import Expense
from purchase.models import PurchaseCategory, PurchaseOrder
from sales.models import SalesRecord
from spinning.models import YarnCount

from .models import CostAmount, ProfitLossEntry, ProfitLossLock
from .per_kg import RATE_KEY, ZERO, Book, _average, _div, head_part

STOCK = ["PSF", "PSF – Process", "PSF – Bag – Single", "PSF – Bag – Double", "PSF – DOB"]
# the stock of a conversion unit; between the process stock and the yarn at doubling comes the single yarn of each count
FIBRE_STOCK, PROCESS_STOCK, DOUBLING_STOCK, DOUBLE_STOCK, WASTE_STOCK = (
    "Fibre at the conversion unit", "Process stock", "Yarn at doubling (P)", "Double yarn (P)", "Waste stock")
# typed for each count of a conversion unit: "Transportation – 42s(P)"
TRANSPORT, WASTE_SALE, LIST_PRICE = "Transportation", "Waste sale", "Price-list rate"
PACKING_RATE = "Packing, Rs a kg received"
# standing figures, kept as business settings: (key, label, used when nothing is entered)
STANDARD = {"doubling": ("doubling_rate_per_count", "Doubling, Rs a kg for each count number", Decimal("0.52")),
            "packing": ("packing_per_kg", "Packing of own units, Rs a kg", Decimal("3"))}
CONVERSION_PACKING = Decimal("2.75")
PURCHASE, YARN_SALES, WASTE = "PSF purchase", "Yarn sales", "Waste"
STAFF, WORKERS, CANTEEN, EB = "Staff", "Worker expenses", "Canteen", "EB charges"
GENERAL = ["Bonus", "Testing charges", "Packing materials", "Electrical items", "Buffing charges", "Lath work", "Building work",
           "Machinery spares", "Service & spares", "Machine cleaning & petrol", "Telephone & internet", "Travelling expenses",
           "Stationeries", "Courier & parcel service", "Vehicle – diesel, petrol & maintenance", "Loading unloading + auto rent",
           "Freight charges", "HO expenses", "Rent"]
# section: (title, heads always shown)
EXPENSES = {
    "opening": ("Opening stock", STOCK),
    "purchase": ("PSF purchase", [PURCHASE]),
    "eb": ("EB charges", ["Roof top", "Unit 1 solar units", "Unit 3 solar units"]),
    "unit13": ("Unit 1 & 3 expenses", [STAFF, WORKERS, CANTEEN, "Van expenses", "PF & ESI", "Commission"]),
    "unit2": ("Unit 2 expenses", [STAFF, WORKERS, "Van rent", CANTEEN, "PF & ESI", "Commission"]),
    "general": ("General expenses", GENERAL),
    "jobwork": ("Doubling and conversion charges", ["Doubling charges", "Conversion charges"]),
    "bank": ("Bank charges + interest", ["Bank charges", "Bank interest", "Bank interest (TL & HP)", "Outside interest"]),
}
INCOME = {
    "closing": ("Closing stock", STOCK),
    "sales": ("Sales", [YARN_SALES, WASTE]),
    "other": ("Other income", ["Roof top", "PSF mamul rec", "Mess bill collect", "ESI + PF"]),
}
SECTIONS = {**EXPENSES, **INCOME}


def month_of(day):
    return day.replace(day=1)


def month_end(month):
    return month.replace(day=calendar.monthrange(month.year, month.month)[1])


def is_conversion(count):
    """42s(P): yarn from a conversion unit."""
    return bool(re.search(r"\(\s*p\s*\)", count or "", re.I))


def count_no(count):
    """The count that was spun: 57 for 57s, 2/57 and 57s(P); None without a number."""
    found = re.findall(r"\d+(?:\.\d+)?", count or "")
    number = Decimal(found[1] if "/" in count and len(found) > 1 else found[0]) if found else None
    return number or None


def _sum(values):
    """The total of what is known; None when nothing is."""
    values = [v for v in values if v is not None]
    return sum(values, ZERO) if values else None


def norm_key(pk):
    return f"count_norm_{pk}"


def eb_key(code):
    return f"eb_service_{code}"


def standing():
    """The figures that hold for every month: standard rates, the units/kg norm of a count, the EB service numbers."""
    saved = dict(Config.objects.filter(key__regex=r"^(count_norm_|eb_service_|doubling_rate_per_count$|packing_per_kg$)").values_list("key", "value"))

    def number(key):
        try:
            value = Decimal(saved.get(key) or "x")
        except InvalidOperation:
            return None
        return value if value.is_finite() and value >= 0 else None
    out = {name: default if number(key) is None else number(key) for name, (key, _, default) in STANDARD.items()}
    names = {norm_key(pk): name for pk, name in YarnCount.objects.values_list("pk", "name")}
    out["norms"] = {name_key(names[k]): number(k) for k in saved if k in names and number(k)}
    out["service"] = {k[len("eb_service_"):]: v for k, v in saved.items() if k.startswith("eb_service_") and v}
    return out


class Typed:
    """The typed figures of a month."""

    def __init__(self, month):
        self.rows = {}
        for e in ProfitLossEntry.objects.filter(month=month):
            self.rows.setdefault((e.section, name_key(e.party)), {})[e.head] = e

    def of(self, section, party=""):
        return self.rows.get((section, name_key(party)), {})

    def get(self, section, head, party=""):
        return self.of(section, party).get(head)


def line(head, typed=None, amount=None, kgs=None, note="", source="ERP"):
    """A line of the statement: the typed figure when there is one, else the worked-out `amount`."""
    if typed is not None and typed.amount is not None:
        amount, kgs, note, source = typed.amount, typed.kgs, "", "typed"
    return {"head": head, "amount": amount, "kgs": kgs, "rate": _div(amount, kgs) if kgs else None, "note": note,
            "source": source if amount is not None else ""}


def section(key, lines, base=None, base_note=""):
    """`base`: the production of the Rs/kg, or a dict of it by head where the lines differ (None: the others)."""
    of = base if isinstance(base, dict) else {None: base}
    shown = [dict(x, per_kg=_div(x["amount"], of.get(x["head"], of[None])) if x["amount"] is not None and not x["kgs"] else None) for x in lines]
    return {"key": key, "title": SECTIONS[key][0], "lines": shown, "total": _sum(x["amount"] for x in lines) or ZERO,
            "known": any(x["amount"] is not None for x in lines), "kgs": _sum(x["kgs"] for x in lines), "base_note": base_note}


class Month:
    """Reads the entries of a month once; whole(), unit() and conversion() work the views out."""

    def __init__(self, month, today, units, provisional=False, locked_before=None):
        """`provisional`: power at the estimated rate even where the EB bill is entered."""
        self.first, self.last = month, max(month, min(month_end(month), today))
        self.units, self.provisional = list(units), provisional
        self.locked_before, self.standard = locked_before, standing()       # the figures of the month before, when it is locked
        self.typed, self.before = Typed(month), Typed(month_of(month - timedelta(days=1)))
        self.book = Book(self.units, self.first, self.last)
        between = {"date__gte": self.first, "date__lte": self.last}
        self.bale = self._bale(self.last)
        rates = {m: _average((q, r) for d, k, q, r in self.book.packs if k == m and d <= self.last) for m in PackagingMaterial.PER_BAG}
        self.bag = _sum(n * rates[m] for m, n in PackagingMaterial.PER_BAG.items() if rates[m] is not None)
        self.made = defaultdict(list)
        for row in self.book.made:
            self.made[row[1]].append(row)
        # the cost heads of the Conversion cost page, per unit
        self.costs, self.cost_days = defaultdict(lambda: ZERO), defaultdict(set)
        for day, unit, head, amount in CostAmount.objects.filter(sheet__date__gte=self.first, sheet__date__lte=self.last).order_by() \
                .values_list("sheet__date", "sheet__unit_id", "head_id", "amount"):
            part = self._part(head)
            if part and amount:
                self.costs[unit, part] += amount
                self.cost_days[unit, "labour" if part in (STAFF, WORKERS) else part].add(day)
        self.sales = list(SalesRecord.objects.filter(**between).order_by().only("count", "kgs", "basic_amount", "category_id"))
        self.doubled = list(DoublingRecord.objects.filter(**between).order_by().only("count", "received_count", "received_kgs", "payment"))
        self.converted = list(ConversionRecord.objects.filter(date__lte=self.last).order_by("date", "id")
                              .only("date", "name", "count", "issued_kgs", "received_kgs", "wastage_kgs", "payment"))

    @staticmethod
    def _part(head):
        if re.search(r"canteen|food|mess\b", head or "", re.I):
            return CANTEEN
        part = head_part(head)
        if part == "labour":
            return WORKERS if re.search(r"labou?r|worker|wage", head, re.I) else STAFF
        return part         # power, overhead or None

    # ---------------------------------------------------------------- power
    def power(self, code):
        """The electricity of a unit: provisional (units x rate) and final (the bill)."""
        read = {d: u for (d, c), u in self.book.meter.items() if c == code}
        used, rate = _sum(read.values()), self.book.settings[RATE_KEY]
        estimate = used * rate if used is not None and rate else self.costs.get((code, "power"))
        bill = self.typed.get("bill", code)
        final = bill.amount if bill else None
        billed = final is not None
        return {"units": used, "rate": rate, "provisional": estimate, "final": final, "bill_units": bill.kgs if bill else None,
                "bill_rate": _div(final, bill.kgs) if bill and bill.kgs else None, "billed": billed,
                "variance": final - estimate if billed and estimate is not None else None,
                "amount": estimate if not billed or (self.provisional and estimate is not None) else final}

    def kgs(self, *codes):
        """Yarn produced (autoconer kgs), or the typed production of the month."""
        total = ZERO
        for code in codes:
            typed = self.typed.get("production", code)
            total += typed.kgs if typed and typed.kgs is not None else sum((r[3] for r in self.made.get(code, ())), ZERO)
        return total

    # ---------------------------------------------------------------- the whole mill
    def _expenses(self):
        """Daily expenses by line. The description names the head, else the line is the category."""
        found, left_out = defaultdict(lambda: ZERO), ZERO
        heads = {k: sorted(EXPENSES[k][1], key=len, reverse=True) for k in ("unit13", "unit2", "general")}
        for unit, group, category, text, amount in (
                Expense.objects.filter(status=DocStatus.POSTED, date__gte=self.first, date__lte=self.last).order_by()
                .values_list("unit__code", "category__group", "category__name", "description", "amount")):
            counted = category.casefold() in ("material payable", "conversion", "doubling") or group == "LABOUR" \
                or head_part(category) != "overhead" or re.search(r"\bsalar|\bwages\b|\beb\b|electricity bill", text or "", re.I)
            if counted:
                left_out += amount
                continue
            text = (text or "").casefold()
            where = next(((k, h) for k in ("unit2" if unit == "U2" else "unit13", "general") for h in heads[k]
                          if h.casefold() in text), None)
            found[where or ("general", "Machinery spares" if category == "Spares" else f"Daily expenses – {category}")] += amount
        return found, left_out

    def _lines(self, key, auto=None, extra=()):
        """The lines of a section: the heads always shown, the worked-out ones, then the heads typed in besides."""
        auto = auto or {}
        typed = self.typed.of(key)
        heads = list(dict.fromkeys([*extra, *SECTIONS[key][1], *auto, *typed]))
        return [line(h, typed.get(h), **auto.get(h, {})) for h in heads]

    def _stock(self, key, heads, party="", before_key="closing"):
        """The opening stock is last month's closing stock, unless it is typed."""
        typed, last_month = self.typed.of(key, party), self.before.of(before_key, party) if before_key else {}
        out = []
        for h in dict.fromkeys([*heads, *last_month, *typed]):
            old = last_month.get(h)
            out.append(line(h, typed.get(h), old.amount if old else None, old.kgs if old else None, source="last month"))
        return out

    def whole(self):
        made, total = {c: self.kgs(c) for c in self.units}, self.kgs(*self.units)
        between = {"date__gte": self.first, "date__lte": self.last}
        spent, left_out = self._expenses()
        # bought in the month, without GST
        bought = defaultdict(lambda: [ZERO, ZERO])
        for category, qty, rate in PurchaseOrder.objects.filter(**between).order_by().values_list("category_id", "quantity", "rate"):
            bought[category][0] += qty
            bought[category][1] += qty * rate
        general = {h: {"amount": v} for (k, h), v in spent.items() if k == "general"}
        for category, (_, amount) in bought.items():
            if category == PurchaseCategory.PACKAGING:
                head = "Packing materials"
            elif category != BALE_CATEGORY:
                head = f"Purchase – {category}"
            else:
                continue
            general[head] = {"amount": amount + general.get(head, {}).get("amount", ZERO)}
        power = {c: self.power(c) for c in self.units}

        def eb(code):
            p = power[code]
            return {"amount": p["amount"], "note": "" if p["amount"] is None else "EB bill" if p["amount"] == p["final"]
                    else "provisional: EB units × estimated rate"}

        def wages(key, codes):
            out = {h: {"amount": v} for (k, h), v in spent.items() if k == key}
            for head in (STAFF, WORKERS):
                amount = _sum(self.costs.get((c, head)) for c in codes)
                if amount is not None:
                    out[head] = {"amount": amount + out.get(head, {}).get("amount", ZERO), "note": "Conversion cost page"}
            return out

        ones = [c for c in self.units if c != "U2"]

        def eb_name(code):
            number = self.standard["service"].get(code)
            return f"{EB} – Unit {unit_no(code)}" + (f" ({number})" if number else "")
        one_three, two = sum((made[c] for c in ones), ZERO), made.get("U2", ZERO)
        unit2 = wages("unit2", ["U2"])
        if "U2" in power:
            unit2[EB] = eb("U2")
        bales = bought.get(BALE_CATEGORY)
        doubling, conversion = _sum(d.payment for d in self.doubled if d.payment), \
            _sum(c.payment for c in self.converted if c.date >= self.first and c.payment)
        expenses = [
            section("opening", self._stock("opening", STOCK)),
            section("purchase", self._lines("purchase", {PURCHASE: {"kgs": bales[0], "amount": bales[1]}} if bales else None)),
            section("eb", self._lines("eb", {eb_name(c): eb(c) for c in ones}, [eb_name(c) for c in ones])
                    + [line(h, e) for h, e in self.typed.of("adjust").items()],
                    {None: one_three, **{eb_name(c): made[c] for c in ones}}, "the production of the unit, others on Unit 1 & 3"),
            section("unit13", self._lines("unit13", wages("unit13", ones)), one_three, "Unit 1 & 3 production"),
            section("unit2", self._lines("unit2", unit2), two, "Unit 2 production"),
            section("general", self._lines("general", general), total, "total production"),
            section("jobwork", self._lines("jobwork", {"Doubling charges": {"amount": doubling}, "Conversion charges": {"amount": conversion}})),
            section("bank", self._lines("bank")),
        ]
        yarn = [s for s in self.sales if not is_wastage_sale(s)]
        waste = [s for s in self.sales if is_wastage_sale(s)]

        def sold(rows):
            return {"kgs": sum((s.kgs for s in rows), ZERO), "amount": sum((s.basic_amount for s in rows), ZERO)} if rows else {}
        income = [section("closing", self._stock("closing", STOCK, before_key=None)),
                  section("sales", self._lines("sales", {YARN_SALES: sold(yarn), WASTE: sold(waste)})),
                  section("other", self._lines("other"))]

        with_stock = expenses[0]["known"] and income[0]["known"]
        spent_total = sum((s["total"] for s in expenses if with_stock or s["key"] != "opening"), ZERO)
        earned = sum((s["total"] for s in income if with_stock or s["key"] != "closing"), ZERO)
        busy = [c for c in self.units if made[c]]
        missing = []
        if not expenses[0]["known"]:
            missing.append("Opening stock")
        if not income[0]["known"]:
            missing.append("Closing stock")
        for s, name in ((expenses[1], "PSF purchase"), (income[1], "Sales")):
            if not s["known"]:
                missing.append(name)
        missing += [f"Unit {unit_no(c)} electricity" for c in busy if power[c]["amount"] is None]
        for s, name in ((expenses[3], "Unit 1 & 3"), (expenses[4], "Unit 2")):
            if (one_three if s["key"] == "unit13" else two) and not any(x["amount"] for x in s["lines"] if x["head"] in (STAFF, WORKERS)):
                missing.append(f"{name} staff and worker salary")
        return {
            "expenses": expenses, "income": income, "spent": spent_total, "earned": earned, "profit": earned - spent_total,
            "with_stock": with_stock, "kgs": total, "per_kg": _div(earned - spent_total, total), "made": [(unit_no(c), made[c]) for c in self.units],
            "opening": expenses[0]["total"], "closing": income[0]["total"], "stock_change": income[0]["total"] - expenses[0]["total"], "stock_fall": expenses[0]["total"] - income[0]["total"],
            "sales": income[1]["total"], "sales_line": income[1]["lines"][0], "waste": income[1]["lines"][1]["amount"], "missing": missing,
            "final": bool(busy) and all(power[c]["billed"] for c in busy), "left_out": left_out,
            "power": {"provisional": _sum(p["provisional"] for p in power.values()), "final": _sum(p["final"] for p in power.values()),
                      "variance": _sum(p["variance"] for p in power.values())},
        }

    # ---------------------------------------------------------------- an own unit, and its counts
    def unit(self, code):
        rows, by_count = [r for r in self.made.get(code, ())], {}
        for r in rows:
            by_count.setdefault(name_key(r[2]), []).append(r)
        kgs = sum((r[3] for r in rows), ZERO)
        power, no = self.power(code), unit_no(code)
        solar = self.typed.get("eb", f"Unit {no} solar units")
        solar = solar.amount if solar else None
        pool = {"power": _sum([power["amount"], solar]), STAFF: self.costs.get((code, STAFF)), WORKERS: self.costs.get((code, WORKERS)),
                CANTEEN: self.costs.get((code, CANTEEN)), "overhead": self.costs.get((code, "overhead"))}
        shared, missing = _sum(pool.values()) or ZERO, []
        if kgs and power["amount"] is None:
            missing.append("electricity")
        if kgs and pool[STAFF] is None and pool[WORKERS] is None:
            missing.append("staff and worker salary")
        numbers = {key: count_no(found[0][2]) for key, found in by_count.items()}
        flat = any(n is None for n in numbers.values())         # a count without a number: shared by the kgs alone
        made = {key: sum((r[3] for r in found), ZERO) for key, found in by_count.items()}
        norms = {key: self.standard["norms"].get(key) for key in by_count}
        normed = bool(norms) and all(norms.values())        # only when every count of the unit has one: a norm and a count do not mix
        factor = norms if normed else dict.fromkeys(by_count, 1) if flat else numbers
        targets = {name_key(h): e.kgs for h, e in self.typed.of("target", code).items()}
        weights = {key: made[key] * factor[key] for key in by_count}
        weight = sum(weights.values(), ZERO)

        counts = []
        for key, found in by_count.items():
            if not made[key]:
                continue
            known = [r for r in found if r[4] is not None]
            used, yarn = sum((r[4] for r in known), ZERO), sum((r[3] for r in known), ZERO)
            fibre = used / yarn * made[key] * self.bale if used and yarn and self.bale is not None else None
            charge = _average((k, c) for d, n, k, c in self.book.doubled if n == key and d <= self.last) if is_ply(found[0][2]) else ZERO
            if charge is None and numbers[key]:
                charge = self.standard["doubling"] * numbers[key]
            price, sold_on = self.book._price(key, self.first, self.last)
            lacks = [t for t, v in (("fibre", fibre), ("doubling charge", charge), ("selling price", price)) if v is None]
            share = weights[key] / weight if weight else ZERO
            packing = sum(r[5] for r in found) * self.bag if self.bag is not None else self.standard["packing"] * made[key]
            cost = shared * share + (fibre or ZERO) + (packing or ZERO) + (charge or ZERO) * made[key]
            value = price * made[key] if price is not None else None
            profit = value - cost if value is not None and not lacks and not missing else None
            counts.append({"name": found[0][2], "kgs": made[key], "number": numbers[key], "factor": factor[key], "target": targets.get(key),
                           "reached": _div(made[key] * 100, targets.get(key)), "weight": weights[key], "share": share * 100, "price": price,
                           "sold_on": sold_on, "fibre": fibre, "doubling": charge * made[key] if charge is not None else None, "packing": packing,
                           "shared": shared * share, "cost": cost, "value": value, "profit": profit, "lacks": lacks,
                           "units": power["units"] * share if power["units"] is not None else None})
        for c in counts:
            c["per"] = {k: _div(c[k], c["kgs"]) for k in ("fibre", "doubling", "packing", "shared", "cost", "profit", "units")}
            c["margin"] = _div(c["profit"] * 100, c["value"]) if c["profit"] is not None and c["value"] else None
        counts.sort(key=lambda c: (c["number"] or ZERO, name_key(c["name"])))
        for what in ("fibre", "doubling charge", "selling price"):
            names = [c["name"] for c in counts if what in c["lacks"]]
            if names:
                missing.append(f"{what} of {', '.join(names)}")

        def total(k):
            return _sum(c[k] for c in counts)
        days = {r[0] for r in rows if r[3]}
        gaps = []           # days with production but without the figure: the cost is higher than shown
        if not power["billed"] and power["amount"] is not None:
            gaps.append(("electricity", len(days - {d for d, c in self.book.meter if c == code} - self.cost_days.get((code, "power"), set()))))
        if pool[STAFF] is not None or pool[WORKERS] is not None:
            gaps.append(("staff and worker salary", len(days - self.cost_days.get((code, "labour"), set()))))
        heads = [("Fibre", total("fibre"), "Processing kgs × average bale rate, wastage included"),
                 ("Electricity", pool["power"], self._power_note(power, kgs, solar)),
                 ("Staff", pool[STAFF], "Conversion cost page"), ("Workers", pool[WORKERS], "Conversion cost page"),
                 ("Canteen / food", pool[CANTEEN], "Conversion cost page"), ("Overhead", pool["overhead"], "Other heads of the Conversion cost page"),
                 ("Packing", total("packing"), "Bags × cones, cone covers and sack" if self.bag is not None else "Standard rate a kg"),
                 ("Doubling charges", total("doubling") or None, "Job charge of the count, else standard rate × count")]
        value, cost = total("value"), sum((v for _, v, _ in heads if v is not None), ZERO)
        profit = value - cost if value is not None and not missing else None
        return {"id": code, "name": f"Unit {no}", "own": True, "kgs": kgs, "value": value, "cost": cost, "profit": profit, "missing": missing,
                "lines": [{"head": h, "amount": v, "note": n, "per_kg": _div(v, kgs)} for h, v, n in heads], "counts": counts, "power": power,
                "cost_per_kg": _div(cost, kgs), "value_per_kg": _div(value, kgs), "per_kg": _div(profit, kgs),
                "margin": _div(profit * 100, value) if profit is not None and value else None, "weight": weight, "flat": flat and not normed, "normed": normed, "shared": shared,
                "power_used": pool["power"],
                "gaps": [g for g in gaps if g[1]]}

    @staticmethod
    def _power_note(p, kgs, solar):
        if p["amount"] is None:
            return ""
        text = "EB bill" if p["amount"] == p["final"] else "provisional"
        if p["units"] is not None:
            text += f" · {p['units']:,.0f} units" + (f" · {p['units'] / kgs:.2f} units/kg" if kgs else "")
        return text + (" · with solar units" if solar else "")

    # ---------------------------------------------------------------- conversion units
    def _read_conversions(self):
        """Every entry with (P) yarn up to the end of the month: stock runs on from the months before."""
        till = {"date__lte": self.last}
        self.p_doubled = [(d, c) for d in DoublingRecord.objects.filter(**till).order_by("date", "id")
                          .only("date", "count", "received_count", "issued_kgs", "received_kgs", "pending_kgs", "job_charge")
                          for c in [next((c for c in (d.count, d.received_count) if is_conversion(c)), None)] if c]
        self.p_sales = [s for s in SalesRecord.objects.filter(count__contains="(", **till).order_by().only("date", "count", "kgs", "basic_amount", "category_id")
                        if is_conversion(s.count) and not is_wastage_sale(s)]
        self.lost = [(d, name_key(n), k) for d, n, k in ConversionWastage.objects.filter(**till).order_by().values_list("date", "name", "received_kgs")]
        self.conv_typed = list(ProfitLossEntry.objects.filter(month__lte=self.first, section__in=("conv_open", "conv_close", "conv_other")).order_by("month", "id"))
        self.given = defaultdict(lambda: ZERO)       # (count, conversion unit) -> kgs received so far
        for c in self.converted:
            self.given[count_no(c.count), name_key(c.name)] += c.received_kgs

    def _share(self, number, party):
        """Yarn of a count from several conversion units: shared by the kgs each one gave."""
        whole = sum((v for (n, _), v in self.given.items() if n == number), ZERO)
        return self.given.get((number, party), ZERO) / whole if whole else ZERO

    def conversions(self):
        """The conversion units with entries or typed figures, by name."""
        self._read_conversions()
        names = {}
        for c in self.converted:
            names.setdefault(name_key(c.name), " ".join(c.name.split()))
        for e in self.conv_typed:
            names.setdefault(name_key(e.party), e.party)
        found = [self._conversion(key, name) for key, name in sorted(names.items())]
        return [c for c in found if c["counts"] or any(x["opening"]["amount"] or x["closing"]["amount"] or x["opening"]["kgs"] or x["closing"]["kgs"] for x in c["stock"])]

    def unmatched(self):
        """Counts with (P) sold this month that no conversion unit has given yet."""
        given = {number for (number, _), kgs in self.given.items() if kgs}
        return sorted({s.count for s in self.p_sales if s.date >= self.first and count_no(s.count) not in given})

    def _doubling_rate(self, number, till):
        """Rs a kg for doubling a (P) count: the average job charge so far, else the standard rate x count."""
        got = _average((d.received_kgs, d.job_charge) for d, c in self.p_doubled if count_no(c) == number and d.date <= till)
        return got if got is not None else self.standard["doubling"] * (number or ZERO)

    def _cost_rate(self, key, number, till):
        """What a kg of (P) yarn has cost so far: fibre with its wastage, the conversion charge and the doubling charge, which
        is counted when the yarn is received."""
        rows = [c for c in self.converted if name_key(c.name) == key and count_no(c.count) == number and c.date <= till]
        kgs, bale = sum((c.received_kgs for c in rows), ZERO), self._bale(till)
        if not kgs or bale is None:
            return None
        return bale * (kgs + sum((c.wastage_kgs for c in rows), ZERO)) / kgs + sum((c.payment for c in rows), ZERO) / kgs + self._doubling_rate(number, till)

    def _bale(self, till):
        return _average((q, r) for d, q, r in self.book.bales if d <= till)

    def _stock_at(self, key, till):
        """{head: (kgs, rate)} at the end of a day, from the last typed quantity of the head and the entries after it."""
        mine = [c for c in self.converted if name_key(c.name) == key]
        numbers = sorted({count_no(c.count) for c in mine if c.received_kgs and count_no(c.count)})
        typed = [e for e in self.conv_typed if name_key(e.party) == key and e.kgs is not None]

        def kgs(head, moves):
            start, after = ZERO, None
            for e in typed:
                day = month_end(e.month) if e.section == "conv_close" else e.month - timedelta(days=1)
                if e.head == head and e.section != "conv_other" and day <= till and (after is None or day >= after):
                    start, after = e.kgs, day
            return start + sum((k for d, k in moves if d <= till and (after is None or d > after)), ZERO)
        doubled = [(d, count_no(c), self._share(count_no(c), key)) for d, c in self.p_doubled]
        sold = [(s, count_no(s.count), self._share(count_no(s.count), key)) for s in self.p_sales]
        out = {}
        process = kgs(PROCESS_STOCK, [])
        out[FIBRE_STOCK] = kgs(FIBRE_STOCK, [(c.date, c.issued_kgs - c.received_kgs - c.wastage_kgs) for c in mine])
        if not any(e.head == FIBRE_STOCK and month_end(e.month) >= till for e in typed):
            out[FIBRE_STOCK] -= process         # the entries do not say what is already in process
        out[PROCESS_STOCK] = process
        double = kgs(DOUBLE_STOCK, [(d.date, d.received_kgs * p) for d, _, p in doubled] + [(s.date, -s.kgs * p) for s, _, p in sold if is_ply(s.count)])
        for n in numbers:
            head = single_stock(n)
            single = kgs(head, [(c.date, c.received_kgs) for c in mine if count_no(c.count) == n] + [(d.date, -d.issued_kgs * p) for d, m, p in doubled if m == n]
                         + [(s.date, -s.kgs * p) for s, m, p in sold if m == n and not is_ply(s.count)])
            if single < 0 < double:         # sold as 42s(P), but it was doubled yarn
                moved = min(-single, double)
                single, double = single + moved, double - moved
            out[head] = single
        out[DOUBLING_STOCK] = kgs(DOUBLING_STOCK, [(d.date, d.pending_kgs * p) for d, _, p in doubled])
        out[DOUBLE_STOCK] = double
        waste = [e for e in self.conv_typed if name_key(e.party) == key and e.section == "conv_other" and e.head.startswith(WASTE_SALE)]

        def waste_sold(e):          # without kgs, all the wastage of the count in that month was sold
            if e.kgs is not None or (e.rate is None and e.amount is None):
                return e.kgs or ZERO
            return sum((c.wastage_kgs for c in mine if month_of(c.date) == e.month and e.head == f"{WASTE_SALE} – {conversion_count(count_no(c.count))}"), ZERO)
        out[WASTE_STOCK] = kgs(WASTE_STOCK, [(d, k) for d, n, k in self.lost if n == key] + [(min(month_end(e.month), self.last), -waste_sold(e)) for e in waste])
        cost = {n: self._cost_rate(key, n, till) for n in numbers}
        yarn = _average((self.given[n, key], r) for n, r in cost.items() if r is not None)
        waste_rate = next((e.rate for e in reversed(waste) if e.rate is not None and e.month <= till), ZERO)
        rates = {FIBRE_STOCK: self._bale(till), PROCESS_STOCK: self._bale(till), DOUBLING_STOCK: yarn, DOUBLE_STOCK: yarn, WASTE_STOCK: waste_rate,
                 **{single_stock(n): r for n, r in cost.items()}}
        return {h: (k, rates[h]) for h, k in out.items()}

    def _conversion_stock(self, key, name):
        """[{head, opening, closing, change}]. The opening stock is the closing stock of the month before."""
        before = self.first - timedelta(days=1)
        locked = next((c for c in (self.locked_before or {}).get("conversions", ()) if name_key(c["name"]) == key), None)

        def lines(found, *typed):
            out = {}
            for h in dict.fromkeys([*found, *(h for t in typed for h in t)]):
                e = next((t[h] for t in typed if h in t), None)
                auto_kgs, auto_rate = found.get(h, (None, None))
                kgs = e.kgs if e is not None and e.kgs is not None else auto_kgs
                rate = e.rate if e is not None and e.rate is not None else auto_rate
                amount = e.amount if e is not None and e.amount is not None else ZERO if kgs is not None and kgs <= 0 else _times(kgs, rate)
                out[h] = {"head": h, "kgs": kgs, "rate": _div(amount, kgs) if amount and kgs else rate, "amount": amount, "note": "",
                          "source": "typed" if e is not None else "ERP", "auto_kgs": auto_kgs, "auto_rate": auto_rate}
            return out
        opening = lines(self._stock_at(key, before), self.typed.of("conv_open", name), self.before.of("conv_close", name))
        if locked:          # the locked figures of last month stay what they were
            opening.update({x["head"]: dict(x["closing"], source="last month") for x in locked["stock"]})
        closing = lines(self._stock_at(key, self.last), self.typed.of("conv_close", name))
        blank = {"kgs": None, "rate": None, "amount": None, "source": "", "note": "", "auto_kgs": None, "auto_rate": None}
        heads = dict.fromkeys([*closing, *opening])
        out = [{"head": h, "opening": opening.get(h) or dict(blank, head=h), "closing": closing.get(h) or dict(blank, head=h)} for h in heads]
        for x in out:
            x["change"] = (x["closing"]["amount"] or ZERO) - (x["opening"]["amount"] or ZERO)
        return out

    def _conversion(self, key, name):
        rows = [c for c in self.converted if name_key(c.name) == key and c.date >= self.first]
        other = self.typed.of("conv_other", name)
        packing = other.get(PACKING_RATE)
        packing = packing.rate if packing is not None and packing.rate is not None else CONVERSION_PACKING
        groups, bale = {}, self._bale(self.last)

        def group(number):
            return groups.setdefault(number, dict.fromkeys(("issued", "received", "lost", "charge", "sold", "sales"), ZERO))
        for c in rows:
            g = group(count_no(c.count))
            for field, value in (("issued", c.issued_kgs), ("received", c.received_kgs), ("lost", c.wastage_kgs), ("charge", c.payment)):
                g[field] += value
        for s in self.p_sales:
            part = self._share(count_no(s.count), key) if s.date >= self.first else ZERO
            if part:
                g = group(count_no(s.count))
                g["sold"], g["sales"] = g["sold"] + s.kgs * part, g["sales"] + s.basic_amount * part
        for head, e in other.items():
            if " – " in head and head.split(" – ")[0] in (TRANSPORT, WASTE_SALE) and (e.amount or e.kgs):
                group(count_no(head.split(" – ")[1]))

        counts = []
        for number, g in sorted(groups.items(), key=lambda kv: kv[0] or ZERO):
            label = conversion_count(number)
            transport, waste, listed = (other.get(f"{h} – {label}") for h in (TRANSPORT, WASTE_SALE, LIST_PRICE))
            transport = transport.amount if transport is not None and transport.amount is not None else ZERO
            waste_kgs = waste.kgs if waste is not None and waste.kgs is not None else g["lost"]
            waste_rate = waste.rate if waste is not None else None
            waste_sale = ZERO if waste is None else waste.amount if waste.amount is not None else _times(waste_kgs, waste_rate) or ZERO
            fibre = g["issued"] * bale if bale is not None else None if g["issued"] else ZERO
            doubling_rate = self._doubling_rate(number, self.last)
            doubling = g["received"] * doubling_rate
            cost = (fibre or ZERO) + g["charge"] + doubling + g["received"] * packing + transport
            known = fibre is not None
            price, listed = _div(g["sales"], g["sold"]), listed.rate if listed is not None else None
            charge_rate = _div(g["charge"], g["received"])
            counts.append({**g, "name": label, "number": number, "fibre": fibre, "doubling": doubling, "doubling_rate": doubling_rate, "packing": g["received"] * packing,
                           "transport": transport, "waste_kgs": waste_kgs, "waste_rate": waste_rate if waste_rate is not None else _div(waste_sale, waste_kgs),
                           "waste_sale": waste_sale, "cost": cost, "price": price, "charge_rate": charge_rate,
                           "charge_per_count": _div(charge_rate, number), "doubling_per_count": _div(doubling_rate, number), "fibre_rate": bale,
                           "fibre_per_kg": _div(fibre, g["received"]), "cost_per_kg": _div(cost, g["received"]) if known else None,
                           "before_waste": g["sales"] - cost if known else None, "profit": g["sales"] + waste_sale - cost if known else None,
                           "list_price": listed, "list_sales": _times(g["received"], listed), "list_profit": g["received"] * listed - cost if known and listed is not None else None})
            c = counts[-1]
            c["profit_per_kg"] = _div(c["profit"], g["received"])

        def total(k):
            return _sum(c[k] for c in counts) or ZERO
        stock = self._conversion_stock(key, name)
        missing = ["fibre rate (no bales bought yet)"] if any(c["fibre"] is None for c in counts) else []
        unvalued = [x["head"] for x in stock if any(x[s]["kgs"] and x[s]["kgs"] > 0 and x[s]["amount"] is None for s in ("opening", "closing"))]
        if unvalued and not missing:
            missing.append(f"rate of the stock: {', '.join(unvalued)}")
        below = [x["head"] for x in stock if any((x[s]["kgs"] or ZERO) < 0 for s in ("opening", "closing"))]
        first, last = (_sum(x[s]["amount"] for x in stock) or ZERO for s in ("opening", "closing"))
        kgs, revenue, cost = total("received"), total("sales") + total("waste_sale"), total("cost")
        before = revenue - cost if not missing else None
        profit = before + last - first if before is not None else None
        return {"id": "", "name": name, "own": False, "kgs": kgs, "issued": total("issued"), "lost": total("lost"), "counts": counts, "value": revenue,
                "sales": total("sales"), "waste_sale": total("waste_sale"), "packing_rate": packing, "cost": cost, "below": below, "numbers": sorted(
                    {n for (n, k), v in self.given.items() if k == key and v and n} | {c["number"] for c in counts if c["number"]}),
                "lines": [{"head": h, "amount": v, "note": n, "per_kg": _div(v, kgs)} for h, v, n in (
                    ("Fibre issued", None if any(c["fibre"] is None for c in counts) else total("fibre"), "Issued kgs × average bale rate"),
                    ("Conversion charge", total("charge"), "Job charge of the conversion entries, on received kgs"),
                    ("Doubling charge", total("doubling"), "On received kgs"), ("Packing", total("packing"), f"₹{packing:.2f} a kg received"),
                    ("Transportation", total("transport"), "Total amount"))],
                "stock": stock, "opening": first, "closing": last, "stock_change": last - first, "with_stock": True, "missing": missing,
                "before_stock": before, "profit": profit, "cost_per_kg": _div(cost, kgs) if not missing else None, "per_kg": _div(profit, kgs),
                "margin": _div(profit * 100, revenue) if profit is not None and revenue else None}


def _times(kgs, rate):
    return None if kgs is None or rate is None else kgs * rate


def single_stock(number):
    return f"Single yarn (P) – {number:f}s"


def conversion_count(number):
    return f"{number:f}s(P)" if number else "No count yet"


def figures(month, today, units, provisional=False):
    lock = ProfitLossLock.objects.filter(month=month_of(month - timedelta(days=1))).first()
    m = Month(month, today, units, provisional, unpack(lock.locked_figures) if lock else None)
    conversions = [dict(c, id=f"C{i}") for i, c in enumerate(m.conversions(), 1)]
    return {"first": m.first, "last": m.last, "whole": m.whole(), "units": [m.unit(c) for c in units], "conversions": conversions, "unmatched": m.unmatched()}


# ---------------------------------------------------------------- a locked month keeps its figures
def pack(value):
    """The figures as JSON; unpack() gives them back."""
    if isinstance(value, dict):
        return {str(k): pack(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [pack(v) for v in value]
    if isinstance(value, Decimal):
        return {"$n": str(value)}
    return {"$d": value.isoformat()} if isinstance(value, date) else value


def unpack(value):
    if isinstance(value, dict):
        if "$n" in value:
            return Decimal(value["$n"])
        return date.fromisoformat(value["$d"]) if "$d" in value else {k: unpack(v) for k, v in value.items()}
    return [unpack(v) for v in value] if isinstance(value, list) else value


def difference_head(code, month):
    return f"EB difference of Unit {unit_no(code)}, {month:%m-%Y}"


def post_differences(month, lock, today):
    """The EB bill of a locked month: the month stays as it is, and what the bill is above or below the locked figure goes into
    the running month."""
    running = month_of(today)
    for u in unpack(lock.locked_figures)["units"]:
        head, bill = difference_head(u["id"], month), ProfitLossEntry.objects.filter(month=month, section="bill", head=u["id"]).first()
        posted = ProfitLossEntry.objects.filter(section="adjust", head=head)
        due = bill.amount - (u["power"]["amount"] or ZERO) if bill is not None and bill.amount is not None else ZERO
        due -= sum((e.amount for e in posted.exclude(month=running)), ZERO)
        now = posted.filter(month=running).first()
        if not due:
            if now:
                now.delete()
        elif now is None:
            ProfitLossEntry.objects.create(month=running, section="adjust", head=head, amount=due)
        elif now.amount != due:
            now.amount = due
            now.save()


def next_month(month):
    return month_of(month_end(month) + timedelta(days=1))


def parse_month(text, today):
    """2026-11 -> 1 November 2026; anything else, or a month to come, is this month."""
    found = re.fullmatch(r"(\d{4})-(\d{2})", text or "")
    try:
        month = date(int(found[1]), int(found[2]), 1) if found else month_of(today)
    except ValueError:
        month = month_of(today)
    return month if date(2000, 1, 1) <= month <= month_of(today) else month_of(today)
