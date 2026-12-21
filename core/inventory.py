"""Inventory stock of each unit. Nothing is typed in here: every figure follows from the entries of the other pages.

Bale stock       = Purchase orders (Material payable) quantity, plus transfers in, less transfers out
Cone, Cone Cover, Sack = Purchase orders (Packaging material, that one) quantity, less what the Production entries bags
                   used: 40 cones, 40 cone covers and 1 sack a bag, plus / less transfers. The bags count only
                   for what that unit has purchased or received: without any sacks, for example, the sacks stay 0.
Single yarn      = Production entries, by count: Autoconer kgs and bags; Conversion dispatches / received: received kgs
                   and received bags, by count; and the Purchase orders of the category "Single yarn stock": quantity
                   and bags. Sales are not taken off yet.
Wastage          = Production wastage entries kgs, Doubling wastage and Conversion wastage received kgs,
                   each in its own column (wastage entries without a unit are left out)
Other purchase categories (added on the Purchase page): a column each, the quantity of its Purchase orders
Double yarn      = Doubling dispatches / received, by received count (the count when that is empty): received kgs
                   and received bags; and the Purchase orders of the category "Double yarn stock": quantity and bags. Sales are not taken off yet.
"""
from decimal import Decimal
from urllib.parse import urlencode

from django.db.models import Q, Sum
from django.http import Http404
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date

from conversion.models import ConversionRecord, ConversionWastage, PackagingMaterial
from doubling.models import DoublingRecord, DoublingWastage
from doubling.views import unit_no
from purchase.models import PurchaseCategory, PurchaseOrder
from spinning.models import ProductionEntry, WastageEntry
from stock_transfer.models import Transfer, TransferCategory

from .exports import export
from .models import Unit, has_perm
from .views import need, scope_ids

ZERO = Decimal("0")
BALES = "Bale stock"
PER_BAG = PackagingMaterial.PER_BAG
WASTAGE = {"wastage_production": "Production wastage", "wastage_doubling": "Doubling wastage",
           "wastage_conversion": "Conversion wastage"}
