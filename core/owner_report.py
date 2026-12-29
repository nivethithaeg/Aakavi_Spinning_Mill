"""Reports (the list of every report) and the Daily owner report (one day of the mill, unit by unit).

Nothing is typed in here: the figures come live from the entries of the other pages, worked out as on the dashboard.
"""
import datetime
from decimal import Decimal

from django.db.models import Count, Sum
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date

from daily_attendance.models import LabourSalary
from doubling.views import unit_no
from electricity.models import ElectricityEntry
from expenses.models import Expense, PaymentReceipt
from expenses.settlement import PAYMENT, RECEIPT, balances
from purchase.models import PurchaseOrder
from sales.models import SalesRecord
from spinning.models import ProductionEntry, WastageEntry
from spinning.norms import NORM_PERCENT

from .alerts import alerts_for
from .cached import cached
from .dashboard import change
from .exports import export
from .inventory import PER_BAG, stock_now
from .models import DocStatus, Unit, has_perm
from .views import need, scope_ids

ZERO = Decimal("0")
METERS = {"U1": "unit_1", "U2": "unit_2", "U3": "unit_3"}       # unit code -> its column of Electricity and Labour salary

# group, icon, colour, [(report, module, url name, what it shows)]
REPORTS = [
    ("Daily summary", "bi-calendar-check", "indigo", [
        ("Daily owner report", "reports", "owner_report", "One day of the mill, unit by unit"),
        ("Dashboard", "dashboard", "home", "Production, sales, stock and money at a glance"),
        ("Alerts", "dashboard", "alerts", "Wastage above the norm, stock below zero")]),
    ("Production", "bi-gear-wide-connected", "blue", [
        ("Production entries", "production", "production_list", "Processing, spinning and autoconer kgs by count"),
        ("Wastage entries", "production", "wastage_entry_list", "Wastage by department and category"),
        ("Count history", "production", "master_count", "Made, doubled and sold kgs of each count"),
        ("Quality", "quality", "quality_list", "Average hank and CV% by department"),
        ("Maintenance", "maintenance", "maintenance_list", "Machine problems and work done"),
        ("Electricity", "electricity", "electricity", "EB units of each unit by date")]),
    ("Sales", "bi-receipt", "violet", [
        ("Sales Record", "sales", "sales_list", "Invoices, kgs, GST and payment status"),
        ("Pending orders", "sales", "pending_order_list", "Yarn asked for and not yet sent"),
        ("Customer history", "sales", "master_customer", "Every sale of a customer")]),
    ("Purchase", "bi-cart3", "amber", [
        ("Purchase orders", "purchase", "purchase_list", "Bales, yarn and packing material bought"),
        ("Supplier history", "purchase", "master_supplier", "Every purchase from a supplier"),
        ("Fibre history", "purchase", "master_fibre", "Bales bought, with rate and quantity")]),
    ("Stock", "bi-box-seam", "teal", [
        ("Inventory stock", "inventory", "inventory", "Bales, yarn, packing material and wastage"),
        ("Transfers", "transfers", "transfer_list", "Stock moved between the units"),
        ("Packaging material history", "conversion", "master_packaging-material", "Cones, cone covers and sacks")]),
    ("Accounts", "bi-cash-stack", "red", [
        ("Daily expenses", "expenses", "expense_list", "Vouchers by party, with payment status"),
        ("Receivable", "accounts", "receivable", "To be received, with due days"),
        ("Payable", "accounts", "payable", "To be paid, with due days"),
        ("Payment / Receipt", "accounts", "payment_list", "Money received and paid"),
        ("Current balance", "accounts", "current_balance", "Bank and cash balance now")]),
    ("Doubling and conversion", "bi-arrow-left-right", "violet", [
        ("Doubling dispatches/received", "doubling", "doubling_list", "Issued, received and pending kgs"),
        ("Doubling wastage", "doubling", "wastage_list", "Wastage received back"),
        ("Conversion dispatches/received", "conversion", "conversion_list", "Bales issued, yarn received"),
        ("Conversion wastage", "conversion", "conversion_wastage_list", "Wastage received back"),
        ("Packaging materials given", "conversion", "packaging_list", "Given to conversion units, and pending")]),
    ("Costing and staff", "bi-calculator", "blue", [
        ("Conversion cost", "costing", "conversion_cost", "Cost of a kg by unit and cost head"),
        ("Cost & Power per kg", "costing", "cost_per_kg", "Full cost, price and margin of each count"),
        ("Daily attendance", "attendance", "daily_attendance", "Staff and labour salary")]),
]


def report_index(request):
    need(request, "reports")
    groups = [(group, icon, tone, [(label, reverse(name), text) for label, module, name, text in rows if has_perm(request.user, module)])
              for group, icon, tone, rows in REPORTS]
    groups = [g for g in groups if g[3]]
    if request.GET.get("export"):
        return export(request.GET["export"], "Reports", ["Group", "Report", "What it shows"], [[g[0], label, text] for g in groups for label, _, text in g[3]])
    return render(request, "reports/reports.html", {"groups": groups, "count": sum(len(g[3]) for g in groups)})


