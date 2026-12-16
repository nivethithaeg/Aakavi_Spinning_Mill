"""Report catalogue. Each report returns a dict with columns, rows and totals and
is rendered / exported (Excel, PDF, CSV, print) by the generic report view."""
import calendar
import datetime
from collections import OrderedDict, defaultdict
from decimal import Decimal

from django.db.models import Count, F, Q, Sum
from django.db.models.functions import TruncMonth, TruncWeek
from django.urls import reverse
from django.utils import timezone

from core.models import AuditLog, Config, Department, DocStatus, Unit
from inventory.models import Location, StockMove, TxnType
from masters.models import Item, ItemType, Machine, Party, YarnCount

from .services import YARN, ZERO, d0, pct, production_qs, wastage_basis, wastage_qs

POSTED = DocStatus.POSTED
REPORTS = OrderedDict()


def report(key, title, group, module="reports", filters=(), help=""):
    def deco(fn):
        REPORTS[key] = dict(key=key, title=title, group=group, module=module, filters=filters, fn=fn, help=help)
        return fn
    return deco


class P:
    """Parsed report parameters."""

    def __init__(self, request, unit_ids):
        g = request.GET
        today = timezone.localdate()
        self.g = g
        self.unit_ids = unit_ids
        self.date_from = _date(g.get("date_from")) or today.replace(day=1)
        self.date_to = _date(g.get("date_to")) or today
        self.as_of = _date(g.get("as_of")) or today
        self.month = g.get("month") or today.strftime("%Y-%m")
        self.item = g.get("item") or None
        self.item_type = g.get("item_type") or None
        self.count = g.get("count") or None
        self.party = g.get("party") or None
        self.department = g.get("department") or None
        self.machine = g.get("machine") or None
        self.location = g.get("location") or None
        self.group = g.get("group") or ""
        self.lot = g.get("lot") or ""
        self.status = g.get("status") or None


def _date(s):
    try:
        return datetime.date.fromisoformat(s) if s else None
    except ValueError:
        return None


def month_range(m):
    y, mo = [int(x) for x in m.split("-")]
    return datetime.date(y, mo, 1), datetime.date(y, mo, calendar.monthrange(y, mo)[1])


def moves(p, **extra):
    qs = StockMove.objects.filter(unit_id__in=p.unit_ids)
    if p.item:
        qs = qs.filter(item_id=p.item)
    if p.item_type:
        qs = qs.filter(item__item_type=p.item_type)
    if p.count:
        qs = qs.filter(count_id=p.count)
    if p.lot:
        qs = qs.filter(lot=p.lot)
    if p.party:
        qs = qs.filter(party_id=p.party)
    if p.location:
        qs = qs.filter(location=p.location)
    return qs.filter(**extra)


def link_doc(key, pk):
    return reverse("doc_detail", args=[key, pk])


# ====================================================================== daily summary
@report("daily", "Daily summary (production, dispatch, receipt, sales, purchase, expense)", "Management",
        filters=("date_range",))
def daily_summary(p):
    from expenses.models import Expense
    from trade.models import GoodsReceipt, SalesInvoice
    rows = []
    d = p.date_from
    tot = defaultdict(lambda: ZERO)
    while d <= p.date_to:
        prod = d0(production_qs(p.unit_ids, d, d).aggregate(s=Sum("production_kg"))["s"])
        waste = d0(wastage_qs(p.unit_ids, d, d).aggregate(s=Sum("qty"))["s"])
        disp = -d0(StockMove.objects.filter(unit_id__in=p.unit_ids, date=d, location=Location.STORE, qty__lt=0, is_reversal=False,
                                            txn_type__in=[TxnType.SALE, TxnType.DOUBLING_ISSUE, TxnType.CONVERSION_ISSUE, TxnType.TRANSFER_OUT])
                   .exclude(item__item_type=ItemType.PACKING).aggregate(s=Sum("qty"))["s"])
        recv = d0(StockMove.objects.filter(unit_id__in=p.unit_ids, date=d, location__in=[Location.STORE, Location.HOLD], qty__gt=0,
                                           is_reversal=False, txn_type__in=[TxnType.PURCHASE, TxnType.DOUBLING_RECEIPT,
                                                                            TxnType.CONVERSION_RECEIPT, TxnType.TRANSFER_IN])
                  .exclude(item__item_type=ItemType.PACKING).aggregate(s=Sum("qty"))["s"])
        sales = sum((i.totals()["total"] for i in SalesInvoice.objects.filter(unit_id__in=p.unit_ids, status=POSTED, date=d)), ZERO)
        purch = sum((i.totals()["total"] for i in GoodsReceipt.objects.filter(unit_id__in=p.unit_ids, status=POSTED, date=d)), ZERO)
        exp = d0(Expense.objects.filter(unit_id__in=p.unit_ids, status=POSTED, date=d).aggregate(s=Sum("amount"))["s"])
        vals = [prod, waste, disp, recv, sales, purch, exp]
        for i, v in enumerate(vals):
            tot[i] += v
        rows.append([d] + vals)
        d += datetime.timedelta(days=1)
    return dict(columns=["Date", "Production kg", "Wastage kg", "Dispatch kg", "Receipt kg", "Sales Rs", "Purchase Rs", "Expenses Rs"],
                rows=rows, totals=["Total"] + [tot[i] for i in range(7)],
                chart=dict(label="Production kg", points=[(str(r[0]), float(r[1])) for r in rows]))


# ====================================================================== stock
@report("stock", "Closing stock by unit / item / count / lot / location", "Inventory",
        filters=("as_of", "item_type", "item", "count", "location", "party", "lot", "group_lot"))
def closing_stock(p):
    qs = moves(p).filter(date__lte=p.as_of)
    fields = ["unit__code", "item__item_type", "item__name", "item__uom__code", "count__code", "location", "party__name", "item_id", "unit_id"]
    by_lot = p.group == "lot"
    if by_lot:
        fields.append("lot")
    data = qs.values(*fields).annotate(qty=Sum("qty"), pk=Sum("packages")).exclude(qty=0).order_by(
        "item__item_type", "item__name", "count__code", "unit__code", "location")
    rows = []
    loc = dict(Location.choices)
    types = dict(ItemType.choices)
    total = ZERO
    for r in data:
        row = [r["unit__code"], types.get(r["item__item_type"]), r["item__name"], r["count__code"] or ""]
        if by_lot:
            row.append(r["lot"])
        row += [loc[r["location"]], r["party__name"] or "", r["pk"], r["qty"], r["item__uom__code"]]
        rows.append(row)
        total += r["qty"]
    cols = ["Unit", "Type", "Item", "Count"] + (["Lot"] if by_lot else []) + ["Location", "Party", "Packages", "Closing qty", "UOM"]
    return dict(columns=cols, rows=rows, notes=f"As on {p.as_of}. Calculated from posted stock ledger only.",
                totals=[""] * (len(cols) - 2) + [total, ""])


