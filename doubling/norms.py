"""Job-work wastage must not be more than a fixed % of the Received Kgs in Dispatches/Received."""
from collections import defaultdict
from decimal import Decimal
from urllib.parse import urlencode

from django.urls import reverse

from .models import DoublingRecord, DoublingWastage

def name_key(name):
    """Same name, whatever the capitals and spacing."""
    return " ".join(name.split()).casefold()


def kgs(value):
    return f"{value.quantize(Decimal('0.001')).normalize():f}"


class Excess:
    def __init__(self, norm, name, dc_no, received, wastage):
        self.norm, self.name, self.dc_no, self.received, self.wastage = norm, name, dc_no, received, wastage
        self.allowed = received * norm.percent / 100

    @property
    def message(self):
        who = f"{self.name}, DC {self.dc_no}" if self.dc_no else f"{self.name} (all DCs)"
        if not self.received:
            return f"{who}: wastage {kgs(self.wastage)} kgs, but no Received Kgs found in Dispatches/Received."
        return (f"{who}: wastage {kgs(self.wastage)} kgs is above the {self.norm.percent}% norm. Allowed {kgs(self.allowed)} kgs "
                f"({kgs(self.received)} kgs received), excess {kgs(self.wastage - self.allowed)} kgs.")

    @property
    def url(self):
        return f"{reverse(self.norm.list_url)}?{urlencode({'q': self.dc_no or self.name})}"


def entry_key(wastage):
    """The total an entry is checked in: its DC, or the whole party when no DC No. was given."""
    return name_key(wastage.name), name_key(wastage.dc_no)


class Norm:
    def __init__(self, percent, records, wastages, list_url):
        self.percent, self.records, self.wastages, self.list_url = Decimal(percent), records, wastages, list_url

    def excesses(self):
        """{entry_key: Excess} for every DC or party whose wastage is above the norm. Equal to the norm is fine."""
        received, wastage, shown = defaultdict(Decimal), defaultdict(Decimal), {}
        for name, dc_no, qty in self.records.objects.values_list("name", "dc_no", "received_kgs"):
            received[name_key(name), name_key(dc_no)] += qty
            received[name_key(name), ""] += qty
        for w in self.wastages.objects.all():
            party, dc = key = entry_key(w)
            shown.setdefault(key, (w.name, w.dc_no.strip()))
            wastage[key] += w.received_kgs
            if dc:
                wastage[party, ""] += w.received_kgs
        # the party total is checked only when some entry has no DC No.; otherwise each DC is checked on its own
        found = {key: Excess(self, *shown[key], received[key], wastage[key]) for key in shown}
        return {key: e for key, e in found.items() if e.wastage > e.allowed}


DOUBLING_NORM = Norm("0.7", DoublingRecord, DoublingWastage, "wastage_list")
