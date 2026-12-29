"""Inventory stock of each unit. Nothing is typed in here: every figure follows from the entries of the other pages.

Bale stock       = Purchase orders (Material payable) quantity, plus transfers in, less transfers out, what was issued to
                   conversion units and the Processing Kgs of the Production entries
From the Production entries:
Process stock    = all the Processing Kgs added up (they are taken off the bale stock); spinning does not lower it
Autoconer stock  = total Spinning Kgs less total Processing Kgs less total Autoconer Kgs (which go into the single yarn
                   stock), of each unit; never below 0
Cone, Cone Cover, Sack = Purchase orders (Packaging material, that one) quantity, less what the Production entries bags
                   used: 40 cones, 40 cone covers and 1 sack a bag, plus / less transfers. The bags count only
                   for what that unit has purchased or received: without any sacks, for example, the sacks stay 0.
Single yarn, Double yarn = every movement in and out by count, see core/stock.py: production, purchases, conversion and
                   doubling received, less sales and what was issued to doubling
Wastage          = Production wastage entries kgs, Doubling wastage and Conversion wastage received kgs,
                   each in its own column (wastage entries without a unit are left out)
Other purchase categories (added on the Purchase page): a column each, the quantity of its Purchase orders
"""
from decimal import Decimal
from urllib.parse import urlencode

from django.db.models import Sum
from django.http import Http404
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date

from conversion.models import ConversionRecord, ConversionWastage, PackagingMaterial
from doubling.models import DoublingWastage
from doubling.views import unit_no
from purchase.models import PurchaseCategory, PurchaseOrder
from spinning.models import ProductionEntry, WastageEntry
from stock_transfer.models import Transfer, TransferCategory

from .cached import cached
from .exports import export
from .models import Unit, has_perm
from .stock import BALE, DOUBLE, SINGLE, balances, moves
from .views import need, scope_ids

ZERO = Decimal("0")
BALES = "Bale stock"
PER_BAG = PackagingMaterial.PER_BAG
WASTAGE = {"wastage_production": "Production wastage", "wastage_doubling": "Doubling wastage",
           "wastage_conversion": "Conversion wastage"}
STAGES = {"process": "Process stock", "autoconer": "Autoconer stock"}
COLUMNS = ["Unit", BALES, "Single yarn count", "Single yarn bags", *PER_BAG, "Double yarn count", "Double yarn bags",
           *(f"{label} (kgs)" for label in WASTAGE.values()), *(f"{label} (kgs)" for label in STAGES.values())]


def other_categories():
    """Purchase categories added on the Purchase page, other than bales (Material payable) and packaging material."""
    return [c for c in PurchaseCategory.objects.values_list("name", flat=True)
            if c not in ("Material payable", PurchaseCategory.PACKAGING)
            and c.casefold() not in [y.casefold() for y in PurchaseCategory.YARN]]


class Stock:
    """A figure and the parts it is made of: [(label, signed quantity, link to its details or "")]."""

    def __init__(self, *parts):
        self.parts = [(label, Decimal(value), *(link or [""])) for label, value, *link in parts if value or label == "Purchased"]
        self.value = sum((part[1] for part in self.parts), ZERO)


