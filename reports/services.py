"""Dashboard figures, alerts and report queries. Every number is computed from
posted ledger rows / documents - nothing here is stored or editable."""
import datetime
from collections import OrderedDict, defaultdict
from decimal import Decimal

from django.db.models import Count, F, Q, Sum
from django.urls import reverse
from django.utils import timezone

from core.models import Config, Department, DocStatus, Unit
from inventory.models import Location, StockMove, TxnType
from masters.models import Item, ItemType

ZERO = Decimal("0")
POSTED = DocStatus.POSTED
YARN = [ItemType.SINGLE_YARN, ItemType.DOUBLE_YARN]


def d0(v):
    return v or ZERO


def pct(a, b):
    return (Decimal(a) / Decimal(b) * 100).quantize(Decimal("0.01")) if b else ZERO


# ------------------------------------------------------------------ production & wastage
def production_qs(unit_ids, date_from, date_to, finished_only=True):
    from production.models import ProductionEntry
    qs = ProductionEntry.objects.filter(unit_id__in=unit_ids, status=POSTED, date__gte=date_from, date__lte=date_to)
    if finished_only:
        qs = qs.filter(output_item__item_type__in=YARN)
    return qs


def wastage_qs(unit_ids, date_from, date_to):
    from production.models import WastageEntry
    return WastageEntry.objects.filter(unit_id__in=unit_ids, status=POSTED, date__gte=date_from, date__lte=date_to)


def wastage_basis(unit_ids, date_from, date_to):
    """Denominator for wastage % according to the configured basis."""
    basis = Config.get("wastage_basis")
    if basis == "PRODUCTION":
        v = d0(production_qs(unit_ids, date_from, date_to).aggregate(s=Sum("production_kg"))["s"])
        return v, "yarn produced kg"
    # fibre consumed by production + fibre issued to production/mixing
    v = -d0(StockMove.objects.filter(unit_id__in=unit_ids, date__gte=date_from, date__lte=date_to,
                                     item__item_type=ItemType.FIBRE,
                                     txn_type__in=[TxnType.CONSUMPTION, TxnType.ISSUE, TxnType.RETURN])
            .aggregate(s=Sum("qty"))["s"])
    return v, "fibre input kg"


def wastage_by(unit_ids, date_from, date_to, group):
    base, label = wastage_basis(unit_ids, date_from, date_to)
    rows = (wastage_qs(unit_ids, date_from, date_to).values(group).annotate(kg=Sum("qty")).order_by("-kg"))
    out = []
    for r in rows:
        out.append({"key": r[group], "kg": r["kg"], "pct": pct(r["kg"], base)})
    return out, base, label


# ------------------------------------------------------------------ party custody
def party_custody(unit_ids, party_flag):
    qs = (StockMove.objects.filter(unit_id__in=unit_ids, location=Location.PARTY, **{f"party__{party_flag}": True})
          .values("party_id", "party__name", "item__item_type").annotate(kg=Sum("qty")).exclude(kg=0)
          .order_by("party__name"))
    return list(qs)


