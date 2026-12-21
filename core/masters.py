"""Masters: the history of each customer, supplier, count, ... Nothing is typed in here: the rows come live from the
entries of the other pages, so correcting or deleting an entry there corrects the history too.
"""
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404
from django.shortcuts import render
from django.urls import reverse

from conversion.models import ConversionRecord, ConversionWastage, PackagingMaterial
from doubling.models import DoublingRecord, DoublingWastage
from doubling.norms import name_key
from .grouping import matcher
from doubling.views import between_dates, my_units, unit_no
from purchase.models import PurchaseCategory, PurchaseOrder
from sales.models import SalesRecord
from spinning.models import ProductionEntry
from stock_transfer.models import Transfer, TransferCategory

from .exports import export
from .models import has_perm, user_unit_ids
from .views import need


class Source:
    """One kind of entry shown in a history. `fields`: {column label: field of the entry}."""

    def __init__(self, label, model, module, edit_url, name, fields, units=("unit",), scoped=True, **match):
        self.label, self.model, self.module, self.edit_url = label, model, module, edit_url
        self.name, self.fields, self.units, self.match = name, fields, units, match
        self.scoped = scoped    # only the units of the user; sales are open to everyone with access to Sales

    def entries(self, request):
        """Entries the user may see, with the date and unit filters of the page."""
        qs = between_dates(self.model.objects.filter(**self.match).exclude(**{self.name: ""}), request.GET)
        if self.units and self.scoped:
            qs = qs.filter(self._in_units(pk__in=user_unit_ids(request.user)))
        if request.GET.get("unit"):
            qs = qs.filter(self._in_units(code=request.GET["unit"])) if self.units else qs.none()
        return qs

    def _in_units(self, **lookup):
        q = Q()
        for unit in self.units:
            q |= Q(**{f"{unit}__{k}": v for k, v in lookup.items()})
        return q

    def unit_text(self, obj):
        return " → ".join(unit_no(getattr(obj, f"{u}_id") or "") for u in self.units)


class Master:
    """`columns` follow Date and the name. Those in `totals` are added up, those in `money` show paise."""

    def __init__(self, title, module, columns, totals, sources, money=()):
        self.title, self.module, self.columns, self.totals = title, module, columns, totals
        self.sources, self.money = sources, money
        self.has_unit = "Unit" in columns


JOB = {"DC No.": "dc_no", "Count": "count", "Issued Kgs": "issued_kgs", "Received Kgs": "received_kgs",
       "Pending Kgs": "pending_kgs", "Payment": "payment"}
WASTE = {"DC No.": "dc_no", "Wastage Kgs": "received_kgs"}