REGISTER_COLS = OrderedDict([
    ("Receipts", [TxnType.PURCHASE, TxnType.SALE_RETURN, TxnType.OPENING]),
    ("Production", [TxnType.PRODUCTION, TxnType.WASTAGE]),
    ("Job-work receipts", [TxnType.DOUBLING_RECEIPT, TxnType.CONVERSION_RECEIPT]),
    ("Transfers in", [TxnType.TRANSFER_IN]),
    ("Sales", [TxnType.SALE, TxnType.PURCHASE_RETURN]),
    ("Doubling issue", [TxnType.DOUBLING_ISSUE]),
    ("Conversion issue", [TxnType.CONVERSION_ISSUE]),
    ("Issues / consumption", [TxnType.ISSUE, TxnType.RETURN, TxnType.CONSUMPTION]),
    ("Transfers out", [TxnType.TRANSFER_OUT]),
    ("Adjustments", [TxnType.ADJUSTMENT, TxnType.PHYSICAL_COUNT, TxnType.TRANSIT_LOSS, TxnType.QUALITY,
                     TxnType.DOUBLING_LOSS, TxnType.CONVERSION_LOSS]),
])


@report("register", "Stock register (opening + receipts + production - sales - issues = closing)", "Inventory",
        filters=("date_range", "item_type", "item", "count"))
def stock_register(p):
    """Own stock (store + quality hold) movement register per unit/item/count."""
    own = [Location.STORE, Location.HOLD]
    base = moves(p).filter(location__in=own)
    keys = ["unit__code", "item__name", "count__code"]
    opening = {tuple(r[k] for k in keys): r["s"] for r in
               base.filter(date__lt=p.date_from).values(*keys).annotate(s=Sum("qty"))}
    period = base.filter(date__gte=p.date_from, date__lte=p.date_to)
    mov = defaultdict(lambda: defaultdict(lambda: ZERO))
    for r in period.values(*keys, "txn_type").annotate(s=Sum("qty")):
        k = tuple(r[x] for x in keys)
        for col, types in REGISTER_COLS.items():
            if r["txn_type"] in types:
                mov[k][col] += r["s"]
    allk = sorted(set(opening) | set(mov), key=lambda k: (k[1], k[2] or "", k[0]))
    rows = []
    for k in allk:
        o = d0(opening.get(k))
        vals = [mov[k][c] for c in REGISTER_COLS]
        closing = o + sum(vals, ZERO)
        if not o and not any(vals):
            continue
        rows.append(list(k) + [o] + vals + [closing])
    return dict(columns=["Unit", "Item", "Count", "Opening"] + list(REGISTER_COLS) + ["Closing"], rows=rows,
                notes="Own stock (available + quality hold). Outflows are shown negative. Closing = opening + all columns.")


# ====================================================================== production
PROD_GROUPS = OrderedDict([("date", "Date"), ("shift__name", "Shift"), ("department__name", "Department"),
                           ("machine__code", "Machine"), ("count__code", "Count"), ("unit__code", "Unit"),
                           ("output_item__name", "Output item")])


@report("production", "Production report (date / shift / machine / department / count / unit)", "Production",
        filters=("date_range", "group_prod", "department", "machine", "count", "include_wip"))
def production_report(p):
    groups = [g for g in p.g.getlist("group") if g in PROD_GROUPS] or ["date", "count__code"]
    qs = production_qs(p.unit_ids, p.date_from, p.date_to, finished_only=p.g.get("include_wip") != "1")
    if p.department:
        qs = qs.filter(department_id=p.department)
    if p.machine:
        qs = qs.filter(machine_id=p.machine)
    if p.count:
        qs = qs.filter(count_id=p.count)
    data = qs.values(*groups).annotate(kg=Sum("production_kg"), n=Count("id"), down=Sum("downtime_minutes"),
                                       pk=Sum("packages")).order_by(*groups)
    rows = [[r[g] for g in groups] + [r["n"], r["pk"], r["down"], r["kg"]] for r in data]
    total = sum((r[-1] for r in rows), ZERO)
    chart = None
    if groups == ["date"]:
        chart = dict(label="Production kg", points=[(str(r[0]), float(r[-1])) for r in rows])
    return dict(columns=[PROD_GROUPS[g] for g in groups] + ["Entries", "Packages", "Downtime min", "Production kg"],
                rows=rows, totals=[""] * (len(groups) + 3) + [total], chart=chart,
                notes="Finished yarn output only unless 'include WIP stages' is ticked.")


WASTE_GROUPS = OrderedDict([("department__name", "Stage / department"), ("machine__code", "Machine"),
                            ("count__code", "Count"), ("unit__code", "Unit"), ("category__name", "Waste category"),
                            ("category__waste_class", "Waste class"), ("date", "Date"), ("disposition", "Disposition")])


@report("wastage", "Wastage kg and % (stage / machine / count / unit)", "Production",
        filters=("date_range", "group_waste", "department", "machine", "count"))
def wastage_report(p):
    g = p.g.get("group")
    mapping = {"department": "department__name", "machine": "machine__code", "count": "count__code", "unit": "unit__code"}
    groups = [mapping.get(x, x) for x in p.g.getlist("group") if mapping.get(x, x) in WASTE_GROUPS] or ["department__name"]
    qs = wastage_qs(p.unit_ids, p.date_from, p.date_to)
    if p.department:
        qs = qs.filter(department_id=p.department)
    if p.machine:
        qs = qs.filter(machine_id=p.machine)
    if p.count:
        qs = qs.filter(count_id=p.count)
    base, label = wastage_basis(p.unit_ids, p.date_from, p.date_to)
    data = qs.values(*groups).annotate(kg=Sum("qty")).order_by(*groups)
    rows = [[r[x] for x in groups] + [r["kg"], pct(r["kg"], base)] for r in data]
    total = sum((r[-2] for r in rows), ZERO)
    return dict(columns=[WASTE_GROUPS[x] for x in groups] + ["Waste kg", f"% of {label}"], rows=rows,
                totals=[""] * len(groups) + [total, pct(total, base)],
                notes=f"Basis for every percentage: waste kg / {label} ({base} kg) for the same units and period. "
                      "Change the basis in Settings (wastage_basis).")


@report("material_balance", "Fibre-to-yarn material balance (period / batch)", "Production",
        filters=("date_range", "by_lot"))
