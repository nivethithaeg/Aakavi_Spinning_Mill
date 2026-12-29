"""Group dashboard. Yarn production is the Autoconer Kgs of the Production entries. KPI tiles, production trend and unit split, stock in groups, unit-wise chart and table, alerts and latest entries; cards whose page is not built yet show a dash."""
import datetime
from decimal import Decimal

from django.db.models import Count, Max, Q, Sum
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date

from conversion.models import ConversionRecord
from doubling.models import DoublingRecord
from doubling.views import unit_no
from expenses.models import Expense
from expenses.settlement import RECEIPT, balances
from purchase.models import PurchaseOrder
from sales.models import SalesRecord
from spinning.models import ProductionEntry

from .cached import cached
from .context_processors import menu_link
from .exports import export
from .inventory import stock_now, total, yarn_total
from .models import DocStatus, Unit, has_perm
from .views import scope_ids

ZERO = Decimal("0")


def figures(d):
    """The cards and the chart as rows, for the downloads."""
    rows = [["Total yarn production (kg)", d["production"]["total"]], ["Production entered up to", d["production"]["upto"]]]
    on = d["period"]
    rows += [[f"Yarn production {on} {label} (kg)", "Not entered" if kgs is None else kgs] for label, kgs in d["production"]["units"]]
    rows += [[f"Yarn production {on} total (kg)", d["production"]["day"]], [f"Yarn production {d['on']} (kg)", d["production"]["today"]], ["Yarn production month to date (kg)", d["production"]["month"]],
            ["Spinning month to date (kg)", d["production"]["spun"]]]
    for label, _, value, bags in d.get("stock", []):
        rows.append([f"Closing {label}", "-" if value is None else value])
        if bags is not None:
            rows.append([f"Closing {label} (bags)", bags])
    rows += [[f"With {label} parties (kg)", kgs] for label, _, kgs in d["party_stock"]]
    on = d["on"]
    for key, items in (("sales", (("today", f"Sales {on} (Rs)"), ("count", f"Invoices {on}"), ("kgs", f"Sales {on} (kg)"),
                                  ("month", "Revenue month to date (Rs)"), ("year", "Revenue financial year to date (Rs)"))),
                       ("expenses", (("today", f"Expenses {on} (Rs)"), ("month", "Expenses month to date (Rs)"))),
                       ("receivable", (("total", "Outstanding receivables (Rs)"),))):
        if key in d:
            rows += [[label, d[key][name] or 0] for name, label in items]
    rows += [[f"{c['title']} {label} ({c['unit']})", value] for c in d["unit_charts"] for label, value in c["points"]]
    return rows + [[f"Yarn production {day} (kg)", kgs] for day, kgs in d["trend"]]


def unit_charts(user, ids, month, today, production_url):
    """Production, purchase and sales of each unit from `month` to `today` (this month, or the dates picked), one bar
    chart each."""
    units = list(Unit.objects.filter(pk__in=ids, active=True).order_by("code").values_list("code", flat=True))
    charts = []
    for key, title, unit, model, field, url in (
            ("production", "Production", "kg", ProductionEntry, "autoconer_kgs", production_url),
            ("purchase", "Purchase", "Rs", PurchaseOrder, "total_payment", reverse("purchase_list")),
            ("sales", "Sales", "Rs", SalesRecord, "total_amount", reverse("sales_list"))):
        if key != "production" and not has_perm(user, key):     # production is on the dashboard for everyone
            continue
        sums = dict(model.objects.filter(date__gte=month, date__lte=today).order_by().values_list("unit_id").annotate(Sum(field)))
        points = [[f"Unit {unit_no(u)}", float(sums.get(u, 0))] for u in units]
        if sums.get(None):      # sales entered before they had a unit
            points.append(["No unit", float(sums[None])])
        charts.append({"key": key, "title": title, "unit": unit, "url": url, "points": points})
    return charts