# ------------------------------------------------------------------ dashboard
def dashboard(unit_ids, today=None):
    from expenses.models import Expense
    from hr.models import Attendance, Employee
    from trade.models import GoodsReceipt, SalesInvoice
    from transfers.models import StockTransfer

    today = today or timezone.localdate()
    mstart = today.replace(day=1)
    d = {"today": today, "mstart": mstart}

    pt = production_qs(unit_ids, today, today)
    pm = production_qs(unit_ids, mstart, today)
    d["prod_today"] = d0(pt.aggregate(s=Sum("production_kg"))["s"])
    d["prod_mtd"] = d0(pm.aggregate(s=Sum("production_kg"))["s"])
    d["prod_by_count"] = list(pm.values("count__code").annotate(kg=Sum("production_kg"),
                                                               today=Sum("production_kg", filter=Q(date=today)))
                              .order_by("count__code"))
    d["prod_by_unit"] = list(pm.values("unit__code", "unit_id").annotate(kg=Sum("production_kg"),
                                                                       today=Sum("production_kg", filter=Q(date=today)))
                             .order_by("unit__code"))
    # 30 day trend
    start = today - datetime.timedelta(days=29)
    daily = dict(production_qs(unit_ids, start, today).values_list("date").annotate(s=Sum("production_kg")))
    d["trend"] = [{"date": (start + datetime.timedelta(days=i)).isoformat(),
                   "kg": float(daily.get(start + datetime.timedelta(days=i), 0) or 0)} for i in range(30)]

    def stock(types, loc=None):
        qs = StockMove.objects.filter(unit_id__in=unit_ids, item__item_type__in=types)
        if loc:
            qs = qs.filter(location__in=loc)
        return d0(qs.aggregate(s=Sum("qty"))["s"])
    own = [Location.STORE, Location.HOLD]
    d["stock"] = [
        ("Fibre", ItemType.FIBRE, stock([ItemType.FIBRE], own)),
        ("Single yarn", ItemType.SINGLE_YARN, stock([ItemType.SINGLE_YARN], own)),
        ("Double yarn", ItemType.DOUBLE_YARN, stock([ItemType.DOUBLE_YARN], own)),
        ("Packing material (nos/units)", ItemType.PACKING, stock([ItemType.PACKING], own)),
        ("Wastage stock", ItemType.WASTE, stock([ItemType.WASTE], own)),
    ]
    d["stock_hold"] = d0(StockMove.objects.filter(unit_id__in=unit_ids, location=Location.HOLD).exclude(
        item__item_type=ItemType.PACKING).aggregate(s=Sum("qty"))["s"])
    d["stock_party"] = d0(StockMove.objects.filter(unit_id__in=unit_ids, location=Location.PARTY).aggregate(s=Sum("qty"))["s"])
    d["stock_transit"] = d0(StockMove.objects.filter(unit_id__in=unit_ids, location=Location.TRANSIT).aggregate(s=Sum("qty"))["s"])

    inv = SalesInvoice.objects.filter(unit_id__in=unit_ids, status=POSTED, date=today)
    d["sales_today_count"] = inv.count()
    d["sales_today_value"] = sum((i.totals()["total"] for i in inv), ZERO)
    d["sales_today_kg"] = sum((i.totals()["qty"] for i in inv), ZERO)
    out_types = [TxnType.SALE, TxnType.DOUBLING_ISSUE, TxnType.CONVERSION_ISSUE, TxnType.TRANSFER_OUT]
    d["dispatch_today_kg"] = -d0(StockMove.objects.filter(unit_id__in=unit_ids, date=today, txn_type__in=out_types,
                                                          location=Location.STORE, is_reversal=False, qty__lt=0)
                                 .aggregate(s=Sum("qty"))["s"])
    in_types = [TxnType.PURCHASE, TxnType.DOUBLING_RECEIPT, TxnType.CONVERSION_RECEIPT, TxnType.TRANSFER_IN]
    d["receipt_today_kg"] = d0(StockMove.objects.filter(unit_id__in=unit_ids, date=today, txn_type__in=in_types,
                                                        location__in=own, is_reversal=False, qty__gt=0)
                               .exclude(item__item_type=ItemType.PACKING).aggregate(s=Sum("qty"))["s"])
    d["grn_today"] = GoodsReceipt.objects.filter(unit_id__in=unit_ids, status=POSTED, date=today).count()

    # Revenue = sales invoices less sales returns, from the posted party ledger (reversals net out).
    from trade.models import LedgerEntry
    from masters.models import Party
    fy_start = today.replace(month=4, day=1) if today.month >= 4 else today.replace(year=today.year - 1, month=4, day=1)
    sales_le = LedgerEntry.objects.filter(unit_id__in=unit_ids, entry_type__in=["SALES", "SALES_RETURN"], date__lte=today)

    def revenue(since):
        a = sales_le.filter(date__gte=since).aggregate(d=Sum("debit"), c=Sum("credit"))
        return d0(a["d"]) - d0(a["c"])
    d["revenue_mtd"] = revenue(mstart)
    d["revenue_fy"] = revenue(fy_start)
    d["revenue_today"] = revenue(today)

    # Outstanding receivables = sum of parties whose ledger balance is positive (they owe us).
    all_units = set(unit_ids) >= set(Unit.objects.values_list("id", flat=True))
    bal = defaultdict(lambda: ZERO)
    for r in (LedgerEntry.objects.filter(unit_id__in=unit_ids, date__lte=today).values("party_id")
              .annotate(d=Sum("debit"), c=Sum("credit"))):
        bal[r["party_id"]] += d0(r["d"]) - d0(r["c"])
    if all_units:
        for pid, ob in Party.objects.exclude(opening_balance=0).values_list("id", "opening_balance"):
            bal[pid] += ob
    owing = {pid: b for pid, b in bal.items() if b > 0}
    d["receivables"] = sum(owing.values(), ZERO)
    d["receivable_parties"] = len(owing)
    overdue = ZERO
    for pid, b in owing.items():   # receipts clear the oldest bills first, so what is unpaid is the latest
        not_due = d0(LedgerEntry.objects.filter(unit_id__in=unit_ids, party_id=pid, debit__gt=0, is_reversal=False,
                                                date__lte=today).exclude(due_date__lt=today)
                     .aggregate(s=Sum("debit"))["s"])
        overdue += b - min(b, not_due)
    d["receivables_overdue"] = overdue
    exp = Expense.objects.filter(unit_id__in=unit_ids, status=POSTED)
    d["exp_today"] = d0(exp.filter(date=today).aggregate(s=Sum("amount"))["s"])
    d["exp_mtd"] = d0(exp.filter(date__gte=mstart, date__lte=today).aggregate(s=Sum("amount"))["s"])

    w, base, label = wastage_by(unit_ids, mstart, today, "department__name")
    d["waste_by_dept"] = w
    d["waste_mtd"] = sum((r["kg"] for r in w), ZERO)
    d["waste_mtd_pct"] = pct(d["waste_mtd"], base)
    d["waste_basis_label"] = label
    d["waste_today"] = d0(wastage_qs(unit_ids, today, today).aggregate(s=Sum("qty"))["s"])
    tbase, _ = wastage_basis(unit_ids, today, today)
    d["waste_today_pct"] = pct(d["waste_today"], tbase)

    d["doubling_pending"] = party_custody(unit_ids, "is_doubler")
    d["conversion_pending"] = party_custody(unit_ids, "is_converter")

    emps = Employee.objects.filter(unit_id__in=unit_ids, status="ACTIVE")
    d["headcount"] = emps.count()
    att = Attendance.objects.filter(unit_id__in=unit_ids, date=today)
    d["present"] = att.filter(status__in=["P", "OD"]).count() + Decimal("0.5") * att.filter(status="HD").count()
    d["absent"] = att.filter(status="A").count()
    d["on_leave"] = att.filter(status="L").count()
    d["not_marked"] = d["headcount"] - att.filter(employee__status="ACTIVE").count()
    depts = emps.values("department__name", "department_id").annotate(n=Count("id")).order_by("department__name")
    present_by = dict(att.filter(status__in=["P", "OD", "HD"]).values_list("employee__department_id").annotate(n=Count("id")))
    d["dept_attendance"] = [{"dept": r["department__name"], "strength": r["n"], "present": present_by.get(r["department_id"], 0)}
                            for r in depts]

    tr = StockTransfer.objects.filter(Q(unit_id__in=unit_ids) | Q(to_unit_id__in=unit_ids), status=POSTED,
                                      transfer_state__in=["IN_TRANSIT", "DIFFERENCE"])
    d["transfers_open"] = tr.count()
    d["transfers_overdue"] = sum(1 for t in tr if t.ack_overdue)
    d["transfers_diff"] = tr.filter(transfer_state="DIFFERENCE").count()
    return d


