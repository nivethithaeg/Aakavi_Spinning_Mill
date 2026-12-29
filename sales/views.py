from django.contrib import messages
from django.core.exceptions import PermissionDenied
from datetime import timedelta

from django.db.models import Q, Sum
from django.db.models.functions import TruncDay, TruncMonth
from django.forms import modelform_factory
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from core import stock
from core.exports import export
from core.forms import formfield_callback, style
from core.grouping import by_name, grouped_page, name_key, only_name
from core.menu import PAGES
from core.models import Unit, full_control, has_perm, user_unit_ids
from core.views import add_option
from doubling.views import unit_no
from core.names import name_dropdown
from spinning.counts import count_dropdown, count_names

from .models import SalesCategory, SalesRecord

FORM_FIELDS = ["date", "unit", "name", "invoice", "phone_number", "count", "kgs", "bags", "rate", "cgst_percent", "sgst_percent",
               "payment_terms_status", "mode", "cash_at", "category"]
COLUMNS = [("Invoice Date", "date"), ("Unit", "unit_id"), ("Name", "name"), ("Invoice Number", "invoice"), ("Phone Number", "phone_number"),
           ("Count", "count"), ("Kgs", "kgs"), ("Bags", "bags"), ("Rate", "rate"), ("Basic Amount", "basic_amount"), ("CGST %", "cgst_percent"),
           ("SGST %", "sgst_percent"), ("CGST Rs", "cgst"), ("SGST Rs", "sgst"), ("Total Amount", "total_amount"), ("Category", "category_id"),
           ("Mode", "mode_label"), ("Payment Terms Status", "payment_terms_status")]


def need(request, level="view"):
    if not has_perm(request.user, "sales", level):
        raise PermissionDenied(f"You do not have {level} access to sales.")


def page(request, slug):
    """Menu entries whose page has not been built yet."""
    if slug not in PAGES:
        raise Http404
    label, module = PAGES[slug]
    if not has_perm(request.user, module):
        raise PermissionDenied(f"You do not have access to {label}.")
    return render(request, "sales/not_ready.html", {"title": label})


def _month_starts(first, last):
    out, d = [], first.replace(day=1)
    while d <= last:
        out.append(d)
        d = (d.replace(day=28) + timedelta(days=4)).replace(day=1)
    return out


def _unit_charts(qs, date_from, date_to, unit=None):
    """The performance graph, every unit side by side: Kgs sold per day when From / To span a month or less, else per month (the last
    12 months when no From date is given). Follows the page's filters; sales without a unit are left out."""
    today = timezone.localdate()
    last = date_to or today
    daily = bool(date_from) and (last - date_from).days <= 31
    if daily:
        buckets, trunc, fmt = [date_from + timedelta(days=i) for i in range((last - date_from).days + 1)], TruncDay, "%d %b"
    else:
        first = date_from or (last.replace(day=1) - timedelta(days=335)).replace(day=1)
        buckets, trunc, fmt = _month_starts(first, last), TruncMonth, "%b %y"
    qs = qs.filter(unit__isnull=False, date__gte=buckets[0] if buckets else last, date__lte=last)
    sums = {}
    for r in qs.annotate(b=trunc("date")).values("unit_id", "b").annotate(kgs=Sum("kgs"), amt=Sum("total_amount")):
        b = r["b"].date() if hasattr(r["b"], "date") else r["b"]
        sums[(r["unit_id"], b)] = r
    units = list(Unit.objects.filter(active=True).order_by("code"))
    slots = {u.code: min(i, 3) for i, u in enumerate(units)}      # the colour of a unit stays the same when only it is shown
    if unit:
        units = [u for u in units if u.code == unit]    # "none" (no unit): no graph
    charts = []
    for u in units:
        rows = [sums.get((u.code, b)) for b in buckets]
        charts.append({"no": unit_no(u.code), "slot": slots[u.code], "points": [[b.strftime(fmt), round(float(r["kgs"]), 1) if r else None] for b, r in zip(buckets, rows)],
                       "kgs": sum(r["kgs"] for r in rows if r), "amount": sum(r["amt"] for r in rows if r),
                       "entries": sum(1 for r in rows if r)})
    return {"daily": daily, "units": charts, "entries": sum(c["entries"] for c in charts),
            "kgs": sum(c["kgs"] for c in charts), "amount": sum(c["amount"] for c in charts)}