def dashboard(request):
    user = request.user
    if not has_perm(user, "dashboard"):
        return redirect("sales_list") if has_perm(user, "sales") else render(request, "sales/no_access.html")
    g = {name: request.GET.get(name, "") for name in ("date_from", "date_to", "day")}
    ids = scope_ids(request)
    d = cached("dashboard", (user.pk, sorted(ids), g), lambda: worked_out(user, ids, g))
    if request.GET.get("export"):
        start, today = d["start"], d["today"]
        return export(request.GET["export"], "Dashboard", ["Item", "Figure"], figures(d), f"{start:%d-%m-%Y} to {today:%d-%m-%Y}" if d["span"] else f"As on {today:%d-%m-%Y}")
    return render(request, "reports/dashboard.html", d)


def worked_out(user, ids, g):
    """Everything the dashboard shows. `g`: the dates picked."""
    # From / To picked on the dashboard: production, sales and expenses of those dates; stock, receivables and the month
    # and financial year figures as on the To date; the charts over the dates when they are more than one day. Without
    # dates: today, and the production box shows yesterday (a day's entry is made the next morning). ?day= is one date.
    real_today = timezone.localdate()

    def picked(name):
        try:
            day = parse_date(g.get(name, ""))
        except ValueError:
            day = None
        return min(day, real_today) if day else None

    start, chosen = picked("date_from") or picked("day"), picked("date_to") or picked("day")
    if start and not chosen:
        chosen = real_today
    start = start or chosen
    if start and start > chosen:
        start, chosen = chosen, start
    today = chosen or real_today
    span = bool(chosen) and start < chosen          # more than one day picked
    month = today.replace(day=1)
    year = today.replace(year=today.year - (today.month < 4), month=4, day=1)      # financial year from 1 April
    d = {"today": today, "real_today": real_today, "chosen": chosen, "start": start, "span": span, "mstart": month,
         "on": f"{start:%d-%m-%Y} to {today:%d-%m-%Y}" if span else "today" if today == real_today else f"on {today:%d-%m-%Y}",
         "production_url": menu_link(user, "Production", "Production entries"),
         "trend_start": start if span else today - datetime.timedelta(days=29),
         "party_stock": [(module, f"{module}_list", model.objects.filter(unit__pk__in=ids, date__lte=today).aggregate(s=Sum("pending_kgs"))["s"] or ZERO)
                         for module, model in (("doubling", DoublingRecord), ("conversion", ConversionRecord)) if has_perm(user, module)]}
    if has_perm(user, "inventory"):
        stock, url = stock_now(ids, today), menu_link(user, "Inventory", "Inventory stock")
        bale_bags = PurchaseOrder.objects.filter(category="Material payable", unit__pk__in=ids, unit__active=True,
                                                 date__lte=today).aggregate(s=Sum("bag"))["s"] or 0
        bale_bags -= ConversionRecord.objects.filter(unit__pk__in=ids, unit__active=True, date__lte=today).aggregate(s=Sum("bales"))["s"] or 0
        yarn = {"yarn": yarn_total(stock, "yarn"), "double": yarn_total(stock, "double")}
        d["stock"] = [(label, url, *(yarn[name] if name in yarn else (total(stock, name), bale_bags if name == "bale" else None)))
                      for label, name in (
            ("bale stock", "bale"), ("single yarn", "yarn"), ("double yarn", "double"),
            ("cone stock", "Cone"), ("cone cover stock", "Cone Cover"), ("sack stock", "Sack"),
            ("production wastage (kg)", "wastage_production"), ("doubling wastage (kg)", "wastage_doubling"),
            ("conversion wastage (kg)", "wastage_conversion"))]
    made, made_unit = {}, {}        # of each day, and the yarn of each unit on each day
    for r in ProductionEntry.objects.filter(unit__pk__in=ids, date__gte=min(month, d["trend_start"]), date__lte=today) \
            .order_by().values("date", "unit_id").annotate(yarn=Sum("autoconer_kgs"), spun=Sum("spinning_kgs")):
        whole = made.setdefault(r["date"], {"yarn": ZERO, "spun": ZERO})
        whole["yarn"] += r["yarn"]
        whole["spun"] += r["spun"]
        made_unit[r["unit_id"], r["date"]] = r["yarn"]
    d["production"] = {"today": made[today]["yarn"] if today in made else ZERO,
                       "month": sum((r["yarn"] for day, r in made.items() if day >= month), ZERO),
                       "spun": sum((r["spun"] for day, r in made.items() if day >= month), ZERO)}
    entries = ProductionEntry.objects.filter(unit__pk__in=ids, date__lte=today).order_by()
    d["production"].update(entries.aggregate(total=Sum("autoconer_kgs"), upto=Max("date")))
    # Production by unit of the dates picked, or of yesterday
    day = chosen or real_today - datetime.timedelta(days=1)
    first = start or day
    on_day = dict(entries.filter(date__gte=first, date__lte=day).values_list("unit_id").annotate(Sum("autoconer_kgs")))     # None: not entered yet
    d["day"], d["first"], d["yesterday"] = day, first, real_today - datetime.timedelta(days=1)
    d["period"] = f"{first:%d-%m-%Y} to {day:%d-%m-%Y}" if first < day else f"{day:%d-%m-%Y}"
    codes = list(Unit.objects.filter(pk__in=ids, active=True).order_by("code").values_list("code", flat=True))
    d["production"]["units"] = [(f"Unit {unit_no(u)}", on_day.get(u)) for u in codes]
    d["production"]["day"] = sum((kgs for _, kgs in d["production"]["units"] if kgs is not None), ZERO)
    days = [d["trend_start"] + datetime.timedelta(days=i) for i in range((today - d["trend_start"]).days + 1)]
    d["trend"] = [[f"{day:%d/%m}", float(made[day]["yarn"]) if day in made else 0] for day in days]
    # the graph: all units and each unit; None on a day without an entry, so that it is not drawn as a fall to zero
    d["trend_series"] = {"labels": [f"{day:%d %b}" for day in days], "series": [
        {"name": "All units", "values": [float(made[day]["yarn"]) if day in made else None for day in days]}] + [
        {"name": f"Unit {unit_no(u)}", "values": [float(made_unit[u, day]) if (u, day) in made_unit else None for day in days]}
        for u in codes]}
    d["chart_start"] = start if span else month
    d["unit_charts"] = unit_charts(user, ids, d["chart_start"], today, d["production_url"])
    period = Q(date__gte=start, date__lte=today) if span else Q(date=today)
    if has_perm(user, "sales"):
        now, this_month = period, Q(date__gte=month)
        d["sales"] = SalesRecord.objects.filter(date__gte=min(year, start or year), date__lte=today).aggregate(
            today=Sum("total_amount", filter=now), count=Count("id", filter=now), kgs=Sum("kgs", filter=now),
            month=Sum("total_amount", filter=this_month), year=Sum("total_amount", filter=Q(date__gte=year)))
    if has_perm(user, "expenses"):
        d["expenses"] = Expense.objects.filter(unit_id__in=ids, status=DocStatus.POSTED, date__gte=min(month, start or month),
                                               date__lte=today) \
            .aggregate(today=Sum("amount", filter=period), month=Sum("amount", filter=Q(date__gte=month)))
    if has_perm(user, "accounts"):
        owing = [p for p in balances(today)[RECEIPT].values() if p.open_bills]
        d["receivable"] = {"total": sum((p.balance for p in owing), ZERO), "parties": len(owing),
                           "bills": sum(len(p.open_bills) for p in owing)}
        d["owing_bills"] = [(b.date, b.balance) for p in owing for b in p.open_bills]
    layout(d, user, ids)
    glance(d, user, ids, made)
    return d