def material_balance(p):
    """Input-output balance per unit (or per production lot)."""
    by_lot = p.g.get("by_lot") == "1"
    from production.models import ProductionConsumption, ProductionEntry
    rows = []
    units = Unit.objects.filter(pk__in=p.unit_ids)
    if not by_lot:
        for u in units:
            ids = [u.pk]
            fibre_in = -d0(StockMove.objects.filter(unit_id=u.pk, date__gte=p.date_from, date__lte=p.date_to,
                                                        item__item_type=ItemType.FIBRE,
                                                        txn_type__in=[TxnType.CONSUMPTION, TxnType.ISSUE, TxnType.RETURN]).aggregate(s=Sum("qty"))["s"])
            yarn = d0(production_qs(ids, p.date_from, p.date_to).aggregate(s=Sum("production_kg"))["s"])
            waste = d0(wastage_qs(ids, p.date_from, p.date_to).aggregate(s=Sum("qty"))["s"])
            wip_change = d0(StockMove.objects.filter(unit_id=u.pk, date__gte=p.date_from, date__lte=p.date_to,
                                                     item__item_type=ItemType.WIP).aggregate(s=Sum("qty"))["s"])
            unexplained = fibre_in - yarn - waste - wip_change
            rows.append([u.code, fibre_in, yarn, waste, wip_change, unexplained, pct(yarn, fibre_in), pct(waste, fibre_in),
                         pct(unexplained, fibre_in)])
        cols = ["Unit", "Fibre input kg", "Yarn produced kg", "Waste kg", "WIP change kg", "Invisible loss / unexplained kg",
                "Yield %", "Waste %", "Invisible loss %"]
    else:
        entries = ProductionEntry.objects.filter(unit_id__in=p.unit_ids, status=POSTED, date__gte=p.date_from,
                                                 date__lte=p.date_to).exclude(lot="")
        lots = entries.values("unit__code", "lot").annotate(out=Sum("production_kg")).order_by("lot")
        for r in lots:
            cons = d0(ProductionConsumption.objects.filter(doc__in=entries.filter(lot=r["lot"], unit__code=r["unit__code"]))
                      .aggregate(s=Sum("qty"))["s"])
            waste = d0(wastage_qs(p.unit_ids, p.date_from, p.date_to).filter(lot=r["lot"]).aggregate(s=Sum("qty"))["s"])
            rows.append([r["unit__code"], r["lot"], cons, r["out"], waste, cons - r["out"] - waste, pct(r["out"], cons)])
        cols = ["Unit", "Lot", "Input consumed kg", "Output kg", "Waste kg", "Unexplained kg", "Yield %"]
    return dict(columns=cols, rows=rows, notes="Fibre input = fibre consumed/issued to production (net of returns).")


# ====================================================================== doubling
@report("doubling", "Doubling party-wise pending material & ageing", "Job-work",
        filters=("as_of", "party", "count"))
def doubling_pending(p):
    from jobwork.models import DoublingDispatch
    qs = DoublingDispatch.objects.filter(unit_id__in=p.unit_ids, status=POSTED).select_related("party", "count")
    if p.party:
        qs = qs.filter(party_id=p.party)
    if p.count:
        qs = qs.filter(count_id=p.count)
    agg = OrderedDict()
    for d in qs.order_by("party__name", "count__code"):
        r = d.reconciliation()
        if r["pending"] == 0:
            continue
        k = (d.party.name, d.count.code)
        a = agg.setdefault(k, defaultdict(lambda: ZERO))
        a["issued"] += r["issued"]
        a["received"] += r["received"]
        a["waste"] += r["wastage"] + r["rejected"] + r["returned"] + r["loss"]
        a["pending"] += r["pending"]
        days = (p.as_of - d.date).days
        b = "0-15" if days <= 15 else "16-30" if days <= 30 else "31-60" if days <= 60 else ">60"
        a[b] += r["pending"]
        a["charges"] += r["charges"]
    rows = [[k[0], k[1], v["issued"], v["received"], v["waste"], v["pending"], v["0-15"], v["16-30"], v["31-60"], v[">60"], v["charges"]]
            for k, v in agg.items()]
    return dict(columns=["Job worker", "Count", "Issued kg", "Double yarn recd kg", "Waste/rejected/loss kg", "Pending kg",
                         "0-15 days", "16-30 days", "31-60 days", ">60 days", "Charges booked Rs"], rows=rows,
                totals=["Total", ""] + [sum((r[i] for r in rows), ZERO) for i in range(2, 11)],
                notes="Pending = issued - accepted output - accounted wastage / rejection / returns / approved process loss.")


@report("doubling_recon", "Doubling dispatch-wise reconciliation", "Job-work", filters=("date_range", "party", "open_only"))
def doubling_recon(p):
    from jobwork.models import DoublingDispatch
    qs = DoublingDispatch.objects.filter(unit_id__in=p.unit_ids, status=POSTED, date__gte=p.date_from,
                                         date__lte=p.date_to).select_related("party", "count")
    if p.party:
        qs = qs.filter(party_id=p.party)
    rows = []
    for d in qs:
        r = d.reconciliation()
        if p.g.get("open_only") == "1" and r["pending"] == 0:
            continue
        rows.append([d.doc_no, d.date, d.party.name, d.count.code, d.lot, r["issued"], r["received"], r["rejected"],
                     r["wastage"], r["returned"], r["loss"], r["pending"], r["pending_pct"], d.expected_return_date,
                     "OVERDUE" if r["overdue"] else ("OK" if r["pending"] == 0 else "Open")])
    return dict(columns=["Dispatch", "Date", "Job worker", "Count", "Lot", "Issued", "Accepted", "Rejected", "Wastage",
                         "Returned single", "Process loss", "Pending", "Pending %", "Expected return", "State"], rows=rows,
                links=[link_doc("doubling_dispatch", d.pk) for d in qs])


# ====================================================================== conversion
@report("conversion", "Conversion party-wise fibre / WIP / yarn / wastage / pending", "Job-work",
        filters=("date_range", "party"))
def conversion_balance(p):
    from conversion.models import ConversionDispatch
    qs = ConversionDispatch.objects.filter(unit_id__in=p.unit_ids, status=POSTED, date__lte=p.date_to).select_related("party", "fibre_item")
    if p.party:
        qs = qs.filter(party_id=p.party)
    rows = []
    for c in qs.order_by("party__name", "date"):
        b = c.balance()
        rows.append([c.party.name, c.doc_no, c.date, c.fibre_item.name, c.lot, b["sent"], b["transit_shortage"], b["yarn"],
                     b["waste"], b["unused_returned"], b["process_loss"], b["wip"], b["fibre_at_party"], b["pending"],
                     b["yield_pct"], b["pending_pct"], b["charges"], "OUT OF TOLERANCE" if b["out_of_tolerance"] else ""])
    cols = ["Party", "Dispatch", "Date", "Fibre", "Lot", "Fibre sent", "Transit short", "Yarn recd", "Waste", "Unused fibre back",
            "Approved loss", "WIP", "Fibre at party", "Pending total", "Yield %", "Pending %", "Charges Rs", "Flag"]
    return dict(columns=cols, rows=rows, totals=["Total", "", "", "", ""] + [sum((r[i] for r in rows), ZERO) for i in range(5, 14)] + ["", "", sum((r[16] for r in rows), ZERO), ""],
                notes=f"Tolerance: {Config.get('conversion_tolerance_pct')}% of fibre sent (Settings > conversion_tolerance_pct).")