MASTERS = {
    "customer": Master(
        "Customer", "sales",
        ["Unit", "Invoice Number", "Phone Number", "Category", "Count", "Kgs", "Bags", "Rate", "Total Amount", "Payment Status"],
        ["Kgs", "Bags", "Total Amount"],
        [Source("Sales", SalesRecord, "sales", "sales_edit", "name",
                {"Invoice Number": "invoice", "Phone Number": "phone_number", "Category": "category_id", "Count": "count",
                 "Kgs": "kgs", "Bags": "bags", "Rate": "rate", "Total Amount": "total_amount", "Payment Status": "payment_terms_status"},
                scoped=False)],
        money=["Rate", "Total Amount"]),
    "supplier": Master(
        "Supplier", "purchase",
        ["Unit", "Invoice Number", "Category", "Item Name", "Quantity", "Rate", "Total Payment"],
        ["Total Payment"],      # quantities of different items are not added up
        [Source("Purchase", PurchaseOrder, "purchase", "purchase_edit", "supplier_id",
                {"Invoice Number": "invoice_number", "Category": "category_id", "Item Name": "item_id",
                 "Quantity": "quantity", "Rate": "rate", "Total Payment": "total_payment"})],
        money=["Rate", "Total Payment"]),
    "count": Master(
        "Count", "production",
        ["Entry", "Name", "Unit", "Spinning Kgs", "Autoconer Kgs", "Issued Kgs", "Received Kgs", "Sold Kgs"],
        ["Spinning Kgs", "Autoconer Kgs", "Issued Kgs", "Received Kgs", "Sold Kgs"],
        [Source("Production", ProductionEntry, "production", "production_edit", "count_id",
                {"Spinning Kgs": "spinning_kgs", "Autoconer Kgs": "autoconer_kgs"}),
         Source("Doubling", DoublingRecord, "doubling", "doubling_edit", "count",
                {"Name": "name", "Issued Kgs": "issued_kgs", "Received Kgs": "received_kgs"}),
         Source("Conversion", ConversionRecord, "conversion", "conversion_edit", "count",
                {"Name": "name", "Issued Kgs": "issued_kgs", "Received Kgs": "received_kgs"}),
         Source("Sales", SalesRecord, "sales", "sales_edit", "count", {"Name": "name", "Sold Kgs": "kgs"}, scoped=False)]),
    "packaging-material": Master(
        "Packaging material", "conversion",
        ["Entry", "Name", "Unit", "Purchased", "Given", "Transferred"], ["Purchased", "Given", "Transferred"],
        [Source("Purchase", PurchaseOrder, "purchase", "purchase_edit", "packaging_material",
                {"Name": "supplier_id", "Purchased": "quantity"}, category=PurchaseCategory.PACKAGING),
         Source("Given to conversion", PackagingMaterial, "conversion", "packaging_edit", "packaging_material",
                {"Name": "conversion_name", "Given": "quantity"}, units=()),
         Source("Transfer", Transfer, "transfers", "transfer_edit", "packaging_material", {"Transferred": "quantity"},
                units=("from_unit", "to_unit"), category=TransferCategory.PACKAGING)]),
    "fibre": Master(
        "Fibre", "purchase",
        ["Unit", "Supplier Name", "Invoice Number", "Description", "Quantity", "Rate", "Total Payment"],
        ["Quantity", "Total Payment"],
        [Source("Purchase", PurchaseOrder, "purchase", "purchase_edit", "item_id",
                {"Supplier Name": "supplier_id", "Invoice Number": "invoice_number", "Description": "description",
                 "Quantity": "quantity", "Rate": "rate", "Total Payment": "total_payment"}, category="Material payable")],
        money=["Rate", "Total Payment"]),
    "doubling": Master(
        "Doubling", "doubling",
        ["Entry", "DC No.", "Unit", "Count", "Issued Kgs", "Received Kgs", "Pending Kgs", "Wastage Kgs", "Payment"],
        ["Issued Kgs", "Received Kgs", "Pending Kgs", "Wastage Kgs", "Payment"],
        [Source("Dispatch/Received", DoublingRecord, "doubling", "doubling_edit", "name", JOB),
         Source("Wastage", DoublingWastage, "doubling", "wastage_edit", "name", WASTE, units=())],
        money=["Payment"]),
    "conversion-unit": Master(
        "Conversion unit", "conversion",
        ["Entry", "DC No.", "Unit", "Count", "Bales", "Issued Kgs", "Received Kgs", "Received Bags", "Pending Kgs",
         "Wastage Kgs", "Payment"],
        ["Bales", "Issued Kgs", "Received Kgs", "Received Bags", "Pending Kgs", "Wastage Kgs", "Payment"],
        [Source("Dispatch/Received", ConversionRecord, "conversion", "conversion_edit", "name",
                {**JOB, "Bales": "bales", "Received Bags": "received_bags"}),
         Source("Wastage", ConversionWastage, "conversion", "conversion_wastage_edit", "name", WASTE, units=())],
        money=["Payment"]),
}


def _rows(request, master):
    """Every entry the user may see, newest first."""
    rows = []
    for s in master.sources:
        if not has_perm(request.user, s.module):
            continue
        can_edit = has_perm(request.user, s.module, "edit")
        for o in s.entries(request):
            values = {label: getattr(o, field) for label, field in s.fields.items()}
            values.update({"Entry": s.label, "Unit": s.unit_text(o)})
            rows.append({"date": o.date, "pk": o.pk, "name": " ".join(getattr(o, s.name).split()),
                         "values": [values.get(c, "") for c in master.columns],
                         "edit": reverse(s.edit_url, args=[o.pk]) if can_edit else ""})
    return sorted(rows, key=lambda r: (r["date"], r["pk"]), reverse=True)


def master_history(request, key):
    if key not in MASTERS:
        raise Http404
    master, g = MASTERS[key], request.GET
    need(request, master.module)
    rows = _rows(request, master)
    names = {}
    for r in rows:
        names.setdefault(name_key(r["name"]), r["name"])
    chosen = name_key(g.get("name", ""))
    if chosen:      # a name typed in the filter: that name, or every name containing it
        match = matcher(chosen, names.values())
        rows = [r for r in rows if match(r["name"])]
    if g.get("export"):
        return export(g["export"], f"{master.title} history", ["Date", master.title, *master.columns],
                      [[r["date"], r["name"], *r["values"]] for r in rows], " ".join(g.get("name", "").split()))
    totals = [sum(r["values"][i] or 0 for r in rows) if c in master.totals else "" for i, c in enumerate(master.columns)]
    money = [c in master.money for c in master.columns]
    page = Paginator(rows, 50).get_page(g.get("page"))
    for r in page:
        r["cells"] = list(zip(r["values"], money))
    params = g.copy()
    params.pop("page", None)
    number = {f for f in master.totals} | set(master.money) | {"Quantity"}
    return render(request, "core/master_history.html", {
        "title": master.title, "page": page, "query": params.urlencode(), "chosen": chosen,
        "names": sorted(names.values(), key=str.casefold),
        "columns": [(c, c in number) for c in master.columns], "totals": list(zip(totals, money)),
        "units": [(u.code, unit_no(u.code)) for u in my_units(request)] if master.has_unit else [],
        "colspan": len(master.columns) + 3})