def stock_by_unit(unit_ids, as_of):
    """[(unit code, {"bale", each of PER_BAG, "wastage": Stock})] up to and including the date."""
    def totals(model, field, unit="unit", **match):
        rows = model.objects.filter(date__lte=as_of, **{f"{unit}__pk__in": unit_ids}, **match)
        return dict(rows.order_by().values_list(f"{unit}_id").annotate(Sum(field)))

    def purchases(category, material=None):
        return add((u, qty) for u, c, m, qty in bought_rows if c == category and material in (None, m))

    def transfers(category, material=None):
        rows = [row for row in moved_rows if row[2] == category and material in (None, row[3])]
        return add((to, qty) for _, to, _, _, qty in rows), add((sent, qty) for sent, _, _, _, qty in rows)

    def add(rows):
        out = {}
        for u, qty in rows:
            if u in codes:
                out[u] = out.get(u, 0) + qty
        return out

    def transfer_parts(unit, item, got, sent):
        link = reverse("inventory_transfers") + "?" + urlencode({"unit": unit, "item": item, "as_of": as_of})
        return (("Transfer in", got.get(unit, 0), link + "&way=in"), ("Transfer out", -sent.get(unit, 0), link + "&way=out"))

    def packing(u, material, each):
        bought, (got, sent) = packaging[material], moved[material]
        used = bags.get(u, 0) if u in bought or u in got else 0
        if not any(u in d for d in (bought, got, sent)):
            return Stock()
        return Stock(("Purchased", bought.get(u, 0)), *transfer_parts(u, material, got, sent),
                     (f"{used} production bags × {each} =", -used * each))

    # one query each for the units, the purchases and the transfers: every query is a trip to the database server
    units = list(Unit.objects.filter(pk__in=unit_ids).order_by("code").values_list("code", "active"))
    codes = [code for code, _ in units]
    bought_rows = list(PurchaseOrder.objects.filter(date__lte=as_of, unit__in=codes).order_by()
                       .values_list("unit_id", "category_id", "packaging_material").annotate(Sum("quantity")))
    moved_rows = list(Transfer.objects.filter(date__lte=as_of).order_by()
                      .values_list("from_unit_id", "to_unit_id", "category_id", "packaging_material").annotate(Sum("quantity")))
    bales = purchases("Material payable")
    packaging = {m: purchases(PurchaseCategory.PACKAGING, m) for m in PER_BAG}
    moved = {m: transfers(TransferCategory.PACKAGING, m) for m in PER_BAG}
    bags = totals(ProductionEntry, "bags")
    processing, spun, coned = (totals(ProductionEntry, f"{name}_kgs") for name in ("processing", "spinning", "autoconer"))
    wastage = {"wastage_production": totals(WastageEntry, "kgs"), "wastage_doubling": totals(DoublingWastage, "received_kgs"),
               "wastage_conversion": totals(ConversionWastage, "received_kgs")}
    yarn = {SINGLE: {}, DOUBLE: {}}       # kind -> unit -> [(count, kgs, bags)]; the count is NO_COUNT when it was left empty
    for (u, kind, _), (count, kgs, n) in sorted(balances(moves(codes, as_of)).items()):
        if kind != BALE:
            yarn[kind].setdefault(u, []).append((count, kgs, n))
    issued = totals(ConversionRecord, "issued_kgs")
    single, double = yarn[SINGLE], yarn[DOUBLE]
    bale_in, bale_out = transfers(BALES)
    others = other_categories()
    bought = {c: purchases(c) for c in others}

    def wastes(u):
        parts = {key: Stock((label, wastage[key].get(u, 0))) for key, label in WASTAGE.items()}
        return {**parts, "wastage": Stock(*((WASTAGE[k], s.value) for k, s in parts.items()))}

    return [(u, {
        "bale": Stock(("Purchased", bales.get(u, 0)), *transfer_parts(u, BALES, bale_in, bale_out),
                      ("Issued to conversion", -issued.get(u, 0)),
                      ("Used in production", -(processing.get(u) or 0))),
        "process": Stock(("Processing Kgs", processing.get(u) or 0)),
        "autoconer": Stock(("Autoconer stock", max((spun.get(u) or 0) - (processing.get(u) or 0) - (coned.get(u) or 0), ZERO))),
        **{m: packing(u, m, each) for m, each in PER_BAG.items()},
        "code": u, "yarn": single.get(u, []), "yarn_bags": sum(n for *_, n in single.get(u, [])),
        "double": double.get(u, []), "double_bags": sum(n for *_, n in double.get(u, [])),
        "bought": [Stock(("Purchased", bought[c].get(u, 0))) for c in others],
        **wastes(u),
    }) for u, active in units if active]


