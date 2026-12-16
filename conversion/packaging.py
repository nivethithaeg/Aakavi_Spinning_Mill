"""Packing material still lying with each conversion unit.

Pending = quantity given - bags received x contents of one bag (PackagingMaterial.PER_BAG). Bags come live from
Conversion > Dispatches/Received, matched by name, so pending follows every change there.
"""
from collections import defaultdict

from doubling.norms import name_key

from .models import ConversionRecord, PackagingMaterial


def bags_received():
    bags = defaultdict(int)
    for name, n in ConversionRecord.objects.filter(received_bags__gt=0).values_list("name", "received_bags"):
        bags[name_key(name)] += n
    return bags


def with_pending():
    """Every entry, newest first, with .used and .pending set.

    Material is used up from the oldest entry first, so bags are never deducted twice when a unit got the same
    material several times. If more was used than given, the newest entry goes negative.
    """
    rows = list(PackagingMaterial.objects.order_by("date", "id"))
    bags, groups = bags_received(), defaultdict(list)
    for r in rows:
        groups[name_key(r.conversion_name), r.packaging_material].append(r)
    for (key, material), entries in groups.items():
        left = bags[key] * PackagingMaterial.PER_BAG[material]
        for r in entries:
            r.used = left if r is entries[-1] else min(left, r.quantity)
            r.pending = r.quantity - r.used
            left -= r.used
    return rows[::-1]


def balances(exclude_pk=None):
    """{name key: {material: given - used}} without one entry; the form adds the typed quantity to it."""
    bags, given = bags_received(), defaultdict(int)
    for pk, name, material, qty in PackagingMaterial.objects.values_list("pk", "conversion_name", "packaging_material", "quantity"):
        if pk != exclude_pk:
            given[name_key(name), material] += qty
    keys = set(bags) | {k for k, _ in given}
    return {k: {m: given[k, m] - bags[k] * n for m, n in PackagingMaterial.PER_BAG.items()} for k in keys}


def known_names():
    names = {}
    for model, field in ((ConversionRecord, "name"), (PackagingMaterial, "conversion_name")):
        for n in model.objects.order_by().values_list(field, flat=True).distinct():
            names.setdefault(name_key(n), " ".join(n.split()))
    return sorted(names.values(), key=str.casefold)
