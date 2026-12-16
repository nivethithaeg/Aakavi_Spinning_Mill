import csv
import datetime
import io
import json
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Sum
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from core.exports import export
from core.models import Config, Department, Store, Unit, has_perm, user_unit_ids
from core.views import need, scope_ids
from inventory.models import Location, StockMove
from masters.models import Item, ItemType, Machine, Party, Shift, YarnCount

from . import services
from .reports import EXP_GROUPS, PROD_GROUPS, REPORTS, WASTE_GROUPS, P


# ------------------------------------------------------------------ dashboard
def dashboard(request):
    need(request, "dashboard")
    ids = scope_ids(request)
    d = services.dashboard(ids)
    d["can_finance"] = has_perm(request.user, "expenses") or has_perm(request.user, "finance_reports")
    d["trend_json"] = json.dumps(d["trend"])
    return render(request, "reports/dashboard.html", d)


def alerts_menu(request):
    """Bell-icon dropdown contents, fetched in the background by every page."""
    if not has_perm(request.user, "dashboard"):
        return render(request, "reports/_alerts_menu.html", {"alerts": []})
    return render(request, "reports/_alerts_menu.html", {"alerts": services.alerts(scope_ids(request))})


def alerts_view(request):
    need(request, "dashboard")
    return render(request, "reports/alerts.html", {"alerts": services.alerts(scope_ids(request))})


def owner_report(request):
    need(request, "reports")
    ids = scope_ids(request)
    d = services.dashboard(ids)
    d["alerts"] = services.alerts(ids)
    d["units"] = []
    for u in Unit.objects.filter(pk__in=ids):
        ud = services.dashboard([u.pk])
        d["units"].append((u, ud))
    d["generated"] = timezone.localtime()
    return render(request, "reports/owner_report.html", d)


# ------------------------------------------------------------------ report framework
def report_index(request):
    need(request, "reports")
    groups = {}
    for r in REPORTS.values():
        if has_perm(request.user, r["module"]):
            groups.setdefault(r["group"], []).append(r)
    return render(request, "reports/index.html", {"groups": groups})


def _filter_widgets(r, p):
    g = p.g
    W = []

    def sel(name, label, opts, multiple=False):
        W.append(dict(name=name, label=label, type="multiselect" if multiple else "select", options=opts,
                      value=g.getlist(name) if multiple else g.get(name, "")))

    for f in r["filters"]:
        if f == "date_range":
            W.append(dict(name="date_from", label="From", type="date", value=p.date_from.isoformat()))
            W.append(dict(name="date_to", label="To", type="date", value=p.date_to.isoformat()))
        elif f == "as_of":
            W.append(dict(name="as_of", label="As on", type="date", value=p.as_of.isoformat()))
        elif f == "month":
            W.append(dict(name="month", label="Month", type="month", value=p.month))
        elif f == "item_type":
            sel("item_type", "Item type", ItemType.choices)
        elif f == "item":
            sel("item", "Item", [(i.pk, i.name) for i in Item.objects.filter(active=True)])
        elif f == "count":
            sel("count", "Count", [(c.pk, c.code) for c in YarnCount.objects.filter(active=True)])
        elif f == "party":
            sel("party", "Party", [(x.pk, x.name) for x in Party.objects.filter(active=True)])
        elif f == "department":
            sel("department", "Department", [(x.pk, x.name) for x in Department.objects.filter(active=True)])
        elif f == "machine":
            sel("machine", "Machine", [(x.pk, str(x)) for x in Machine.objects.filter(unit_id__in=p.unit_ids, active=True)])
        elif f == "location":
            sel("location", "Location", Location.choices)
        elif f == "lot":
            W.append(dict(name="lot", label="Lot", type="text", value=p.lot))
        elif f == "group_lot":
            sel("group", "Detail", [("lot", "Lot-wise")])
        elif f == "group_prod":
            sel("group", "Group by", list(PROD_GROUPS.items()), multiple=True)
        elif f == "group_waste":
            sel("group", "Group by", list(WASTE_GROUPS.items()), multiple=True)
        elif f == "group_exp":
            sel("group", "Group by", list(EXP_GROUPS.items()), multiple=True)
        elif f == "include_wip":
            sel("include_wip", "Stages", [("1", "Include WIP stages")])
        elif f == "by_lot":
            sel("by_lot", "View", [("1", "By production lot")])
        elif f == "open_only":
            sel("open_only", "Show", [("1", "Open (pending) only")])
        elif f == "state":
            sel("state", "State", [("IN_TRANSIT", "In transit"), ("DIFFERENCE", "Difference open"), ("CLOSED", "Closed")])
        elif f == "mode":
            sel("mode", "Mode", [("CASH", "Cash"), ("BANK", "Bank"), ("CHEQUE", "Cheque"), ("UPI", "UPI")])
        elif f == "party_role":
            sel("party_role", "Party type", [("is_customer", "Customers"), ("is_supplier", "Suppliers"),
                                             ("is_doubler", "Doubling job workers"), ("is_converter", "Conversion units")])
        elif f == "search":
            W.append(dict(name="q", label="Search", type="text", value=g.get("q", "")))
    return W


