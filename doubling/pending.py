"""Wastage received back from a job worker is no longer pending with them:
Pending Kgs = Issued Kgs - Received Kgs - wastage. Shared by doubling and conversion.

Matched by name: all the wastage of a name is taken off the dispatches of that name, so the total of the name is always
Issued - Received - wastage. Which of its dispatches an entry is taken from:
- the one with its DC No. (and unit, if there is one);
- else the oldest dispatch of its unit still pending, then the next one; of any unit when its unit has none.
Wastage above what is pending stays on the last of them, so its Pending Kgs goes below 0 and the mistake is seen.

Everything is worked out again whenever a dispatch or a wastage entry is saved, deleted or restored, so no edit (of the
name, DC No., unit or kgs) leaves an old deduction behind.
"""
from collections import defaultdict
from decimal import Decimal

from django.db.models.signals import post_delete, post_save

ZERO = Decimal("0")


def _key(text):
    """Same name or DC No., whatever the capitals and spacing."""
    return " ".join((text or "").split()).casefold()


def recalculate(records, wastages):
    """Sets Wastage Kgs and Pending Kgs of every dispatch of the model `records`, saving only those that changed.

    Returns ({pk: dispatch}, {wastage pk: [(dispatch, kgs taken from it)]})."""
    rows = list(records.objects.order_by("date", "pk").only(
        "pk", "name", "dc_no", "unit", "issued_kgs", "received_kgs", "wastage_kgs", "pending_kgs"))
    by_name, left, wastage = defaultdict(list), {}, defaultdict(Decimal)
    for r in rows:
        by_name[_key(r.name)].append(r)
        left[r.pk] = r.issued_kgs - r.received_kgs

    with_dc, others, taken = [], [], {}
    for w in wastages.objects.filter(received_kgs__gt=0).order_by("date", "pk"):
        same = by_name[_key(w.name)]
        unit = [r for r in same if r.unit_id == w.unit_id]
        dc = _key(w.dc_no) and ([r for r in unit if _key(r.dc_no) == _key(w.dc_no)]
                                or [r for r in same if _key(r.dc_no) == _key(w.dc_no)])
        (with_dc if dc else others).append((w, dc or unit or same))
    for w, dispatches in with_dc + others:      # those that name their dispatch come first
        rest, taken[w.pk] = w.received_kgs, []
        for r in dispatches:
            kgs = rest if r is dispatches[-1] else min(rest, max(left[r.pk], ZERO))
            if kgs > 0:
                left[r.pk] -= kgs
                wastage[r.pk] += kgs
                rest -= kgs
                taken[w.pk].append((r, kgs))

    changed = []
    for r in rows:
        if (r.wastage_kgs, r.pending_kgs) != (wastage[r.pk], left[r.pk]):
            r.wastage_kgs, r.pending_kgs = wastage[r.pk], left[r.pk]
            changed.append(r)
    if changed:
        records.objects.bulk_update(changed, ["wastage_kgs", "pending_kgs"], batch_size=200)
    return {r.pk: r for r in rows}, taken


def connect(records, wastages):
    """Keeps the pending kgs of `records` right. Runs for restored entries too (raw), they are saved as they were."""
    def changed(sender, instance, **kwargs):
        rows, taken = recalculate(records, wastages)
        if sender is wastages:
            instance.taken_from = taken.get(instance.pk, [])
        elif instance.pk in rows:
            instance.wastage_kgs, instance.pending_kgs = rows[instance.pk].wastage_kgs, rows[instance.pk].pending_kgs

    for model in (records, wastages):
        for signal in (post_save, post_delete):
            signal.connect(changed, sender=model, weak=False, dispatch_uid=f"pending {model._meta.label}")