# ------------------------------------------------------------------ alerts
def alerts(unit_ids, today=None):
    """Automated notifications - computed live. Each: (severity, area, message, url)."""
    from conversion.models import ConversionDispatch
    from expenses.models import Expense
    from hr.models import Attendance
    from jobwork.models import DoublingDispatch
    from maintenance.models import PMSchedule
    from production.models import ProductionEntry
    from transfers.models import StockTransfer

    today = today or timezone.localdate()
    out = []
    units = {u.pk: u for u in Unit.objects.filter(pk__in=unit_ids)}

    # low stock / reorder
    items = Item.objects.filter(active=True, reorder_level__gt=0)
    bal = defaultdict(lambda: ZERO)
    for r in (StockMove.objects.filter(unit_id__in=unit_ids, item__in=items, location=Location.STORE)
              .values("unit_id", "item_id").annotate(s=Sum("qty"))):
        bal[(r["unit_id"], r["item_id"])] = r["s"]
    for it in items:
        for uid in unit_ids:
            q = bal[(uid, it.pk)]
            if q <= it.reorder_level:
                out.append(("warning", "Low stock", f"{units[uid].code}: {it.name} at {q.normalize():,f} {it.uom} (reorder level {it.reorder_level.normalize():,f})",
                            reverse("stock_ledger") + f"?item={it.pk}&unit={uid}"))

    # doubling overdue / unreconciled
    unrec_days = int(Config.get_decimal("doubling_unreconciled_days"))
    for d in DoublingDispatch.objects.filter(unit_id__in=unit_ids, status=POSTED).select_related("party"):
        r = d.reconciliation()
        if r["pending"] <= 0:
            continue
        if r["overdue"]:
            late = (today - d.expected_return_date).days
            sev = "critical" if late > unrec_days else "serious"
            out.append((sev, "Doubling overdue", f"{d.doc_no} {d.party}: {r['pending']} kg pending, {late} days past expected return",
                        d.get_absolute_url()))
        elif r["age_days"] > unrec_days:
            out.append(("warning", "Doubling unreconciled", f"{d.doc_no} {d.party}: {r['pending']} kg not reconciled after {r['age_days']} days",
                        d.get_absolute_url()))

    # conversion tolerance
    for c in ConversionDispatch.objects.filter(unit_id__in=unit_ids, status=POSTED).select_related("party"):
        b = c.balance()
        if b["out_of_tolerance"]:
            out.append(("critical", "Conversion balance", f"{c.doc_no} {c.party}: {b['pending']} kg ({b['pending_pct']}%) unexplained - outside tolerance",
                        c.get_absolute_url()))
        elif b["overdue"]:
            out.append(("serious", "Conversion overdue", f"{c.doc_no} {c.party}: {b['pending']} kg pending past expected return",
                        c.get_absolute_url()))

    # transfers not acknowledged / differences
    for t in StockTransfer.objects.filter(Q(unit_id__in=unit_ids) | Q(to_unit_id__in=unit_ids), status=POSTED,
                                          transfer_state__in=["IN_TRANSIT", "DIFFERENCE"]).select_related("unit", "to_unit"):
        if t.transfer_state == "DIFFERENCE":
            out.append(("serious", "Transfer difference", f"{t.doc_no} {t.unit.code}->{t.to_unit.code}: shortage/excess awaiting resolution",
                        t.get_absolute_url()))
        elif t.ack_overdue:
            out.append(("serious", "Transfer not acknowledged", f"{t.doc_no} {t.unit.code}->{t.to_unit.code} in transit {t.hours_in_transit} h",
                        t.get_absolute_url()))

    # wastage beyond threshold (last 7 days, by department)
    wk = today - datetime.timedelta(days=6)
    rows, base, label = wastage_by(unit_ids, wk, today, "department_id")
    depts = {d.pk: d for d in Department.objects.all()}
    for r in rows:
        dep = depts.get(r["key"])
        if dep and dep.wastage_threshold_pct is not None and r["pct"] > dep.wastage_threshold_pct:
            out.append(("serious", "Wastage above threshold", f"{dep.name}: {r['pct']}% of {label} in last 7 days (limit {dep.wastage_threshold_pct}%)",
                        reverse("report", args=["wastage"]) + f"?date_from={wk}&date_to={today}&group=department"))

    # production deviation (yesterday & today)
    dev = Config.get_decimal("production_deviation_pct")
    for p in ProductionEntry.objects.filter(unit_id__in=unit_ids, status=POSTED, date__gte=today - datetime.timedelta(days=1),
                                            machine__target_kg_per_shift__gt=0).select_related("machine"):
        t = p.machine.target_kg_per_shift
        if p.production_kg < t * (100 - dev) / 100:
            out.append(("warning", "Production deviation", f"{p.doc_no} {p.machine.code} shift {p.shift_id}: {p.production_kg} kg vs target {t}",
                        p.get_absolute_url()))

    # expenses awaiting approval
    pend = Expense.objects.filter(unit_id__in=unit_ids, status=DocStatus.SUBMITTED)
    if pend.exists():
        out.append(("warning", "Expense approval", f"{pend.count()} expense(s) awaiting approval, Rs {d0(pend.aggregate(s=Sum('amount'))['s'])}",
                    reverse("doc_list", args=["expense"]) + "?status=SUBMITTED"))

    # other documents awaiting approval
    from core.registry import DOCS, build
    build()
    for key, dt in DOCS.items():
        if key == "expense":
            continue
        n = dt.model.objects.filter(dt.model.unit_scope_q(unit_ids), status=DocStatus.SUBMITTED).count()
        if n:
            out.append(("warning", "Awaiting approval", f"{n} {dt.plural.lower()} awaiting approval",
                        reverse("doc_list", args=[key]) + "?status=SUBMITTED"))

    # attendance exceptions
    att = Attendance.objects.filter(unit_id__in=unit_ids, date__gte=today - datetime.timedelta(days=1))
    missing = [a for a in att.filter(status__in=["P", "HD"]) if a.missing_punch]
    if missing:
        out.append(("warning", "Missing punches", f"{len(missing)} attendance record(s) with a missing in/out punch",
                    reverse("attendance_exceptions")))
    unapproved = Attendance.objects.filter(unit_id__in=unit_ids, approved=False, date__lt=today).count()
    if unapproved:
        out.append(("warning", "Attendance approval", f"{unapproved} attendance record(s) from earlier days not yet approved",
                    reverse("rec_list", args=["attendance"]) + "?approved=0"))

    # preventive maintenance overdue
    for s in PMSchedule.objects.filter(machine__unit_id__in=unit_ids, active=True).select_related("machine"):
        if s.overdue:
            out.append(("warning", "PM overdue", f"{s.machine}: {s.task} due {s.next_due}", reverse("rec_detail", args=["pm", s.pk])))

    order = {"critical": 0, "serious": 1, "warning": 2}
    out.sort(key=lambda a: order.get(a[0], 3))
    return out