# Old report addresses that were split or renamed -> where they live now.
REPORT_ALIASES = {"outstanding": "receivables"}


def report_view(request, key):
    if key in REPORT_ALIASES:
        g = request.GET.copy()
        target = REPORT_ALIASES[key]
        if key == "outstanding" and g.get("party_role") == "is_supplier":
            target = "payables"
        url = reverse("report", args=[target])
        return redirect(f"{url}?{g.urlencode()}" if g else url)
    r = REPORTS.get(key)
    if not r:
        raise Http404
    need(request, r["module"])
    ids = scope_ids(request)
    if request.GET.get("unit"):
        try:
            uid = int(request.GET["unit"])
            if uid in ids:
                ids = [uid]
        except ValueError:
            pass
    p = P(request, ids)
    data = r["fn"](p)
    title = r["title"] + (f" - {data['title_suffix']}" if data.get("title_suffix") else "")
    units = ", ".join(Unit.objects.filter(pk__in=ids).values_list("code", flat=True))
    subtitle = f"Units: {units}"
    fmt = request.GET.get("export")
    if fmt:
        rows = list(data["rows"]) + ([data["totals"]] if data.get("totals") else [])
        return export(fmt, title, data["columns"], rows, subtitle)
    cols = data["columns"]
    head_top, head_sub = [], []
    i = 0
    for label, span in data.get("header_groups") or [(None, len(cols))]:
        if label is None:      # plain columns: one header cell spanning both header rows
            head_top += [(c, 1, 2 if data.get("header_groups") else 1) for c in cols[i:i + span]]
        else:                  # grouped columns: group label on top, column names underneath
            head_top.append((label, span, 1))
            head_sub += cols[i:i + span]
        i += span
    links, link_col = data.get("links"), data.get("link_col", 0)
    cell_links, classes = data.get("cell_links"), data.get("row_classes")
    table_rows = []
    for n, row in enumerate(data["rows"]):
        urls = dict(cell_links[n]) if cell_links else {}
        if links and links[n]:
            urls.setdefault(link_col, links[n])
        table_rows.append((classes[n] if classes else "", [(v, urls.get(k, "")) for k, v in enumerate(row)]))
    return render(request, "reports/report.html", {
        "r": r, "title": title, "data": data, "filters": _filter_widgets(r, p), "subtitle": subtitle,
        "head_top": head_top, "head_sub": head_sub, "table_rows": table_rows,
        "chart_json": json.dumps(data["chart"]) if data.get("chart") else None,
    })


