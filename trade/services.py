import datetime
from decimal import Decimal

from django.db.models import Sum

from .models import LedgerEntry

ZERO = Decimal("0")


def post_ledger(doc, specs, user, reversal=False):
    rows = []
    for s in specs:
        debit = Decimal(s.get("debit") or 0)
        credit = Decimal(s.get("credit") or 0)
        if not debit and not credit:
            continue
        due = None
        if s.get("due_days") is not None:
            due = doc.date + datetime.timedelta(days=int(s["due_days"]))
        rows.append(LedgerEntry.objects.create(
            date=s.get("date") or doc.date, unit=s.get("unit") or doc.unit, party=s["party"],
            entry_type=s["entry_type"], debit=debit, credit=credit, narration=(s.get("narration") or "")[:250],
            doc_key=doc.DOC_KEY, doc_id=doc.pk, doc_no=doc.doc_no, due_date=due, is_reversal=reversal,
            created_by=user,
        ))
    return rows


def reverse_ledger(doc, user, date=None):
    for e in LedgerEntry.objects.filter(doc_key=doc.DOC_KEY, doc_id=doc.pk, is_reversal=False):
        LedgerEntry.objects.create(
            date=date or e.date, unit=e.unit, party=e.party, entry_type=e.entry_type, debit=e.credit,
            credit=e.debit, narration=f"Reversal of {e.doc_no}", doc_key=e.doc_key, doc_id=e.doc_id,
            doc_no=e.doc_no, is_reversal=True, created_by=user,
        )


def party_balance(party, unit_ids=None, as_of=None):
    qs = LedgerEntry.objects.filter(party=party)
    if unit_ids is not None:
        qs = qs.filter(unit_id__in=unit_ids)
    if as_of:
        qs = qs.filter(date__lte=as_of)
    agg = qs.aggregate(d=Sum("debit"), c=Sum("credit"))
    opening = party.opening_balance if unit_ids is None else ZERO
    return opening + (agg["d"] or ZERO) - (agg["c"] or ZERO)


def ageing(party, unit_ids=None, as_of=None, buckets=(30, 60, 90)):
    """FIFO ageing of the party's outstanding balance by document date."""
    as_of = as_of or datetime.date.today()
    bal = party_balance(party, unit_ids, as_of)
    qs = LedgerEntry.objects.filter(party=party, date__lte=as_of)
    if unit_ids is not None:
        qs = qs.filter(unit_id__in=unit_ids)
    side = "debit" if bal > 0 else "credit"
    remaining = abs(bal)
    result = {f"0-{buckets[0]}": ZERO}
    labels = [f"0-{buckets[0]}"]
    for a, b in zip(buckets, buckets[1:]):
        labels.append(f"{a + 1}-{b}")
    labels.append(f">{buckets[-1]}")
    result = {l: ZERO for l in labels}
    for e in qs.filter(**{f"{side}__gt": 0}, is_reversal=False).order_by("-date", "-id"):
        if remaining <= 0:
            break
        amt = min(getattr(e, side), remaining)
        remaining -= amt
        days = (as_of - e.date).days
        idx = 0
        while idx < len(buckets) and days > buckets[idx]:
            idx += 1
        result[labels[idx]] += amt
    if remaining > 0:   # opening balance portion
        result[labels[-1]] += remaining
    sign = 1 if bal >= 0 else -1
    return bal, {k: v * sign for k, v in result.items()}
