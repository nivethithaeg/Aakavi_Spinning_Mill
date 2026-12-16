"""A unit's wastage of a day must not be more than 3% of its Autoconer Kgs of that day (Production entries)."""
from decimal import Decimal
from urllib.parse import urlencode

from django.db.models import Sum
from django.urls import reverse

from doubling.norms import kgs

from .models import ProductionEntry, WastageEntry

NORM_PERCENT = Decimal("3")


class Excess:
    def __init__(self, date, unit, produced, wastage):
        self.date, self.unit, self.produced, self.wastage = date, unit, produced, wastage
        self.allowed = produced * NORM_PERCENT / 100

    @property
    def message(self):
        who = f"{self.date:%d-%m-%Y}, unit {self.unit[1:] if self.unit[:1] == 'U' else self.unit}"
        if not self.produced:
            return f"{who}: wastage {kgs(self.wastage)} kgs, but no Autoconer Kgs found in Production entries."
        return (f"{who}: wastage {kgs(self.wastage)} kgs is above the {NORM_PERCENT}% norm. Allowed {kgs(self.allowed)} kgs "
                f"({kgs(self.produced)} Autoconer kgs), excess {kgs(self.wastage - self.allowed)} kgs.")

    @property
    def url(self):
        return f"{reverse('wastage_entry_list')}?{urlencode({'date_from': self.date, 'date_to': self.date, 'unit': self.unit})}"


def excesses(unit_ids):
    """{(date, unit code): Excess}, newest first. Equal to the norm is fine."""
    def totals(model, field):
        rows = model.objects.filter(unit__pk__in=unit_ids).order_by("-date", "unit_id").values_list("date", "unit_id")
        return {(date, unit): total for date, unit, total in rows.annotate(Sum(field))}
    produced = totals(ProductionEntry, "autoconer_kgs")
    found = {key: Excess(*key, produced.get(key, Decimal("0")), total) for key, total in totals(WastageEntry, "kgs").items()}
    return {key: e for key, e in found.items() if e.wastage > e.allowed}