def stock_ledger(request):
    need(request, "inventory")
    g = request.GET
    ids = scope_ids(request)
    if g.get("unit") and g["unit"].isdigit() and int(g["unit"]) in user_unit_ids(request.user):
        ids = [int(g["unit"])]
    qs = StockMove.objects.filter(unit_id__in=ids).select_related("unit", "item", "count", "party", "item__uom")
    for f in ("item", "count", "party"):
        if g.get(f):
            qs = qs.filter(**{f"{f}_id": g[f]})
    if g.get("item_type"):
        qs = qs.filter(item__item_type=g["item_type"])
    if g.get("location"):
        qs = qs.filter(location=g["location"])
    if g.get("lot"):
        qs = qs.filter(lot=g["lot"])
    if g.get("txn_type"):
        qs = qs.filter(txn_type=g["txn_type"])
    if g.get("doc_no"):
        qs = qs.filter(doc_no__icontains=g["doc_no"])
    opening = None
    if g.get("date_from"):
        opening = qs.filter(date__lt=g["date_from"]).aggregate(s=Sum("qty"))["s"] or Decimal("0")
        qs = qs.filter(date__gte=g["date_from"])
    if g.get("date_to"):
        qs = qs.filter(date__lte=g["date_to"])
    qs = qs.order_by("date", "id")
    show_running = bool(g.get("item"))
    rows = []
    running = opening or Decimal("0")
    data = list(qs[:5000])
    for m in data:
        running += m.qty
        rows.append((m, running if show_running else None))
    if g.get("export"):
        return export(g["export"], "Stock ledger", ["Date", "Unit", "Doc", "Type", "Item", "Count", "Lot", "Location", "Party",
                                                     "Qty", "Packages", "Running"],
                      [[m.date, m.unit.code, m.doc_no, m.get_txn_type_display(), m.item.name, m.count.code if m.count else "",
                        m.lot, m.get_location_display(), m.party.name if m.party else "", m.qty, m.packages, r or ""] for m, r in rows])
    from inventory.models import TxnType
    return render(request, "reports/stock_ledger.html", {
        "rows": rows, "opening": opening, "show_running": show_running, "g": g, "truncated": len(data) >= 5000,
        "items": Item.objects.filter(active=True), "counts": YarnCount.objects.all(), "parties": Party.objects.all(),
        "locations": Location.choices, "types": ItemType.choices, "txn_types": TxnType.choices,
        "units": Unit.objects.filter(pk__in=user_unit_ids(request.user)),
        "total": sum((m.qty for m, _ in rows), Decimal("0")),
    })


# ------------------------------------------------------------------ attendance
def attendance_entry(request):
    """Department-wise daily attendance grid (manual entry / correction)."""
    from hr.models import Attendance, Employee
    need(request, "attendance", "edit")
    ids = scope_ids(request)
    g = request.GET if request.method == "GET" else request.POST
    day = datetime.date.fromisoformat(g.get("date")) if g.get("date") else timezone.localdate()
    dept = g.get("department") or ""
    unit = g.get("unit") or (str(ids[0]) if len(ids) == 1 else "")
    emps = Employee.objects.filter(unit_id__in=ids, status__in=["ACTIVE", "INACTIVE"], joining_date__lte=day).select_related("shift")
    emps = emps.exclude(last_working_day__lt=day)
    if dept:
        emps = emps.filter(department_id=dept)
    if unit:
        emps = emps.filter(unit_id=unit)
    emps = list(emps.order_by("department__name", "code"))
    existing = {a.employee_id: a for a in Attendance.objects.filter(employee__in=emps, date=day)}
    can_approve = has_perm(request.user, "attendance", "approve")
    grace = int(Config.get_decimal("late_grace_minutes"))
    if request.method == "POST":
        saved = skipped = 0
        with transaction.atomic():
            for e in emps:
                st = request.POST.get(f"st_{e.pk}")
                if not st:
                    continue
                a = existing.get(e.pk) or Attendance(employee=e, date=day, entered_by=request.user, shift=e.shift)
                if a.pk and a.approved and not can_approve:
                    skipped += 1
                    continue
                a.status = st
                a.in_time = request.POST.get(f"in_{e.pk}") or None
                a.out_time = request.POST.get(f"out_{e.pk}") or None
                a.remarks = request.POST.get(f"rm_{e.pk}", "")[:150]
                if a.in_time:
                    a.in_time = datetime.time.fromisoformat(a.in_time)
                if a.out_time:
                    a.out_time = datetime.time.fromisoformat(a.out_time)
                if st in ("P", "HD") and a.in_time and a.out_time:
                    keep = st
                    a.compute_from_punches(grace)
                    if keep == "HD":
                        a.status = "HD"
                ot = request.POST.get(f"ot_{e.pk}")
                if ot not in (None, ""):
                    try:
                        a.ot_hours = Decimal(ot)
                    except InvalidOperation:
                        pass
                if request.POST.get("approve") and can_approve:
                    a.approved, a.approved_by = True, request.user
                a.source = a.source or "MANUAL"
                try:
                    a.full_clean(exclude=["unit", "entered_by"])
                except ValidationError as ex:
                    messages.error(request, f"{e}: {' '.join(ex.messages)}")
                    continue
                a.save()
                saved += 1
        messages.success(request, f"{saved} attendance record(s) saved" + (f"; {skipped} approved record(s) not changed." if skipped else "."))
        return redirect(f"{reverse('attendance_entry')}?date={day}&department={dept}&unit={unit}")
    rows = [(e, existing.get(e.pk)) for e in emps]
    from hr.models import Attendance as A
    return render(request, "hr/attendance_entry.html", {
        "rows": rows, "day": day, "dept": dept, "unit": unit, "departments": Department.objects.filter(active=True),
        "units": Unit.objects.filter(pk__in=ids), "statuses": A.STATUS_CHOICES, "can_approve": can_approve,
    })