def change(now, before):
    """Percent change against the period before, or None when there is nothing to compare with."""
    now, before = now or ZERO, before or ZERO
    if not before:
        return None
    return round(float((now - before) / before * 100), 1)


def layout(d, user, ids):
    """Display-only extras for the dashboard page: quick periods, comparisons with the period before, stock in groups,
    a unit-wise table, the top alerts and the latest entries. None of it goes into the downloads."""
    from .activity import ACTIONS, _model_info
    from .alerts import alerts_for
    from .models import AuditLog

    real_today, first, day, start, today = d["real_today"], d["first"], d["day"], d["start"] or d["today"], d["today"]
    yesterday, week = real_today - datetime.timedelta(days=1), real_today - datetime.timedelta(days=real_today.weekday())
    d["presets"] = [(label, f, t, bool(d["chosen"]) and (first, day) == (f, t)) for label, f, t in (
        ("Yesterday", yesterday, yesterday), ("Today", real_today, real_today),
        ("This week", week, real_today), ("This month", real_today.replace(day=1), real_today))]

    # the same number of days just before, for the ▲ / ▼ on the KPI tiles
    def before(a, b):
        length = (b - a).days + 1
        return a - datetime.timedelta(days=length), a - datetime.timedelta(days=1)

    pa, pb = before(first, day)
    made_before = ProductionEntry.objects.filter(unit__pk__in=ids, date__gte=pa, date__lte=pb).aggregate(s=Sum("autoconer_kgs"))["s"]
    d["changes"] = {}
    d["changes"]["production"] = change(d["production"]["day"], made_before)
    sa, sb = before(start, today)
    if "sales" in d:
        d["changes"]["sales"] = change(d["sales"]["today"], SalesRecord.objects.filter(date__gte=sa, date__lte=sb).aggregate(s=Sum("total_amount"))["s"])
    if "expenses" in d:
        d["changes"]["expenses"] = change(d["expenses"]["today"], Expense.objects.filter(
            unit_id__in=ids, status=DocStatus.POSTED, date__gte=sa, date__lte=sb).aggregate(s=Sum("amount"))["s"])
    d["prev_label"] = "vs day before" if first == day else f"vs previous {(day - first).days + 1} days"
    d["prev_label_sales"] = "vs day before" if start == today else f"vs previous {(today - start).days + 1} days"

    # stock as three lists instead of nine tiles
    if "stock" in d:
        rows = {label: (label, url, value, bags) for label, url, value, bags in d["stock"]}
        name = lambda label: label.replace(" (kg)", "").replace(" stock", "").capitalize()
        d["stock_groups"] = [(title, color, [(name(label),) + rows[label][1:] for label in labels]) for title, color, labels in (
            ("Raw material & yarn (kg)", "orange", ("bale stock", "single yarn", "double yarn")),
            ("Packing material", "amber", ("cone stock", "cone cover stock", "sack stock")),
            ("Wastage (kg)", "pink", ("production wastage (kg)", "doubling wastage (kg)", "conversion wastage (kg)")))]

    # one row per unit with production, purchase and sales side by side
    charts = {c["key"]: c for c in d["unit_charts"]}
    labels = []
    for c in d["unit_charts"]:
        labels += [p[0] for p in c["points"] if p[0] not in labels]
    values = {key: dict(map(tuple, c["points"])) for key, c in charts.items()}
    tops = {key: max(v.values(), default=0) or 1 for key, v in values.items()}
    d["unit_cols"] = [(key, charts[key]["title"], charts[key]["unit"]) for key in charts]
    d["unit_rows"] = [(label, [(values[key].get(label, 0), round(values[key].get(label, 0) / tops[key] * 100)) for key in charts])
                      for label in labels]
    d["unit_totals"] = [sum(values[key].values()) for key in charts]
    d["purchase_total"] = sum(values["purchase"].values()) if "purchase" in values else None

    every = alerts_for(user)
    order = {"critical": 0, "serious": 1}
    d["alert_count"], d["top_alerts"] = len(every), sorted(every, key=lambda a: order.get(a[0], 2))[:3]
    d["alerts_left"] = len(every) - len(d["top_alerts"])

    if has_perm(user, "audit"):
        latest = AuditLog.objects.filter(action__in=("CREATE", "UPDATE", "DELETE")).select_related("user")[:6]
        d["activity"] = [{"when": timezone.localtime(e.timestamp), "who": e.user.get_username() if e.user else "System",
                          "what": _model_info(e.model)[0], "entry": e.object_repr, "action": ACTIONS[e.action]} for e in latest]