# ====================================================================== transfers
@report("transfers", "Inter-unit transfers - in transit & discrepancies", "Inventory", filters=("date_range", "state"))
def transfer_report(p):
    from transfers.models import StockTransfer
    qs = StockTransfer.objects.filter(Q(unit_id__in=p.unit_ids) | Q(to_unit_id__in=p.unit_ids), status=POSTED,
                                      date__gte=p.date_from, date__lte=p.date_to).select_related("unit", "to_unit")
    if p.g.get("state"):
        qs = qs.filter(transfer_state=p.g["state"])
    rows = []
    for t in qs:
        rec = t.posted_receipt()
        recd = sum((l.qty for l in rec.lines.all()), ZERO) if rec else None
        diff = (recd - t.sent_qty()) if rec else None
        rows.append([t.doc_no, t.date, t.unit.code, t.to_unit.code, t.sent_qty(), rec.date if rec else "", recd, diff,
                     t.get_transfer_state_display(), t.hours_in_transit or "", "OVERDUE" if t.ack_overdue else ""])
    return dict(columns=["Transfer", "Date", "From", "To", "Sent", "Received on", "Received", "Difference", "State",
                         "Hours in transit", "Ack overdue"], rows=rows, links=[link_doc("transfer", t.pk) for t in qs])


# ====================================================================== packing
@report("packing", "Packing material consumption & reorder", "Inventory", filters=("date_range",))
def packing_report(p):
    items = Item.objects.filter(item_type=ItemType.PACKING, active=True)
    yarn_kg = d0(production_qs(p.unit_ids, p.date_from, p.date_to).aggregate(s=Sum("production_kg"))["s"])
    rows = []
    for u in Unit.objects.filter(pk__in=p.unit_ids):
        for it in items:
            base = StockMove.objects.filter(unit=u, item=it, location=Location.STORE)
            opening = d0(base.filter(date__lt=p.date_from).aggregate(s=Sum("qty"))["s"])
            per = base.filter(date__gte=p.date_from, date__lte=p.date_to)
            receipts = d0(per.filter(qty__gt=0).aggregate(s=Sum("qty"))["s"])
            consumed = -d0(per.filter(txn_type__in=[TxnType.ISSUE, TxnType.RETURN, TxnType.CONSUMPTION]).aggregate(s=Sum("qty"))["s"])
            other_out = -d0(per.filter(qty__lt=0).exclude(txn_type__in=[TxnType.ISSUE, TxnType.RETURN, TxnType.CONSUMPTION]).aggregate(s=Sum("qty"))["s"])
            closing = d0(base.filter(date__lte=p.date_to).aggregate(s=Sum("qty"))["s"])
            if not (opening or receipts or consumed or closing):
                continue
            uyarn = d0(production_qs([u.pk], p.date_from, p.date_to).aggregate(s=Sum("production_kg"))["s"])
            per1000 = (consumed / uyarn * 1000).quantize(Decimal("0.01")) if uyarn else ""
            flag = "REORDER" if closing <= it.reorder_level else ""
            rows.append([u.code, it.name, it.uom.code, opening, receipts, consumed, other_out, closing, it.reorder_level, per1000, flag])
    return dict(columns=["Unit", "Item", "UOM", "Opening", "Receipts", "Consumed (net of returns)", "Other out", "Closing",
                         "Reorder level", "Per 1,000 kg yarn", "Flag"], rows=rows,
                notes=f"Yarn produced in the period (all selected units): {yarn_kg} kg.")


# ====================================================================== HR
@report("attendance_daily", "Department-wise attendance for a day", "HR", module="attendance", filters=("as_of", "department"))
def attendance_daily(p):
    from hr.models import Attendance, Employee
    emps = Employee.objects.filter(unit_id__in=p.unit_ids, status="ACTIVE", joining_date__lte=p.as_of)
    if p.department:
        emps = emps.filter(department_id=p.department)
    att = Attendance.objects.filter(employee__in=emps, date=p.as_of)
    by = defaultdict(lambda: defaultdict(int))
    for a in att.values("employee__unit__code", "employee__department__name", "status").annotate(n=Count("id")):
        by[(a["employee__unit__code"], a["employee__department__name"])][a["status"]] += a["n"]
    rows = []
    for r in emps.values("unit__code", "department__name").annotate(n=Count("id")).order_by("unit__code", "department__name"):
        k = (r["unit__code"], r["department__name"])
        s = by[k]
        marked = sum(s.values())
        present = s["P"] + s["OD"] + s["HD"] * Decimal("0.5")
        rows.append([k[0], k[1], r["n"], present, s["A"], s["L"], s["WO"] + s["H"], s["HD"], r["n"] - marked, pct(present, r["n"])])
    return dict(columns=["Unit", "Department", "Strength", "Present", "Absent", "Leave", "Off / holiday", "Half days",
                         "Not marked", "Present %"], rows=rows,
                totals=["Total", ""] + [sum((r[i] for r in rows), 0) for i in range(2, 9)] + [""])


@report("attendance_monthly", "Monthly attendance summary & payroll inputs", "HR", module="attendance",
        filters=("month", "department"))
def attendance_monthly(p):
    from hr.models import Attendance, Employee
    start, end = month_range(p.month)
    emps = Employee.objects.filter(unit_id__in=p.unit_ids, joining_date__lte=end).exclude(
        status="JOINING").exclude(last_working_day__lt=start).select_related("department", "unit").order_by("unit__code", "code")
    if p.department:
        emps = emps.filter(department_id=p.department)
    att = defaultdict(lambda: defaultdict(lambda: Decimal(0)))
    for a in Attendance.objects.filter(employee__in=emps, date__gte=start, date__lte=end).values(
            "employee_id", "status").annotate(n=Count("id"), ot=Sum("ot_hours"), late=Sum("late_minutes")):
        att[a["employee_id"]][a["status"]] += a["n"]
        att[a["employee_id"]]["ot"] += a["ot"] or 0
        att[a["employee_id"]]["late"] += a["late"] or 0
    days = (end - start).days + 1
    rows = []
    for e in emps:
        s = att[e.pk]
        present = s["P"] + s["OD"] + s["HD"] * Decimal("0.5")
        paid = present + s["L"] + s["WO"] + s["H"]
        rows.append([e.unit.code, e.code, e.name, e.department.name, s["P"] + s["OD"], s["HD"], s["A"], s["L"], s["WO"] + s["H"],
                     present, paid, s["ot"], s["late"], days])
    return dict(columns=["Unit", "Code", "Name", "Department", "Present", "Half days", "Absent", "Leave", "Off/holiday",
                         "Worked days", "Payable days", "OT hours", "Late minutes", "Days in month"], rows=rows,
                notes="Payroll-ready input: payable days = worked + approved leave + weekly off/holidays.")