def biometric_import(request):
    """Import punches exported from the biometric device: device_id,date,in_time,out_time."""
    from hr.models import Attendance, Employee
    need(request, "attendance", "edit")
    result = None
    if request.method == "POST" and request.FILES.get("file"):
        grace = int(Config.get_decimal("late_grace_minutes"))
        text = request.FILES["file"].read().decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text))
        ok, errors = 0, []
        ids = user_unit_ids(request.user)
        with transaction.atomic():
            for i, row in enumerate(reader, start=2):
                try:
                    dev = (row.get("device_id") or "").strip()
                    e = Employee.objects.filter(device_id=dev, unit_id__in=ids).first()
                    if not e:
                        errors.append(f"Line {i}: unknown device id {dev}")
                        continue
                    day = datetime.date.fromisoformat(row["date"].strip())
                    a = Attendance.objects.filter(employee=e, date=day).first() or Attendance(employee=e, date=day, entered_by=request.user)
                    if a.pk and a.approved:
                        errors.append(f"Line {i}: {e} {day} already approved - not overwritten")
                        continue
                    a.in_time = datetime.time.fromisoformat(row["in_time"].strip()) if row.get("in_time", "").strip() else None
                    a.out_time = datetime.time.fromisoformat(row["out_time"].strip()) if row.get("out_time", "").strip() else None
                    a.shift = a.shift or e.shift
                    a.source = "BIOMETRIC"
                    a.status = "P" if a.in_time else "A"
                    a.compute_from_punches(grace)
                    a.full_clean(exclude=["unit", "entered_by"])
                    a.save()
                    ok += 1
                except (ValueError, KeyError, ValidationError) as ex:
                    errors.append(f"Line {i}: {ex}")
        result = {"ok": ok, "errors": errors}
        messages.success(request, f"{ok} punch record(s) imported.")
    return render(request, "hr/biometric_import.html", {"result": result})


def attendance_exceptions(request):
    from hr.models import Attendance
    need(request, "attendance")
    ids = scope_ids(request)
    since = timezone.localdate() - datetime.timedelta(days=int(request.GET.get("days", 7)))
    qs = Attendance.objects.filter(unit_id__in=ids, date__gte=since).select_related("employee", "employee__department")
    rows = [a for a in qs if a.missing_punch or a.late_minutes or a.early_exit_minutes or not a.approved]
    return render(request, "hr/exceptions.html", {"rows": rows, "since": since})


# ------------------------------------------------------------------ data import
IMPORTS = {
    "items": ("Items", ["code", "name", "item_type", "uom", "package_uom", "kg_per_package", "hsn", "gst_rate", "reorder_level"]),
    "counts": ("Yarn counts", ["code", "ne", "ply", "construction"]),
    "parties": ("Parties", ["code", "name", "is_supplier", "is_customer", "is_doubler", "is_converter", "is_transporter",
                            "gstin", "address", "phone", "credit_days", "default_job_rate", "opening_balance"]),
    "machines": ("Machines", ["unit_code", "department_code", "code", "name", "spindles", "target_kg_per_shift"]),
    "employees": ("Employees", ["code", "name", "joining_date", "unit_code", "department_code", "designation", "shift_code",
                                "employment_type", "device_id", "phone", "wage_basis", "basic", "daily_rate"]),
    "opening": ("Opening stock (creates a draft per unit)", ["unit_code", "item_code", "count", "lot", "qty", "packages"]),
}


def _b(v):
    return str(v).strip().lower() in ("1", "y", "yes", "true")


