"""Group dashboard. Yarn production is the Autoconer Kgs of the Production entries. Same layout as the earlier version; cards whose page is not built yet show a dash."""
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

from .context_processors import menu_link
from .exports import export
from .inventory import stock_by_unit, total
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
    # From / To picked on the dashboard: production, sales and expenses of those dates; stock, receivables and the month
    # and financial year figures as on the To date; the charts over the dates when they are more than one day. Without
    # dates: today, and the production box shows yesterday (a day's entry is made the next morning). ?day= is one date.
    real_today, ids = timezone.localdate(), scope_ids(request)
    g = request.GET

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
        stock, url = stock_by_unit(ids, today), menu_link(user, "Inventory", "Inventory stock")
        bale_bags = PurchaseOrder.objects.filter(category="Material payable", unit__pk__in=ids, unit__active=True,
                                                 date__lte=today).aggregate(s=Sum("bag"))["s"] or 0
        d["stock"] = [(label, url, total(stock, name) if name else None, bale_bags if name == "bale" else None)
                      for label, name in (
            ("bale stock", "bale"), ("single yarn", None), ("double yarn", None),
            ("cone stock", "Cone"), ("cone cover stock", "Cone Cover"), ("sack stock", "Sack"),
            ("production wastage (kg)", "wastage_production"), ("doubling wastage (kg)", "wastage_doubling"),
            ("conversion wastage (kg)", "wastage_conversion"))]
    made = {r["date"]: r for r in ProductionEntry.objects.filter(
        unit__pk__in=ids, date__gte=min(month, d["trend_start"]), date__lte=today).order_by().values("date")
        .annotate(yarn=Sum("autoconer_kgs"), spun=Sum("spinning_kgs"))}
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
    d["production"]["units"] = [(f"Unit {unit_no(u)}", on_day.get(u)) for u in
                                Unit.objects.filter(pk__in=ids, active=True).order_by("code").values_list("code", flat=True)]
    d["production"]["day"] = sum((kgs for _, kgs in d["production"]["units"] if kgs is not None), ZERO)
    days = [d["trend_start"] + datetime.timedelta(days=i) for i in range((today - d["trend_start"]).days + 1)]
    d["trend"] = [[f"{day:%d/%m}", float(made[day]["yarn"]) if day in made else 0] for day in days]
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
    if request.GET.get("export"):
        return export(request.GET["export"], "Dashboard", ["Item", "Figure"], figures(d), f"{start:%d-%m-%Y} to {today:%d-%m-%Y}" if span else f"As on {today:%d-%m-%Y}")
    return render(request, "reports/dashboard.html", d)