@report("payroll", "Salary register (estimated from payroll inputs)", "HR", module="payroll", filters=("month", "department"))
def payroll_report(p):
    from hr.models import Employee
    data = attendance_monthly(p)
    emp = {e.code: e for e in Employee.objects.filter(code__in=[r[1] for r in data["rows"]])}
    rows = []
    for r in data["rows"]:
        e = emp[r[1]]
        payable, ot, days = r[10], r[11], r[13]
        if e.wage_basis == "MONTHLY":
            earned = (e.monthly_gross / days * payable).quantize(Decimal("1"))
        else:
            earned = (e.daily_rate * r[9]).quantize(Decimal("1"))
        ot_amt = (ot * e.ot_rate_per_hour).quantize(Decimal("1"))
        rows.append([r[0], e.code, e.name, r[3], e.get_wage_basis_display(), e.monthly_gross, payable, earned, ot, ot_amt, earned + ot_amt])
    return dict(columns=["Unit", "Code", "Name", "Department", "Basis", "Monthly gross / rate", "Payable days", "Earned",
                         "OT hours", "OT amount", "Gross payable"], rows=rows,
                totals=["Total"] + [""] * 6 + [sum((r[7] for r in rows), 0), "", sum((r[9] for r in rows), 0), sum((r[10] for r in rows), 0)],
                notes="Statutory deductions (PF/ESI/PT) are computed in the payroll system; this is the input register.")


@report("headcount", "Employee headcount, joiners & leavers", "HR", module="hr", filters=("date_range",))
def headcount(p):
    from hr.models import Employee
    rows = []
    emps = Employee.objects.filter(unit_id__in=p.unit_ids)
    for r in emps.values("unit__code", "department__name").annotate(
            active=Count("id", filter=Q(status="ACTIVE")),
            joined=Count("id", filter=Q(joining_date__gte=p.date_from, joining_date__lte=p.date_to)),
            left=Count("id", filter=Q(last_working_day__gte=p.date_from, last_working_day__lte=p.date_to)),
            contract=Count("id", filter=Q(status="ACTIVE", employment_type="CONTRACT"))).order_by("unit__code", "department__name"):
        rows.append([r["unit__code"], r["department__name"], r["active"], r["contract"], r["joined"], r["left"]])
    return dict(columns=["Unit", "Department", "Active headcount", "of which contract", "Joined in period", "Left in period"],
                rows=rows, totals=["Total", ""] + [sum((r[i] for r in rows), 0) for i in range(2, 6)])


@report("absenteeism", "Absenteeism, leave frequency & overtime", "HR", module="attendance", filters=("date_range", "department"))
def absenteeism(p):
    from hr.models import Attendance
    qs = Attendance.objects.filter(unit_id__in=p.unit_ids, date__gte=p.date_from, date__lte=p.date_to)
    if p.department:
        qs = qs.filter(employee__department_id=p.department)
    rows = []
    for r in qs.values("unit__code", "employee__department__name").annotate(
            total=Count("id", filter=~Q(status__in=["WO", "H"])), absent=Count("id", filter=Q(status="A")),
            leave=Count("id", filter=Q(status="L")), late=Count("id", filter=Q(late_minutes__gt=0)),
            ot=Sum("ot_hours")).order_by("unit__code", "employee__department__name"):
        rows.append([r["unit__code"], r["employee__department__name"], r["total"], r["absent"], pct(r["absent"], r["total"]),
                     r["leave"], r["late"], r["ot"] or 0])
    return dict(columns=["Unit", "Department", "Man-days scheduled", "Absent", "Absenteeism %", "Leave days", "Late arrivals", "OT hours"],
                rows=rows)


@report("labour_cost", "Labour cost per kg", "HR", module="payroll", filters=("month",))
def labour_cost(p):
    from expenses.models import Expense
    start, end = month_range(p.month)
    pay = payroll_report(p)
    by_unit = defaultdict(lambda: ZERO)
    for r in pay["rows"]:
        by_unit[r[0]] += Decimal(r[10])
    rows = []
    for u in Unit.objects.filter(pk__in=p.unit_ids):
        prod = d0(production_qs([u.pk], start, end).aggregate(s=Sum("production_kg"))["s"])
        contract = d0(Expense.objects.filter(unit=u, status=POSTED, date__gte=start, date__lte=end,
                                             category__group="LABOUR").aggregate(s=Sum("amount"))["s"])
        cost = by_unit[u.code] + contract
        rows.append([u.code, by_unit[u.code], contract, cost, prod, (cost / prod).quantize(Decimal("0.01")) if prod else ""])
    return dict(columns=["Unit", "Payroll (estimated)", "Labour expenses booked", "Total labour cost", "Yarn produced kg", "Rs per kg"],
                rows=rows)


# ====================================================================== finance
EXP_GROUPS = OrderedDict([("date", "Date"), ("week", "Week"), ("month", "Month"), ("category__group", "Category group"),
                          ("category__name", "Category"), ("department__name", "Department"), ("unit__code", "Unit"),
                          ("payment_mode", "Payment mode")])


@report("expenses", "Expense report (daily / weekly / monthly / category / department / unit)", "Finance",
        module="expenses", filters=("date_range", "group_exp"))
def expense_report(p):
    from expenses.models import Expense
    groups = [g for g in p.g.getlist("group") if g in EXP_GROUPS] or ["category__name"]
    qs = Expense.objects.filter(unit_id__in=p.unit_ids, status=POSTED, date__gte=p.date_from, date__lte=p.date_to)
    qs = qs.annotate(week=TruncWeek("date"), month=TruncMonth("date"))
    data = qs.values(*groups).annotate(amt=Sum("amount"), n=Count("id")).order_by(*groups)
    rows = [[r[g] for g in groups] + [r["n"], r["amt"]] for r in data]
    return dict(columns=[EXP_GROUPS[g] for g in groups] + ["Entries", "Amount Rs"], rows=rows,
                totals=[""] * len(groups) + [sum((r[-2] for r in rows), 0), sum((r[-1] for r in rows), ZERO)])


