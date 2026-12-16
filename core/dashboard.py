"""Group dashboard. Yarn production is the Autoconer Kgs of the Production entries. Same layout as the earlier version; cards whose page is not built yet show a dash."""
import datetime
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.shortcuts import redirect, render
from django.utils import timezone

from conversion.models import ConversionRecord
from doubling.models import DoublingRecord
from expenses.models import Expense
from expenses.settlement import RECEIPT, balances
from sales.models import SalesRecord
from spinning.models import ProductionEntry

from .context_processors import menu_link
from .exports import export
from .inventory import stock_by_unit, total
from .models import DocStatus, has_perm
from .views import scope_ids

ZERO = Decimal("0")


def figures(d):
    """The cards and the chart as rows, for the downloads."""
    rows = [["Yarn production today (kg)", d["production"]["today"]], ["Yarn production month to date (kg)", d["production"]["month"]],
            ["Spinning month to date (kg)", d["production"]["spun"]]]
    rows += [[f"Closing {label}", "-" if value is None else value] for label, _, value in d.get("stock", [])]
    rows += [[f"With {label} parties (kg)", kgs] for label, _, kgs in d["party_stock"]]
    for key, items in (("sales", (("today", "Sales today (Rs)"), ("count", "Invoices today"), ("kgs", "Sales today (kg)"),
                                  ("month", "Revenue this month (Rs)"), ("year", "Revenue this financial year (Rs)"))),
                       ("expenses", (("today", "Expenses today (Rs)"), ("month", "Expenses month to date (Rs)"))),
                       ("receivable", (("total", "Outstanding receivables (Rs)"),))):
        if key in d:
            rows += [[label, d[key][name] or 0] for name, label in items]
    return rows + [[f"Yarn production {day} (kg)", kgs] for day, kgs in d["trend"]]


def dashboard(request):
    user = request.user
    if not has_perm(user, "dashboard"):
        return redirect("sales_list") if has_perm(user, "sales") else render(request, "sales/no_access.html")
    today, ids = timezone.localdate(), scope_ids(request)
    month = today.replace(day=1)
    year = today.replace(year=today.year - (today.month < 4), month=4, day=1)      # financial year from 1 April
    d = {"today": today, "mstart": month, "production_url": menu_link(user, "Production", "Production entries"),
         "trend_start": today - datetime.timedelta(days=29),
         "party_stock": [(module, f"{module}_list", model.objects.filter(unit__pk__in=ids).aggregate(s=Sum("pending_kgs"))["s"] or ZERO)
                         for module, model in (("doubling", DoublingRecord), ("conversion", ConversionRecord)) if has_perm(user, module)]}
    if has_perm(user, "inventory"):
        stock, url = stock_by_unit(ids, today), menu_link(user, "Inventory", "Inventory stock")
        d["stock"] = [(label, url, total(stock, name) if name else None) for label, name in (
            ("bale stock", "bale"), ("single yarn", None), ("double yarn", None),
            ("cone stock", "Cone"), ("cone cover stock", "Cone Cover"), ("sack stock", "Sack"), ("wastage (kg)", "wastage"))]
    made = {r["date"]: r for r in ProductionEntry.objects.filter(
        unit__pk__in=ids, date__gte=min(month, d["trend_start"]), date__lte=today).order_by().values("date")
        .annotate(yarn=Sum("autoconer_kgs"), spun=Sum("spinning_kgs"))}
    d["production"] = {"today": made[today]["yarn"] if today in made else ZERO,
                       "month": sum((r["yarn"] for day, r in made.items() if day >= month), ZERO),
                       "spun": sum((r["spun"] for day, r in made.items() if day >= month), ZERO)}
    days = [d["trend_start"] + datetime.timedelta(days=i) for i in range(30)]
    d["trend"] = [[f"{day:%d/%m}", float(made[day]["yarn"]) if day in made else 0] for day in days]
    if has_perm(user, "sales"):
        now, this_month = Q(date=today), Q(date__gte=month)
        d["sales"] = SalesRecord.objects.filter(date__gte=year, date__lte=today).aggregate(
            today=Sum("total_amount", filter=now), count=Count("id", filter=now), kgs=Sum("kgs", filter=now),
            month=Sum("total_amount", filter=this_month), year=Sum("total_amount"))
    if has_perm(user, "expenses"):
        d["expenses"] = Expense.objects.filter(unit_id__in=ids, status=DocStatus.POSTED, date__gte=month, date__lte=today) \
            .aggregate(today=Sum("amount", filter=Q(date=today)), month=Sum("amount"))
    if has_perm(user, "accounts"):
        owing = [p for p in balances(today)[RECEIPT].values() if p.open_bills]
        d["receivable"] = {"total": sum((p.balance for p in owing), ZERO), "parties": len(owing),
                           "bills": sum(len(p.open_bills) for p in owing)}
    if request.GET.get("export"):
        return export(request.GET["export"], "Dashboard", ["Item", "Figure"], figures(d), f"As on {today:%d-%m-%Y}")
    return render(request, "reports/dashboard.html", d)