def stock_now(unit_ids, as_of):
    """stock_by_unit for the pages that only show it: kept until an entry changes (core.cached)."""
    return cached("stock", (sorted(unit_ids), as_of), lambda: stock_by_unit(unit_ids, as_of))


def total(rows, name):
    """Of all the units, for the dashboard."""
    return sum((stock[name].value for _, stock in rows), ZERO)


def yarn_total(rows, name):
    """(kgs, bags) of single yarn ("yarn") or double yarn ("double") of all the units, for the dashboard."""
    lines = [line for _, stock in rows for line in stock[name]]
    return sum((kgs for _, kgs, _ in lines), ZERO), sum(n for *_, n in lines)


def _as_of(request):
    try:
        return parse_date(request.GET.get("as_of", "")) or timezone.localdate()
    except ValueError:
        return timezone.localdate()


def inventory_transfers(request):
    """The transfers behind a "Transfer in / out" figure, for the pop-up of the inventory page."""
    need(request, "inventory")
    g, way = request.GET, request.GET.get("way")
    item, unit = g.get("item"), Unit.objects.filter(pk__in=scope_ids(request), code=g.get("unit", "")).first()
    if not unit or way not in ("in", "out") or item not in (BALES, *PER_BAG):
        raise Http404
    match = {"category": BALES} if item == BALES else {"category": TransferCategory.PACKAGING, "packaging_material": item}
    found = list(Transfer.objects.filter(**{"to_unit" if way == "in" else "from_unit": unit}, date__lte=_as_of(request), **match))
    for t in found:
        t.from_no, t.to_no = unit_no(t.from_unit_id), unit_no(t.to_unit_id)
    word = "received by" if way == "in" else "sent from"
    return render(request, "reports/_stock_transfers.html", {
        "title": f"{item} {word} unit {unit_no(unit.code)}", "item": item, "transfers": found,
        "total": sum((t.quantity for t in found), ZERO), "can_edit": has_perm(request.user, "transfers", "edit")})


def inventory(request):
    need(request, "inventory")
    as_of = _as_of(request)
    rows = stock_now(scope_ids(request), as_of)
    if request.GET.get("export"):
        others = other_categories()
        lines = [[unit_no(u), s["bale"].value, ", ".join(f"{count}: {kgs.normalize():f} kgs" for count, kgs, _ in s["yarn"]),
                  s["yarn_bags"], *(s[m].value for m in PER_BAG),
                  ", ".join(f"{count}: {kgs.normalize():f} kgs" for count, kgs, _ in s["double"]), s["double_bags"], *(s[k].value for k in WASTAGE),
                  *(s[k].value for k in STAGES),
                  *(b.value for b in s["bought"])] for u, s in rows]
        return export(request.GET["export"], "Inventory stock", COLUMNS + others, lines, f"As on {as_of:%d-%m-%Y}")
    return render(request, "reports/inventory.html", {
        "title": "Inventory stock", "as_of": as_of, "materials": list(PER_BAG), "wastage_labels": list(WASTAGE.values()),
        "others": other_categories(), "bale_total": total(rows, "bale"), "stages": [(label, total(rows, name)) for name, label in STAGES.items()],
        "yarn_cards": [{"title": title, "color": color, "bags": yarn_total(rows, name)[1],
                        "icon": icon, "units": [(unit_no(u), s[name], s[name + "_bags"]) for u, s in rows]}
                       for title, name, color, icon in (("Single yarn stock", "yarn", "blue", "bi-archive"),
                                                        ("Double yarn stock", "double", "violet", "bi-layers"))],
        "stage_units": [(label, total(rows, name), [(unit_no(u), s[name].value) for u, s in rows]) for name, label in STAGES.items()],
        "rows": [(unit_no(u), s, [s[m] for m in PER_BAG], [s[k] for k in WASTAGE], s["bought"]) for u, s in rows]})