COLUMNS = ["Unit", BALES, "Single yarn count", "Single yarn bags", *PER_BAG, "Double yarn count", "Double yarn bags",
           *(f"{label} (kgs)" for label in WASTAGE.values())]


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

    def transfers(category, **match):
        return (totals(Transfer, "quantity", "to_unit", category=category, **match),
                totals(Transfer, "quantity", "from_unit", category=category, **match))

    def moves(unit, item, got, sent):
        link = reverse("inventory_transfers") + "?" + urlencode({"unit": unit, "item": item, "as_of": as_of})
        return (("Transfer in", got.get(unit, 0), link + "&way=in"), ("Transfer out", -sent.get(unit, 0), link + "&way=out"))

    def packing(u, material, each):
        bought, (got, sent) = packaging[material], moved[material]
        used = bags.get(u, 0) if u in bought or u in got else 0
        if not any(u in d for d in (bought, got, sent)):
            return Stock()
        return Stock(("Purchased", bought.get(u, 0)), *moves(u, material, got, sent),
                     (f"{used} bags × {each} =", -used * each))

    bales = totals(PurchaseOrder, "quantity", category="Material payable")
    packaging = {m: totals(PurchaseOrder, "quantity", category=PurchaseCategory.PACKAGING, packaging_material=m) for m in PER_BAG}
    moved = {m: transfers(TransferCategory.PACKAGING, packaging_material=m) for m in PER_BAG}
    bags = totals(ProductionEntry, "bags")
    wastage = {"wastage_production": totals(WastageEntry, "kgs"), "wastage_doubling": totals(DoublingWastage, "received_kgs"),
               "wastage_conversion": totals(ConversionWastage, "received_kgs")}
    def add(stock, u, count, kgs, n):
        got = stock.setdefault(u, {}).setdefault((count or "").strip() or "-", [ZERO, 0])
        got[0] += kgs or 0
        got[1] += n or 0

    def bought_yarn(stock, category):
        for u, count, kgs, n in (PurchaseOrder.objects.filter(category__name__iexact=category, date__lte=as_of, unit__pk__in=unit_ids)
                                 .values_list("unit_id", "count", "quantity", "bag")):
            add(stock, u, count, kgs, n)

    yarn = {}       # unit -> {count: [kgs, bags]}
    for u, count, kgs, n in (ProductionEntry.objects.filter(date__lte=as_of, unit__pk__in=unit_ids).order_by()
                             .values_list("unit_id", "count_id").annotate(Sum("autoconer_kgs"), Sum("bags"))):
        add(yarn, u, count, kgs, n)
    for u, count, kgs, n in (ConversionRecord.objects.filter(Q(received_bags__gt=0) | Q(received_kgs__gt=0),
                                                             date__lte=as_of, unit__pk__in=unit_ids)
                             .values_list("unit_id", "count", "received_kgs", "received_bags")):
        add(yarn, u, count, kgs, n)
    bought_yarn(yarn, PurchaseCategory.SINGLE_YARN)
    yarn = {u: [(c, *v) for c, v in sorted(counts.items())] for u, counts in yarn.items()}
    double = {}     # unit -> {count: [kgs, bags]}
    for u, count, received_count, kgs, n in (DoublingRecord.objects.filter(Q(received_bags__gt=0) | Q(received_kgs__gt=0),
                                                                           date__lte=as_of, unit__pk__in=unit_ids)
                                             .values_list("unit_id", "count", "received_count", "received_kgs", "received_bags")):
        add(double, u, received_count or count, kgs, n)
    bought_yarn(double, PurchaseCategory.DOUBLE_YARN)
    double = {u: [(c, *v) for c, v in sorted(counts.items())] for u, counts in double.items()}
    bale_in, bale_out = transfers(BALES)
    others = other_categories()
    bought = {c: totals(PurchaseOrder, "quantity", category=c) for c in others}

    def wastes(u):
        parts = {key: Stock((label, wastage[key].get(u, 0))) for key, label in WASTAGE.items()}
        return {**parts, "wastage": Stock(*((WASTAGE[k], s.value) for k, s in parts.items()))}

    return [(u, {
        "bale": Stock(("Purchased", bales.get(u, 0)), *moves(u, BALES, bale_in, bale_out)),
        **{m: packing(u, m, each) for m, each in PER_BAG.items()},
        "yarn": yarn.get(u, []), "yarn_bags": sum(n for *_, n in yarn.get(u, [])),
        "double": double.get(u, []), "double_bags": sum(n for *_, n in double.get(u, [])),
        "bought": [Stock(("Purchased", bought[c].get(u, 0))) for c in others],
        **wastes(u),
    }) for u in Unit.objects.filter(pk__in=unit_ids, active=True).order_by("code").values_list("code", flat=True)]


def total(rows, name):
    """Of all the units, for the dashboard."""
    return sum((stock[name].value for _, stock in rows), ZERO)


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
    rows = stock_by_unit(scope_ids(request), as_of)
    if request.GET.get("export"):
        others = other_categories()
        lines = [[unit_no(u), s["bale"].value, ", ".join(f"{count}: {kgs.normalize():f} kgs" for count, kgs, _ in s["yarn"]),
                  s["yarn_bags"], *(s[m].value for m in PER_BAG),
                  ", ".join(f"{count}: {kgs.normalize():f} kgs" for count, kgs, _ in s["double"]), s["double_bags"], *(s[k].value for k in WASTAGE),
                  *(b.value for b in s["bought"])] for u, s in rows]
        return export(request.GET["export"], "Inventory stock", COLUMNS + others, lines, f"As on {as_of:%d-%m-%Y}")
    return render(request, "reports/inventory.html", {
        "title": "Inventory stock", "as_of": as_of, "materials": list(PER_BAG), "wastage_labels": list(WASTAGE.values()),
        "others": other_categories(),
        "rows": [(unit_no(u), s, [s[m] for m in PER_BAG], [s[k] for k in WASTAGE], s["bought"]) for u, s in rows]})
