"""Stock ledger posting and balance queries.

Every stock change goes through post_moves(); balances are computed from the
ledger and never stored as editable numbers.
"""
from collections import defaultdict
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db.models import Q, Sum

from core.models import audit, get_profile
from masters.models import Item

from .models import Location, StockMove

ZERO = Decimal("0")


def _key(s):
    return (s["unit"].pk, s["item"].pk, s["count"].pk if s.get("count") else None, s.get("lot") or "",
            s.get("location") or Location.STORE, s["party"].pk if s.get("party") else None)


def moves_qs(unit=None, item=None, count=None, lot=None, location=None, party=None, as_of=None, exact_lot=False):
    qs = StockMove.objects.all()
    if unit is not None:
        qs = qs.filter(unit=unit)
    if item is not None:
        qs = qs.filter(item=item)
    if count is not None:
        qs = qs.filter(count=count)
    if location is not None:
        qs = qs.filter(location=location)
    if party is not None:
        qs = qs.filter(party=party)
    if lot or exact_lot:
        qs = qs.filter(lot=lot or "")
    if as_of is not None:
        qs = qs.filter(date__lte=as_of)
    return qs


def balance(**kwargs):
    return moves_qs(**kwargs).aggregate(s=Sum("qty"))["s"] or ZERO


def post_moves(doc, specs, user, reversal=False):
    """Validate and write ledger rows for a document.

    specs: list of dicts with item, qty (signed) and optional unit, store, count,
    lot, location, party, packages, txn_type, date, remarks.
    Negative stock is refused unless the user holds explicit authority, in which
    case the override is written to the audit log.
    """
    rows = []
    net = defaultdict(lambda: ZERO)
    for s in specs:
        s = dict(s)
        s.setdefault("unit", doc.unit)
        s.setdefault("location", Location.STORE)
        s["qty"] = Decimal(s["qty"])
        if s["qty"] == 0:
            continue
        if s.get("location") == Location.PARTY and not s.get("party"):
            raise ValidationError("Stock with a party must name the party.")
        rows.append(s)
        net[_key(s)] += s["qty"]

    # Lock items while checking (row lock on PostgreSQL; serialised on SQLite).
    item_ids = {s["item"].pk for s in rows}
    list(Item.objects.select_for_update().filter(pk__in=item_ids))

    negatives = []
    for key, delta in net.items():
        if delta >= 0:
            continue
        unit_id, item_id, count_id, lot, location, party_id = key
        qs = StockMove.objects.filter(unit_id=unit_id, item_id=item_id, count_id=count_id,
                                      location=location, party_id=party_id)
        if lot:
            qs = qs.filter(lot=lot)
        current = qs.aggregate(s=Sum("qty"))["s"] or ZERO
        if current + delta < 0:
            item = Item.objects.get(pk=item_id)
            negatives.append(f"{item} {('lot ' + lot) if lot else ''} [{location}]: available {current}, "
                             f"required {-delta}")
    if negatives:
        profile = get_profile(user)
        if not (user.is_superuser or (profile and profile.allow_negative_stock)):
            raise ValidationError(["Insufficient stock - posting would make stock negative:"] + negatives)
        audit(user, "NEGATIVE_STOCK_OVERRIDE", doc, note="; ".join(negatives))

    created = []
    for s in rows:
        created.append(StockMove.objects.create(
            date=s.get("date") or doc.date,
            unit=s["unit"], store=s.get("store"), item=s["item"], count=s.get("count"),
            lot=s.get("lot") or "", location=s["location"], party=s.get("party"),
            qty=s["qty"], packages=int(s.get("packages") or 0), txn_type=s["txn_type"],
            doc_key=doc.DOC_KEY, doc_id=doc.pk, doc_no=doc.doc_no, is_reversal=reversal,
            remarks=(s.get("remarks") or "")[:200], created_by=user,
        ))
    return created


def reverse_moves(doc, user, date=None):
    """Write opposite rows for all ledger rows of a document."""
    originals = list(StockMove.objects.filter(doc_key=doc.DOC_KEY, doc_id=doc.pk, is_reversal=False))
    specs = [dict(unit=m.unit, store=m.store, item=m.item, count=m.count, lot=m.lot, location=m.location,
                  party=m.party, qty=-m.qty, packages=-m.packages, txn_type=m.txn_type, date=date,
                  remarks=f"Reversal of {m.doc_no}") for m in originals]
    return post_moves(doc, specs, user, reversal=True)


def stock_summary(unit_ids=None, as_of=None, item_type=None, location=None, group_lot=False, party=None, extra_filter=None):
    """Grouped closing balances."""
    qs = StockMove.objects.all()
    if unit_ids is not None:
        qs = qs.filter(unit_id__in=unit_ids)
    if as_of:
        qs = qs.filter(date__lte=as_of)
    if item_type:
        if isinstance(item_type, (list, tuple)):
            qs = qs.filter(item__item_type__in=item_type)
        else:
            qs = qs.filter(item__item_type=item_type)
    if location:
        qs = qs.filter(location=location)
    if party:
        qs = qs.filter(party=party)
    if extra_filter is not None:
        qs = qs.filter(extra_filter)
    fields = ["unit__code", "unit_id", "item_id", "item__name", "item__item_type", "item__uom__code", "count__code",
              "count_id", "location", "party__name", "party_id"]
    if group_lot:
        fields.append("lot")
    return (qs.values(*fields).annotate(qty=Sum("qty"), packages=Sum("packages"))
            .exclude(qty=0).order_by("item__item_type", "item__name", "count__code", "unit__code"))


def total_qty(unit_ids, item_types, location=Location.STORE, as_of=None):
    qs = StockMove.objects.filter(unit_id__in=unit_ids, item__item_type__in=item_types)
    if location:
        qs = qs.filter(location=location)
    if as_of:
        qs = qs.filter(date__lte=as_of)
    return qs.aggregate(s=Sum("qty"))["s"] or ZERO


def movement_sum(unit_ids, date_from, date_to, txn_types, item_types=None, sign=None, location=None):
    qs = StockMove.objects.filter(unit_id__in=unit_ids, date__gte=date_from, date__lte=date_to,
                                  txn_type__in=txn_types)
    if item_types:
        qs = qs.filter(item__item_type__in=item_types)
    if location:
        qs = qs.filter(location=location)
    if sign == "+":
        qs = qs.filter(Q(qty__gt=0, is_reversal=False) | Q(qty__lt=0, is_reversal=True))
    elif sign == "-":
        qs = qs.filter(Q(qty__lt=0, is_reversal=False) | Q(qty__gt=0, is_reversal=True))
    return qs.aggregate(s=Sum("qty"))["s"] or ZERO