@report("cashbook", "Cash / bank book", "Finance", module="finance_reports", filters=("date_range", "mode"))
def cashbook(p):
    from expenses.models import Expense
    from trade.models import Voucher
    mode = p.g.get("mode")
    rows = []
    ex = Expense.objects.filter(unit_id__in=p.unit_ids, status=POSTED, date__gte=p.date_from, date__lte=p.date_to)
    vc = Voucher.objects.filter(unit_id__in=p.unit_ids, status=POSTED, date__gte=p.date_from, date__lte=p.date_to)
    if mode:
        ex = ex.filter(payment_mode=mode)
        vc = vc.filter(mode=mode)
    for e in ex.select_related("category", "unit"):
        rows.append([e.date, e.unit.code, e.doc_no, "Expense", e.payee_name, str(e.category), e.get_payment_mode_display(), "", e.amount])
    for v in vc.select_related("party", "unit"):
        inflow = v.voucher_type == "RECEIPT"
        rows.append([v.date, v.unit.code, v.doc_no, v.get_voucher_type_display(), v.party.name, v.reference, v.get_mode_display(),
                     v.amount if inflow else "", "" if inflow else v.amount])
    rows.sort(key=lambda r: (r[0], r[2]))
    rin = sum((r[7] for r in rows if r[7] != ""), ZERO)
    rout = sum((r[8] for r in rows if r[8] != ""), ZERO)
    return dict(columns=["Date", "Unit", "Doc", "Type", "Party / payee", "Particulars", "Mode", "Receipts", "Payments"], rows=rows,
                totals=["Total", "", "", "", "", "", "", rin, rout], notes=f"Net flow: {rin - rout}")


def _trade_register(p, model, party_label):
    qs = model.objects.filter(unit_id__in=p.unit_ids, status=POSTED, date__gte=p.date_from, date__lte=p.date_to).select_related("party", "unit")
    if p.party:
        qs = qs.filter(party_id=p.party)
    rows = []
    for d in qs:
        for l in d.lines.all():
            if p.count and str(l.count_id) != str(p.count):
                continue
            if p.item and str(l.item_id) != str(p.item):
                continue
            rows.append([d.date, d.unit.code, d.doc_no, d.party.name, l.item.name, l.count.code if l.count else "", l.lot,
                         l.qty, l.rate, l.amount, l.tax, l.total])
    return dict(columns=["Date", "Unit", "Doc", party_label, "Item", "Count", "Lot", "Qty", "Rate", "Amount", "Tax", "Total"],
                rows=rows, totals=["Total"] + [""] * 6 + [sum((r[7] for r in rows), ZERO), "", sum((r[9] for r in rows), ZERO),
                                                          sum((r[10] for r in rows), ZERO), sum((r[11] for r in rows), ZERO)])


@report("sales", "Sales register (item / count / customer)", "Finance", module="sales", filters=("date_range", "party", "item", "count"))
def sales_register(p):
    from trade.models import SalesInvoice
    return _trade_register(p, SalesInvoice, "Customer")


@report("purchase", "Purchase register", "Finance", module="purchase", filters=("date_range", "party", "item", "count"))
def purchase_register(p):
    from trade.models import GoodsReceipt
    return _trade_register(p, GoodsReceipt, "Supplier")


def _outstanding(p, side):
    """Invoice-wise outstanding. side = 1: receivables (party owes us), -1: payables (we owe the party).
    Payments clear the oldest bills first, so a party's balance sits in its latest bills."""
    from trade.models import LedgerEntry
    all_units = set(p.unit_ids) >= set(Unit.objects.values_list("id", flat=True))
    qs = LedgerEntry.objects.filter(date__lte=p.as_of)
    if not all_units:
        qs = qs.filter(unit_id__in=p.unit_ids)      # opening balances are only known group-wide
    role = p.g.get("party_role")
    parties = Party.objects.all()
    if role:
        parties = parties.filter(**{role: True})
    bill_side = "debit" if side > 0 else "credit"
    reversed_docs = set(qs.filter(is_reversal=True).values_list("doc_key", "doc_id"))

    from core.registry import DOCS, build
    build()
    cat_cache = {}

    def category(e):
        """PSF / VSF / Solar / Others, from the invoice or bill; other documents count as Others."""
        if e is None:
            return "Others"
        key = (e.doc_key, e.doc_id)
        if key not in cat_cache:
            dt = DOCS.get(e.doc_key)
            doc = dt.model.objects.filter(pk=e.doc_id).first() if dt else None
            cat_cache[key] = doc.get_category_display() if doc is not None and hasattr(doc, "get_category_display") \
                else "Others"
        return cat_cache[key]

    def due_text(due):
        if due is None:
            return ""
        d = (p.as_of - due).days
        return f"{d} days overdue" if d > 0 else "Due today" if d == 0 else f"{-d} days left"

    rows, links, row_classes = [], [], []
    grand_total, parties_due = ZERO, 0
    n = 0
    for party in parties.order_by("name"):
        pq = qs.filter(party=party)
        agg = pq.aggregate(d=Sum("debit"), c=Sum("credit"))
        bal = (party.opening_balance if all_units else ZERO) + d0(agg["d"]) - d0(agg["c"])
        remaining = bal * side
        if remaining <= 0:
            continue
        bills = []
        for e in pq.filter(**{f"{bill_side}__gt": 0}, is_reversal=False).order_by("-date", "-id"):
            if remaining <= 0:
                break
            if (e.doc_key, e.doc_id) in reversed_docs:
                continue
            value = getattr(e, bill_side)
            owed = min(value, remaining)
            remaining -= owed
            bills.append((e.date, e.doc_no, value, owed, e.due_date or e.date, e))
        if remaining > 0:   # part of the balance comes from the opening balance
            bills.append((None, "Opening balance", remaining, remaining, None, None))
        n += 1      # first bill on the party's row, the rest underneath with S.No / Name left blank
        grand_total += bal * side
        parties_due += 1
        running = ZERO     # Balance = running total of what is still unpaid, bill by bill
        for i, (date, no, value, owed, due, e) in enumerate(reversed(bills)):
            running += owed
            rows.append([n if i == 0 else "", party.name if i == 0 else "", date, no, value, running, due_text(due),
                         category(e)])
            links.append(reverse("doc_detail", args=[e.doc_key, e.doc_id]) if e and e.doc_key else "")
            row_classes.append("group-first" if i == 0 else "group-more")
    word = "Invoice" if side > 0 else "Bill"
    return dict(columns=["S.No", "Name", f"{word} date", f"{word} number", "Value Rs", "Balance Rs", "Due days", "Category"],
                rows=rows, links=links, link_col=3, row_classes=row_classes,
                summary=[("Total receivable (Rs)" if side > 0 else "Total payable (Rs)", grand_total,
                          f"{parties_due} part{'y' if parties_due == 1 else 'ies'} · {sum(1 for r in rows if r[3])} bills")],
                notes=("Invoices customers and other parties have not yet paid in full." if side > 0
                       else "Bills we have not yet paid in full.")
                + " Balance = running total of the unpaid amount down each party's bills, so the last row is the party's total due (payments clear the oldest bills first). Category = PSF / VSF / Solar / Others as set on the invoice.")