class Row:
    """A line of the report: a value for each unit column (None: not entered) and the total."""

    def __init__(self, label, values, total, url="", places=0, strong=False):
        self.label, self.values, self.total, self.url, self.places, self.strong = label, values, total, url, places, strong


def _day(request):
    """The day of the report: yesterday unless one is picked, because a day's production is entered the next morning."""
    today = timezone.localdate()
    try:
        picked = parse_date(request.GET.get("date", ""))
    except ValueError:
        picked = None
    return min(picked, today) if picked else today - datetime.timedelta(days=1)


def worked_out(user, ids, day):
    units = list(Unit.objects.filter(pk__in=ids, active=True).order_by("code").values_list("code", flat=True))
    before, month, dates = day - datetime.timedelta(days=1), day.replace(day=1), f"?date_from={day:%Y-%m-%d}&date_to={day:%Y-%m-%d}"
    columns, sections, cards = list(units), [], []

    def sums(model, field, first=day, last=day, unit="unit__code", how=Sum, **match):
        return dict(model.objects.filter(date__gte=first, date__lte=last, **match).order_by().values_list(unit).annotate(how(field)))

    def row(label, found, url="", places=0, strong=False, blank=ZERO, no_unit=""):
        """`blank`: what a unit without an entry shows; None is shown as a dash. `no_unit`: the same for the column of
        entries without a unit, which only the sales have."""
        values = [found.get(c, blank if c else no_unit) for c in columns]
        known = [v for v in values if v is not None and v != ""]
        return Row(label, values, sum(known, ZERO) if known else None, url, places, strong)

    def share(label, part, whole, places, times=1):
        def one(a, b):
            return a * times / b if a is not None and b else None
        pairs = list(zip(part.values, whole.values))
        both = [(a, b) for a, b in pairs if a is not None and b]
        return Row(label, ["" if a == "" else one(a, b) for a, b in pairs],
                   one(sum((a for a, _ in both), ZERO), sum((b for _, b in both), ZERO)), "", places)

    def by_unit(r, unit=""):
        return " · ".join(f"U{unit_no(c)} {v:,.0f}{unit}" for c, v in zip(columns, r.values) if c and v)

    # sales entered before they had a unit get a column of their own, only when this month has some
    sold = has_perm(user, "sales")
    if sold and SalesRecord.objects.filter(unit=None, date__gte=month, date__lte=day).exists():
        columns.append(None)

    if has_perm(user, "production"):
        url = reverse("production_list") + dates
        made = row("Yarn production (Autoconer kg)", sums(ProductionEntry, "autoconer_kgs"), url, strong=True, blank=None)
        waste = row("Wastage (kg)", sums(WastageEntry, "kgs"), reverse("wastage_entry_list") + dates)
        rate = share("Wastage % of yarn", waste, made, 2, 100)
        rows = [made, row("Spinning (kg)", sums(ProductionEntry, "spinning_kgs"), url, blank=None), row("Bags", sums(ProductionEntry, "bags"), url, blank=None),
                row("Yarn production, month to date (kg)", sums(ProductionEntry, "autoconer_kgs", month)), waste, rate]
        if has_perm(user, "electricity"):
            entry = ElectricityEntry.objects.filter(date=day).first()
            power = row("EB units", {c: getattr(entry, f) for c, f in METERS.items()} if entry else {}, reverse("electricity"), blank=None)
            rows += [power, share("EB units a kg of yarn", power, made, 2)]
        sections.append(("Production", rows))
        old = sum((v for c, v in sums(ProductionEntry, "autoconer_kgs", before, before).items() if c in units), ZERO)
        cards.append({"label": "Yarn production", "icon": "bi-gear-wide-connected", "tone": "blue", "value": None if made.total is None else f"{made.total:,.0f} kg",
                      "change": change(made.total, old) if made.total is not None else None, "sub": by_unit(made) or "Not entered for this day", "url": url})
        cards.append({"label": "Wastage", "icon": "bi-recycle", "tone": "red" if rate.total is not None and rate.total > NORM_PERCENT else "teal",
                      "value": None if rate.total is None else f"{rate.total:.2f}%", "sub": f"{waste.total:,.0f} kg · norm {NORM_PERCENT}%", "url": waste.url})
    trade = []
    if sold:
        url = reverse("sales_list") + dates
        value = row("Sales (Rs)", sums(SalesRecord, "total_amount"), url, strong=True, no_unit=ZERO)
        invoices = row("Invoices", sums(SalesRecord, "id", how=Count), url, no_unit=ZERO)
        trade += [value, row("Sales (kg)", sums(SalesRecord, "kgs"), url, no_unit=ZERO), invoices, row("Sales, month to date (Rs)", sums(SalesRecord, "total_amount", month), no_unit=ZERO)]
        old = sum((v for c, v in sums(SalesRecord, "total_amount", before, before).items() if c in columns), ZERO)
        cards.append({"label": "Sales", "icon": "bi-receipt", "tone": "violet", "value": f"Rs {value.total:,.0f}", "change": change(value.total, old),
                      "sub": f"{invoices.total} invoice{'' if invoices.total == 1 else 's'}", "url": url})
    if has_perm(user, "purchase"):
        trade += [row("Purchase (Rs)", sums(PurchaseOrder, "total_payment"), reverse("purchase_list") + dates),
                  row("Purchase, month to date (Rs)", sums(PurchaseOrder, "total_payment", month))]
    if trade:
        sections.append(("Sales and purchase", trade))
    money = []
    if has_perm(user, "expenses"):
        spent = row("Expenses (Rs)", sums(Expense, "amount", status=DocStatus.POSTED), reverse("expense_list") + dates + "&status=POSTED", strong=True)
        money += [spent, row("Expenses, month to date (Rs)", sums(Expense, "amount", month, status=DocStatus.POSTED))]
        cards.append({"label": "Expenses", "icon": "bi-wallet2", "tone": "amber", "value": f"Rs {spent.total:,.0f}",
                      "sub": by_unit(spent) or "None posted on this day", "url": spent.url})
    if has_perm(user, "accounts"):      # kept by party, not by unit: only a total
        moved, due, nothing = sums(PaymentReceipt, "amount", unit="entry_type"), balances(day), [""] * len(columns)
        url = reverse("payment_list") + dates
        money += [Row(label, nothing, moved.get(kind, ZERO), url) for label, kind in (("Money received (Rs)", RECEIPT), ("Money paid (Rs)", PAYMENT))]
        money += [Row(label, nothing, sum((p.balance for p in due[kind].values()), ZERO), reverse(name) + f"?as_of={day:%Y-%m-%d}")
                  for label, kind, name in (("Receivable at close of day (Rs)", RECEIPT, "receivable"), ("Payable at close of day (Rs)", PAYMENT, "payable"))]
    if money:
        sections.append(("Money", money))
    if has_perm(user, "inventory"):
        stock, url = dict(stock_now(ids, day)), reverse("inventory") + f"?as_of={day:%Y-%m-%d}"
        found = [(f"{label} (kg)", lambda s, name=name: sum((kgs for _, kgs, _ in s[name]), ZERO)) for label, name in (("Single yarn", "yarn"), ("Double yarn", "double"))]
        found = [("Bales (kg)", lambda s: s["bale"].value), *found, *((f"{m}s", lambda s, m=m: s[m].value) for m in PER_BAG)]
        rows = []
        for label, figure in found:
            values = [figure(stock[c]) if c in stock else "" for c in columns]
            rows.append(Row(label, values, sum((v for v in values if v != ""), ZERO), url))
        sections.append(("Closing stock", rows))
    if has_perm(user, "attendance"):
        entry = LabourSalary.objects.filter(date=day).first()
        found = {c: getattr(entry, f) for c, f in METERS.items()} if entry else {}
        sections.append(("Staff", [row("Labour salary (Rs)", found, reverse("daily_attendance") + dates, blank=None)]))
    return {"columns": [f"Unit {unit_no(c)}" if c else "No unit" for c in columns], "sections": sections, "cards": cards}