def data_import(request):
    need(request, "masters", "approve")
    if request.GET.get("template") in IMPORTS:
        k = request.GET["template"]
        resp = HttpResponse(content_type="text/csv")
        resp["Content-Disposition"] = f'attachment; filename="{k}_template.csv"'
        csv.writer(resp).writerow(IMPORTS[k][1])
        return resp
    result = None
    if request.method == "POST" and request.FILES.get("file"):
        kind = request.POST.get("kind")
        text = request.FILES["file"].read().decode("utf-8-sig")
        rows = list(csv.DictReader(io.StringIO(text)))
        errors, ok = [], 0
        from hr.models import Employee
        from inventory.models import OpeningStock, OpeningStockLine
        from masters.models import UOM
        from core.models import Unit as U
        try:
            with transaction.atomic():
                drafts = {}
                for i, r in enumerate(rows, start=2):
                    r = {k: (v or "").strip() for k, v in r.items() if k}
                    try:
                        if kind == "items":
                            uom, _ = UOM.objects.get_or_create(code=r["uom"], defaults={"name": r["uom"]})
                            Item.objects.update_or_create(code=r["code"], defaults=dict(
                                name=r["name"], item_type=r["item_type"], uom=uom, package_uom=r.get("package_uom", ""),
                                kg_per_package=r.get("kg_per_package") or None, hsn=r.get("hsn", ""),
                                gst_rate=r.get("gst_rate") or 0, reorder_level=r.get("reorder_level") or 0))
                        elif kind == "counts":
                            YarnCount.objects.update_or_create(code=r["code"], defaults=dict(
                                ne=r.get("ne") or None, ply=r.get("ply") or 1, construction=r.get("construction", "")))
                        elif kind == "parties":
                            Party.objects.update_or_create(code=r["code"], defaults=dict(
                                name=r["name"], is_supplier=_b(r.get("is_supplier")), is_customer=_b(r.get("is_customer")),
                                is_doubler=_b(r.get("is_doubler")), is_converter=_b(r.get("is_converter")),
                                is_transporter=_b(r.get("is_transporter")), gstin=r.get("gstin", ""), address=r.get("address", ""),
                                phone=r.get("phone", ""), credit_days=r.get("credit_days") or 30,
                                default_job_rate=r.get("default_job_rate") or 0, opening_balance=r.get("opening_balance") or 0))
                        elif kind == "machines":
                            Machine.objects.update_or_create(unit=U.objects.get(code=r["unit_code"]), code=r["code"], defaults=dict(
                                department=Department.objects.get(code=r["department_code"]), name=r["name"],
                                spindles=r.get("spindles") or None, target_kg_per_shift=r.get("target_kg_per_shift") or None))
                        elif kind == "employees":
                            Employee.objects.update_or_create(code=r["code"], defaults=dict(
                                name=r["name"], joining_date=datetime.date.fromisoformat(r["joining_date"]),
                                unit=U.objects.get(code=r["unit_code"]), department=Department.objects.get(code=r["department_code"]),
                                designation=r.get("designation") or "Worker",
                                shift=Shift.objects.filter(code=r.get("shift_code")).first(),
                                employment_type=r.get("employment_type") or "PERMANENT", device_id=r.get("device_id", ""),
                                phone=r.get("phone", ""), wage_basis=r.get("wage_basis") or "MONTHLY",
                                basic=r.get("basic") or 0, daily_rate=r.get("daily_rate") or 0))
                        elif kind == "opening":
                            u = U.objects.get(code=r["unit_code"])
                            if u.pk not in user_unit_ids(request.user):
                                raise PermissionDenied(f"No access to unit {u.code}")
                            doc = drafts.get(u.pk)
                            if not doc:
                                doc = OpeningStock.objects.create(unit=u, created_by=request.user, remarks="Imported opening balance")
                                drafts[u.pk] = doc
                            OpeningStockLine.objects.create(doc=doc, item=Item.objects.get(code=r["item_code"]),
                                                            count=YarnCount.objects.filter(code=r.get("count")).first(),
                                                            lot=r.get("lot", ""), qty=Decimal(r["qty"]), packages=int(r.get("packages") or 0))
                        else:
                            raise Http404
                        ok += 1
                    except Exception as ex:  # collect every row error, then roll back
                        errors.append(f"Line {i}: {ex}")
                if errors:
                    raise ValidationError("rollback")
        except ValidationError:
            ok = 0
        result = {"ok": ok, "errors": errors, "kind": kind}
        if not errors:
            messages.success(request, f"{ok} row(s) imported.")
        else:
            messages.error(request, "Nothing was imported - fix the errors below and upload again.")
    return render(request, "reports/import.html", {"imports": list(IMPORTS.items()), "result": result})