@report("receivables", "Receivables", "Finance", module="accounts", filters=("as_of", "party_role"))
def receivables(p):
    return _outstanding(p, 1)


@report("payables", "Payables", "Finance", module="accounts", filters=("as_of", "party_role"))
def payables(p):
    """One row per unpaid bill, grouped by party. The bill's unpaid amount sits under its type
    (Material / Conversion / Doubling / Indirect / Others); Date, Cash and Bank show what has
    already been paid to the party (last payment date, amounts paid in cash and by bank)."""
    from expenses.models import Expense
    from trade.models import LedgerEntry, Voucher
    all_units = set(p.unit_ids) >= set(Unit.objects.values_list("id", flat=True))
    qs = LedgerEntry.objects.filter(date__lte=p.as_of)
    if not all_units:
        qs = qs.filter(unit_id__in=p.unit_ids)
    role = p.g.get("party_role")
    parties = Party.objects.all()
    if role:
        parties = parties.filter(**{role: True})
    reversed_docs = set(qs.filter(is_reversal=True).values_list("doc_key", "doc_id"))
    MATERIAL, CONVERSION, DOUBLING, INDIRECT, OTHERS = range(5)
    type_col = {"PURCHASE": MATERIAL, "CONVERSION_CHARGE": CONVERSION, "JOB_CHARGE": DOUBLING}
    groups = {}     # name -> dict(phone, bills=[(date, due, col, amount, url)], cash, bank, last_paid)

    def group(name, phone=""):
        return groups.setdefault(name, dict(phone=phone, bills=[], cash=ZERO, bank=ZERO, last_paid=None))

    def paid(g, date, amount, mode):
        g["cash" if mode == "CASH" else "bank"] += amount
        g["last_paid"] = max(g["last_paid"] or date, date)

    for party in parties.order_by("name"):
        pq = qs.filter(party=party)
        agg = pq.aggregate(d=Sum("debit"), c=Sum("credit"))
        owed = -((party.opening_balance if all_units else ZERO) + d0(agg["d"]) - d0(agg["c"]))
        if owed <= 0:
            continue
        g = group(party.name, party.phone)
        remaining = owed
        for e in pq.filter(credit__gt=0, is_reversal=False).order_by("-date", "-id"):
            if remaining <= 0:
                break
            if (e.doc_key, e.doc_id) in reversed_docs:
                continue
            amt = min(e.credit, remaining)
            remaining -= amt
            g["bills"].append((e.date, e.due_date or e.date, type_col.get(e.entry_type, OTHERS), amt,
                               reverse("doc_detail", args=[e.doc_key, e.doc_id])))
        if remaining > 0:
            g["bills"].append((None, None, OTHERS, remaining, ""))
        modes = dict(Voucher.objects.filter(pk__in=pq.filter(entry_type="PAYMENT").values("doc_id"))
                     .values_list("pk", "mode"))
        for e in pq.filter(entry_type="PAYMENT", is_reversal=False, debit__gt=0):
            if (e.doc_key, e.doc_id) not in reversed_docs:
                paid(g, e.date, e.debit, modes.get(e.doc_id, "BANK"))

    # Indirect payables: expenses entered as Unpaid (not cancelled / reversed / draft)
    exp = Expense.objects.filter(unit_id__in=p.unit_ids, date__lte=p.as_of).select_related("vendor")
    if role:
        exp = exp.filter(**{f"vendor__{role}": True})
    for x in exp.filter(payment_status="UNPAID", status__in=[DocStatus.SUBMITTED, DocStatus.APPROVED, DocStatus.POSTED]):
        g = group(x.payee_name, x.vendor.phone if x.vendor_id else "")
        g["bills"].append((x.date, x.date, INDIRECT, x.amount, reverse("doc_detail", args=["expense", x.pk])))
    for x in exp.filter(payment_status__in=["PAID", "CHEQUE"], status=DocStatus.POSTED):
        if x.payee_name in groups:      # already paid to a party that still has unpaid bills
            paid(groups[x.payee_name], x.paid_on or x.date, x.amount, x.payment_mode)

    def due_text(due):
        if due is None:
            return ""
        d = (p.as_of - due).days
        return f"{d} days overdue" if d > 0 else "Due today" if d == 0 else f"{-d} days left"

    rows, cell_links, row_classes, total, nbills = [], [], [], ZERO, 0
    for n, name in enumerate(sorted(groups, key=str.lower), 1):
        g = groups[name]
        bills = sorted(g["bills"], key=lambda b: (b[0] is not None, b[0] or datetime.date.min))
        for i, (date, due, col, amt, url) in enumerate(bills):
            amounts = ["", "", "", "", ""]
            amounts[col] = amt
            first = i == 0
            rows.append([n if first else "", name if first else "", g["phone"] if first else ""] + amounts
                        + [due_text(due), g["last_paid"] if first else "",
                           g["cash"] if first else "", g["bank"] if first else ""])
            cell_links.append({3 + col: url} if url else {})
            row_classes.append("group-first" if first else "group-more")
            total += amt
            nbills += 1
    return dict(columns=["S.No", "Party name", "Phone", "Material payable", "Conversion", "Doubling", "Indirect payable",
                         "Others", "Due days", "Date", "Cash", "Bank"],
                header_groups=[(None, 3), ("Roles", 5), (None, 4)],
                rows=rows, cell_links=cell_links, row_classes=row_classes,
                summary=[("Total payable (Rs)", total, f"{len(groups)} part{'y' if len(groups) == 1 else 'ies'} · {nbills} bills")],
                notes="One row per unpaid bill, under its type. Indirect payable = expenses entered as Unpaid. "
                      "Date / Cash / Bank = last payment date and amounts already paid to the party in cash and by bank. "
                      "Payments clear the oldest bills first.")


@report("party_ledger", "Party ledger statement", "Finance", module="accounts", filters=("date_range", "party"))
def party_ledger(p):
    from trade.models import LedgerEntry
    from trade.services import party_balance
    if not p.party:
        return dict(columns=["Select a party"], rows=[])
    party = Party.objects.get(pk=p.party)
    opening = party_balance(party, None, p.date_from - datetime.timedelta(days=1))
    rows = [[p.date_from, "", "Opening balance", "", "", opening]]
    bal = opening
    for e in LedgerEntry.objects.filter(party=party, date__gte=p.date_from, date__lte=p.date_to).order_by("date", "id"):
        bal += e.debit - e.credit
        rows.append([e.date, e.doc_no, f"{e.get_entry_type_display()} {e.narration}", e.debit or "", e.credit or "", bal])
    return dict(columns=["Date", "Doc", "Particulars", "Debit", "Credit", "Balance (Dr +)"], rows=rows,
                title_suffix=party.name)