def owner_report(request):
    need(request, "reports")
    user, ids, day, today = request.user, scope_ids(request), _day(request), timezone.localdate()
    d = cached("owner_report", (user.pk, sorted(ids), day), lambda: worked_out(user, ids, day))
    # the wastage alerts of this day only; the others (stock, job-work) are about now
    alerts = [a for a in alerts_for(user) if a[1] != "Production wastage" or a[2].startswith(f"{day:%d-%m-%Y}")] if has_perm(user, "dashboard") else None
    if request.GET.get("export"):
        def plain(v, places):
            return "Not entered" if v is None else v if v == "" else round(v, places) if places else v
        rows = []
        for title, lines in d["sections"]:
            rows.append([title.upper()] + [""] * (len(d["columns"]) + 1))
            rows += [[r.label, *(plain(v, r.places) for v in r.values), plain(r.total, r.places)] for r in lines]
        rows += [[f"ALERT: {area}: {message}"] + [""] * (len(d["columns"]) + 1) for _, area, message, _ in alerts or ()]
        return export(request.GET["export"], "Daily owner report", ["Item", *d["columns"], "Total"], rows, f"Date {day:%d-%m-%Y}")
    yesterday = today - datetime.timedelta(days=1)
    return render(request, "reports/daily_report.html", {
        **d, "day": day, "today": today, "alerts": alerts, "width": len(d["columns"]) + 2,
        "days": [("Yesterday", yesterday, day == yesterday), ("Today", today, day == today)],
        "earlier": day - datetime.timedelta(days=1), "later": day + datetime.timedelta(days=1) if day < today else None})