def sales_list(request):
    need(request)
    g, qs = request.GET, SalesRecord.objects.all()
    q = g.get("q", "").strip()
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(invoice__icontains=q) | Q(phone_number__icontains=q) | Q(count__icontains=q))
    days = {}
    for param, lookup in (("date_from", "date__gte"), ("date_to", "date__lte")):
        try:
            day = parse_date(g.get(param, ""))
        except ValueError:
            day = None
        if day:
            days[param] = day
            qs = qs.filter(**{lookup: day})
    if g.get("category"):
        qs = qs.filter(category_id=g["category"])
    if g.get("unit"):
        qs = qs.filter(unit__isnull=True) if g["unit"] == "none" else qs.filter(unit_id=g["unit"])
    if g.get("payment"):
        qs = qs.filter(payment_terms_status=g["payment"])
    if g.get("mode"):
        qs = qs.filter(mode=g["mode"])
    if g.get("count"):
        qs = qs.filter(count__iexact=g["count"].strip())
    qs = only_name(qs, "name", request)
    if g.get("export"):
        return export(g["export"], "Sales Record", [c[0] for c in COLUMNS],
                      [[unit_no(o.unit_id or "") if c[1] == "unit_id" else getattr(o, c[1]) for c in COLUMNS] for o in by_name(qs, "name", oldest_first=bool(g.get("name")))[:20000]])
    params = g.copy()
    params.pop("page", None)
    page = grouped_page(qs, "name", g.get("page"), oldest_first=bool(g.get("name")))
    for o in page:
        o.unit_no = unit_no(o.unit_id or "")
    return render(request, "sales/list.html", {
        "title": "Sales Record", "page": page, "units": [(u.code, unit_no(u.code)) for u in Unit.objects.filter(active=True).order_by("code")],
        "query": params.urlencode(),
        "totals": qs.aggregate(kgs=Sum("kgs"), bags=Sum("bags"), basic=Sum("basic_amount"),
                               total=Sum("total_amount")),
        "categories": SalesCategory.objects.all(), "modes": [m for m, _ in SalesRecord._meta.get_field("mode").choices], "can_edit": has_perm(request.user, "sales", "edit"),
        # the count list, and counts typed in sales before Count became a dropdown
        "counts": sorted({*count_names(), *(c for c in SalesRecord.objects.values_list("count", flat=True).distinct() if c)},
                         key=str.casefold),
        "can_delete": full_control(request.user),
        "charts": _unit_charts(qs, days.get("date_from"), days.get("date_to"), g.get("unit")),
    })


def sales_form(request, pk=None):
    need(request, "edit")
    obj = get_object_or_404(SalesRecord, pk=pk) if pk else None
    Form = modelform_factory(SalesRecord, fields=FORM_FIELDS, formfield_callback=formfield_callback)
    form = name_dropdown(count_dropdown(style(Form(request.POST or None, instance=obj)), "count"), "name")
    units = Q(pk__in=user_unit_ids(request.user), active=True)
    form.fields["unit"].queryset = Unit.objects.filter(units | Q(code=obj.unit_id) if obj else units).order_by("code")
    form.fields["unit"].label_from_instance = lambda u: unit_no(u.code)
    form.fields["mode"].help_text = "Not needed while the sale is Unpaid"
    if obj and request.method == "GET" and request.GET.get("paid"):        # Mark paid on a sale without a mode
        form.initial["payment_terms_status"] = SalesRecord.PAID
    if request.method == "POST" and form.is_valid() and stock.allowed(request, form):
        rec = form.save()
        stock.saved(request, form, rec)
        messages.success(request, f"Saved: {rec}.")
        return redirect("sales_list")
    return render(request, "sales/form.html", {"form": form, "title": "Edit Sales Record" if pk else "New Sales Record",
                                               "phones": last_phones()})


def last_phones():
    """{name, whatever the capitals and spacing: its phone number in its latest Sales Record that has one}, for the
    form to fill the phone number when a name is chosen."""
    phones = {}
    for name, phone in SalesRecord.objects.exclude(phone_number="").order_by("-date", "-id").values_list("name", "phone_number"):
        phones.setdefault(name_key(name), phone)
    return phones


@require_POST
def sales_paid(request, pk):
    need(request, "edit")
    rec = get_object_or_404(SalesRecord, pk=pk)
    if not rec.mode:        # entered while unpaid: the current balance needs to know how it was paid
        messages.warning(request, f"{rec}: choose the Mode (Bank Transfer or Cash) and save to mark it as paid.")
        return redirect(f"{reverse('sales_edit', args=[pk])}?paid=1")
    rec.payment_terms_status = SalesRecord.PAID
    rec.save()
    messages.success(request, f"{rec} marked as paid.")
    return redirect("sales_list")


@require_POST
def sales_delete(request, pk):
    need(request, "edit")
    if not full_control(request.user):
        raise PermissionDenied("Only the owner or administrator can delete.")
    rec = get_object_or_404(SalesRecord, pk=pk)
    label = str(rec)
    rec.delete()
    messages.success(request, f"Deleted: {label}.")
    return redirect("sales_list")


@require_POST
def category_add(request):
    need(request, "edit")
    return add_option(request, SalesCategory)
