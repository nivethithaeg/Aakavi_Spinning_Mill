"""Inventory stock of each unit. Nothing is typed in here: every figure follows from the entries of the other pages.

Bale stock       = Purchase orders (Material payable) quantity, plus transfers in, less transfers out
Cone, Cone Cover, Sack = Purchase orders (Packaging material, that one) quantity, less what the Production entries bags
                   used: 40 cones, 40 cone covers and 1 sack a bag, plus / less transfers. The bags count only
                   for what that unit has purchased or received: without any sacks, for example, the sacks stay 0.
Wastage          = Production wastage entries kgs
Single / double yarn: where they come from is not decided yet, so they stay empty.
"""
from decimal import Decimal
from urllib.parse import urlencode

from django.db.models import Sum
from django.http import Http404
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date

from conversion.models import PackagingMaterial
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
COLUMNS = ["Unit", BALES, "Single yarn stock", *PER_BAG, "Double yarn stock", "Wastage (kgs)"]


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
    bags, wastage = totals(ProductionEntry, "bags"), totals(WastageEntry, "kgs")
    bale_in, bale_out = transfers(BALES)
    return [(u, {
        "bale": Stock(("Purchased", bales.get(u, 0)), *moves(u, BALES, bale_in, bale_out)),
        **{m: packing(u, m, each) for m, each in PER_BAG.items()},
        "wastage": Stock(("Production wastage", wastage.get(u, 0))),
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
        lines = [[unit_no(u), s["bale"].value, "", *(s[m].value for m in PER_BAG), "", s["wastage"].value] for u, s in rows]
        return export(request.GET["export"], "Inventory stock", COLUMNS, lines, f"As on {as_of:%d-%m-%Y}")
    return render(request, "reports/inventory.html", {
        "title": "Inventory stock", "as_of": as_of, "materials": list(PER_BAG),
        "rows": [(unit_no(u), s, [s[m] for m in PER_BAG]) for u, s in rows]})