# ====================================================================== management
@report("monthly_mis", "Unit-wise & consolidated monthly management report", "Management", filters=("month",))
def monthly_mis(p):
    from expenses.models import Expense
    from hr.models import Employee
    from trade.models import GoodsReceipt, SalesInvoice
    start, end = month_range(p.month)
    units = list(Unit.objects.filter(pk__in=p.unit_ids))
    metrics = OrderedDict()

    def put(label, fn):
        vals = [fn([u.pk]) for u in units]
        metrics[label] = vals + [fn([u.pk for u in units])]

    put("Yarn production kg", lambda ids: d0(production_qs(ids, start, end).aggregate(s=Sum("production_kg"))["s"]))
    for t, lbl in [(ItemType.SINGLE_YARN, "single"), (ItemType.DOUBLE_YARN, "double")]:
        put(f"  of which {lbl} yarn kg", lambda ids, t=t: d0(production_qs(ids, start, end).filter(output_item__item_type=t).aggregate(s=Sum("production_kg"))["s"]))
    put("Wastage kg", lambda ids: d0(wastage_qs(ids, start, end).aggregate(s=Sum("qty"))["s"]))
    put("Wastage %", lambda ids: pct(d0(wastage_qs(ids, start, end).aggregate(s=Sum("qty"))["s"]), wastage_basis(ids, start, end)[0]))
    put("Sales qty kg", lambda ids: sum((i.totals()["qty"] for i in SalesInvoice.objects.filter(unit_id__in=ids, status=POSTED, date__gte=start, date__lte=end)), ZERO))
    put("Sales value Rs", lambda ids: sum((i.totals()["total"] for i in SalesInvoice.objects.filter(unit_id__in=ids, status=POSTED, date__gte=start, date__lte=end)), ZERO))
    put("Purchases Rs", lambda ids: sum((i.totals()["total"] for i in GoodsReceipt.objects.filter(unit_id__in=ids, status=POSTED, date__gte=start, date__lte=end)), ZERO))
    put("Expenses Rs", lambda ids: d0(Expense.objects.filter(unit_id__in=ids, status=POSTED, date__gte=start, date__lte=end).aggregate(s=Sum("amount"))["s"]))
    for t, lbl in [(ItemType.FIBRE, "Fibre"), (ItemType.SINGLE_YARN, "Single yarn"), (ItemType.DOUBLE_YARN, "Double yarn")]:
        put(f"Closing {lbl} stock kg", lambda ids, t=t: d0(StockMove.objects.filter(unit_id__in=ids, item__item_type=t, date__lte=end,
                                                                                    location__in=[Location.STORE, Location.HOLD]).aggregate(s=Sum("qty"))["s"]))
    put("Material with doubling parties kg", lambda ids: d0(StockMove.objects.filter(unit_id__in=ids, location=Location.PARTY, party__is_doubler=True, date__lte=end).aggregate(s=Sum("qty"))["s"]))
    put("Material with conversion parties kg", lambda ids: d0(StockMove.objects.filter(unit_id__in=ids, location=Location.PARTY, party__is_converter=True, date__lte=end).aggregate(s=Sum("qty"))["s"]))
    put("In transit (inter-unit) kg", lambda ids: d0(StockMove.objects.filter(unit_id__in=ids, location=Location.TRANSIT, date__lte=end).aggregate(s=Sum("qty"))["s"]))
    put("Active headcount", lambda ids: Employee.objects.filter(unit_id__in=ids, status="ACTIVE").count())
    rows = [[k] + v for k, v in metrics.items()]
    return dict(columns=["Metric"] + [u.code for u in units] + ["Consolidated"], rows=rows,
                notes=f"Month {p.month}. Consolidated = sum of the unit columns, computed from posted transactions.")


@report("maintenance", "Machine downtime & maintenance cost", "Management", filters=("date_range", "machine"))
def maintenance_report(p):
    from maintenance.models import Breakdown, PMRecord
    rows = []
    machines = Machine.objects.filter(unit_id__in=p.unit_ids)
    if p.machine:
        machines = machines.filter(pk=p.machine)
    for m in machines:
        bd = Breakdown.objects.filter(machine=m, start__date__gte=p.date_from, start__date__lte=p.date_to)
        pm = PMRecord.objects.filter(schedule__machine=m, done_on__gte=p.date_from, done_on__lte=p.date_to)
        down = sum((b.downtime_minutes for b in bd), 0)
        prod_down = d0(production_qs([m.unit_id], p.date_from, p.date_to, finished_only=False).filter(machine=m).aggregate(s=Sum("downtime_minutes"))["s"])
        cost = sum((b.total_cost for b in bd), ZERO) + d0(pm.aggregate(s=Sum("cost"))["s"])
        if not (bd.exists() or pm.exists() or prod_down):
            continue
        rows.append([m.unit.code, m.code, m.name, bd.count(), down, prod_down, pm.count(), cost])
    return dict(columns=["Unit", "Machine", "Name", "Breakdowns", "Breakdown downtime min", "Production-entry downtime min",
                         "PM done", "Maintenance cost Rs"], rows=rows)


@report("quality", "Quality test results", "Management", module="quality", filters=("date_range", "count"))
def quality_report(p):
    from quality.models import QualityTest
    qs = QualityTest.objects.filter(unit_id__in=p.unit_ids, test_date__gte=p.date_from, test_date__lte=p.date_to).select_related("item", "count", "unit")
    if p.count:
        qs = qs.filter(count_id=p.count)
    rows = [[t.test_date, t.unit.code, t.item.name, t.count.code if t.count else "", t.lot, t.actual_count, t.count_cv, t.lea_strength,
             t.csp, t.u_pct, t.cv_pct, t.ipi, t.hairiness, t.get_result_display()] for t in qs]
    return dict(columns=["Date", "Unit", "Item", "Count", "Lot", "Actual Ne", "Count CV%", "Lea strength", "CSP", "U%", "CV%",
                         "IPI", "Hairiness", "Result"], rows=rows)


@report("audit", "Audit log", "Administration", module="audit", filters=("date_range", "search"))
def audit_report(p):
    qs = AuditLog.objects.filter(timestamp__date__gte=p.date_from, timestamp__date__lte=p.date_to).select_related("user")
    q = p.g.get("q")
    if q:
        qs = qs.filter(Q(object_repr__icontains=q) | Q(model__icontains=q) | Q(action__icontains=q) | Q(user__username__icontains=q))
    rows = [[timezone.localtime(a.timestamp), a.user.username if a.user else "system", a.action, a.model, a.object_repr,
             a.note or "; ".join(f"{k}: {v[0]} -> {v[1]}" for k, v in list(a.changes.items())[:8] if isinstance(v, list))]
            for a in qs[:3000]]
    return dict(columns=["Time", "User", "Action", "Record type", "Record", "Changes / note"], rows=rows,
                notes="Audit log entries are immutable. Showing up to 3,000 rows.")
