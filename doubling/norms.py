"""Job-work wastage must not be more than a fixed % of the Received Kgs in Dispatches/Received.

Checked by name: all the wastage entries of a name together, against all the Received Kgs of that name.
"""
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
    def __init__(self, norm, name, received, wastage):
        self.norm, self.name, self.received, self.wastage = norm, name, received, wastage
        self.allowed = received * norm.percent / 100

    @property
    def message(self):
        who = self.name
        if not self.received:
            return f"{who}: wastage {kgs(self.wastage)} kgs, but no Received Kgs found in Dispatches/Received."
        return (f"{who}: wastage {kgs(self.wastage)} kgs is above the {self.norm.percent}% norm. Allowed {kgs(self.allowed)} kgs "
                f"({kgs(self.received)} kgs received), excess {kgs(self.wastage - self.allowed)} kgs.")

    @property
    def url(self):
        return f"{reverse(self.norm.list_url)}?{urlencode({'q': self.name})}"


def entry_key(wastage):
    """The total an entry is checked in: all the entries of its name."""
    return name_key(wastage.name)


class Norm:
    def __init__(self, percent, records, wastages, list_url):
        self.percent, self.records, self.wastages, self.list_url = Decimal(percent), records, wastages, list_url

    def excesses(self):
        """{entry_key: Excess} for every name whose total wastage is above the norm. Equal to the norm is fine."""
        received, wastage, shown = defaultdict(Decimal), defaultdict(Decimal), {}
        for name, qty in self.records.objects.values_list("name", "received_kgs"):
            received[name_key(name)] += qty
        for w in self.wastages.objects.all():
            key = entry_key(w)
            shown.setdefault(key, w.name.strip())
            wastage[key] += w.received_kgs
        found = {key: Excess(self, shown[key], received[key], wastage[key]) for key in shown}
        return {key: e for key, e in found.items() if e.wastage > e.allowed}


DOUBLING_NORM = Norm("0.7", DoublingRecord, DoublingWastage, "wastage_list")