SPARK_W, SPARK_H = 100, 30


def spark(values, title):
    """The small graph of a KPI tile: the points of an SVG line, or None when there is nothing to draw."""
    values = [float(v or 0) for v in values]
    if len(values) < 2 or not any(values):
        return None
    low, high = min(values), max(values)
    points = [f"{i * SPARK_W / (len(values) - 1):.1f},{SPARK_H - 3 - (v - low) / ((high - low) or 1) * (SPARK_H - 6):.1f}"
              for i, v in enumerate(values)]
    return {"line": " ".join(points), "title": title}


def glance(d, user, ids, made):
    """The small graphs of the KPI tiles and the cash flow mix of the month. Display only, like layout()."""
    today, month = d["today"], d["mstart"]
    week = [today - datetime.timedelta(days=i) for i in range(6, -1, -1)]
    months = [month]
    while len(months) < 6:
        months.insert(0, (months[0] - datetime.timedelta(days=1)).replace(day=1))

    def by_day(rows, field):
        return dict(rows.order_by().values_list("date").annotate(Sum(field)))

    def by_month(sums):
        return [sum((v for day, v in sums.items() if v and (day.year, day.month) == (m.year, m.month)), ZERO) for m in months]

    d["sparks"] = {"production": spark([made[day]["yarn"] for day in sorted(made)][-7:], "Last 7 days entered")}
    mix = []
    if "sales" in d:
        sums = by_day(SalesRecord.objects.filter(date__gte=months[0], date__lte=today), "total_amount")
        d["sparks"]["sales"] = spark([sums.get(day) for day in week], f"7 days to {today:%d-%m-%Y}")
        d["sparks"]["revenue"] = spark(by_month(sums), "Last 6 months")
        mix.append(("Revenue", "violet", d["sales"]["month"]))
    if d["purchase_total"] is not None:
        months_bought = by_month(by_day(PurchaseOrder.objects.filter(
            unit__pk__in=ids, unit__active=True, date__gte=months[0], date__lte=today), "total_payment"))
        d["sparks"]["purchase"] = spark(months_bought, "Last 6 months")
        mix.append(("Purchase", "amber", months_bought[-1]))
    if "receivable" in d:
        bills = d.pop("owing_bills")
        d["sparks"]["receivable"] = spark([sum((left for day, left in bills if day <= today - datetime.timedelta(weeks=w)), ZERO)
                                           for w in range(6, -1, -1)], "Open bills, by bill date, last 6 weeks")
        mix.append(("Receivables", "teal", d["receivable"]["total"]))
    if "expenses" in d:
        sums = by_day(Expense.objects.filter(unit_id__in=ids, status=DocStatus.POSTED, date__gte=week[0], date__lte=today), "amount")
        d["sparks"]["expenses"] = spark([sums.get(day) for day in week], f"7 days to {today:%d-%m-%Y}")
        mix.append(("Expenses", "red", d["expenses"]["month"]))
    whole = sum((v or ZERO for _, _, v in mix), ZERO)
    d["mix"] = [(name, color, v or ZERO, round(float((v or ZERO) / whole * 100))) for name, color, v in mix] if whole and len(mix) > 1 else []
    d["can_log"] = has_perm(user, "production", "edit")
