from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Q, Sum
from django.forms import modelform_factory
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from core import stock
from core.exports import export
from core.forms import formfield_callback, style
from core.grouping import by_name, grouped_page, name_key, only_name
from core.models import Unit, full_control, has_perm, user_unit_ids
from core.views import add_option, need
from core.names import name_dropdown
from spinning.counts import count_dropdown
from spinning.models import YarnCount

from .models import DoublingRecord, DoublingWastage, WastageName
from .norms import DOUBLING_NORM, entry_key, kgs

TITLE = "Dispatches/Received"


class JobWorkPage:
    """What differs between the doubling and the conversion Dispatches/Received pages."""

    def __init__(self, model, module, name, urls, fields, columns, groups=(), counts=("count",), count_add=None):
        """`groups`: (heading, {field: short label}) shown as one heading over its columns, e.g. Issued: Kg | Bags | Count.
        `counts`: fields chosen from the count list; `count_add`: url of "+ Add" for them (only where counts are made)."""
        self.model, self.module, self.name, self.fields, self.columns = model, module, name, fields, columns
        self.groups, self.counts, self.count_add = groups, counts, count_add
        self.list_url, self.new_url, self.edit_url, self.delete_url = (f"{urls}_{x}" for x in ("list", "new", "edit", "delete"))


DOUBLING = JobWorkPage(
    DoublingRecord, "doubling", "Doubling", "doubling",
    ["date", "name", "dc_no", "unit", "issued_kgs", "issued_bags", "count", "received_kgs", "received_bags", "received_count",
     "job_charge", "remarks"],
    [("Name", "name"), ("Date", "date"), ("DC No.", "dc_no"), ("Unit", "unit_id"),
     ("Issued Kgs", "issued_kgs"), ("Issued Bags", "issued_bags"), ("Issued Count", "count"),
     ("Received Kgs", "received_kgs"), ("Received Bags", "received_bags"), ("Received Count", "received_count"),
     ("Wastage Kgs", "wastage_kgs"), ("Pending Kgs", "pending_kgs"), ("Job Charge", "job_charge"), ("Payment", "payment"), ("Remarks", "remarks")],
    groups=[("Issued", {"issued_kgs": "Kg", "issued_bags": "Bags", "count": "Count"}),
            ("Received", {"received_kgs": "Kg", "received_bags": "Bags", "received_count": "Count"})],
    counts=("count", "received_count"), count_add="doubling_count_add")
TOTALS = ("bales", "issued_kgs", "issued_bags", "received_kgs", "received_bags", "wastage_kgs", "pending_kgs", "payment")


def header(page):
    """Two heading rows when the page has groups: a group heading spans its columns, the others span both rows."""
    top, below, done = [], [], set()
    for label, n in page.columns:
        num = n in TOTALS or n == "job_charge"
        group = next((g for g in page.groups if n in g[1]), None)
        if not group:
            top.append((label, num, 1, 2 if page.groups else 1))
        elif group[0] not in done:
            done.add(group[0])
            top.append((group[0], False, len(group[1]), 1))
        if group:
            below.append((group[1][n], num))
    return top, below


def unit_no(code):
    """U1 -> 1"""
    return code[1:] if code[:1] == "U" and code[1:].isdigit() else code


def between_dates(qs, g):
    for param, lookup in (("date_from", "date__gte"), ("date_to", "date__lte")):
        try:
            day = parse_date(g.get(param, ""))
        except ValueError:
            day = None
        if day:
            qs = qs.filter(**{lookup: day})
    return qs


def my_units(request):
    return Unit.objects.filter(pk__in=user_unit_ids(request.user), active=True).order_by("code")


def records(request, page):
    return page.model.objects.filter(unit__pk__in=user_unit_ids(request.user))


def due_days(obj, as_of):
    """Days since the dispatch while kgs are still pending (blank once all is received)."""
    if not obj.pending_kgs or obj.pending_kgs <= 0:
        return ""
    days = (as_of - obj.date).days
    return "Today" if days == 0 else f"{days} day{'' if days == 1 else 's'}"


def _cell(obj, name, as_of=None):
    if name == "due_days":      # a column of the page, not a field: up to the To date, or today
        return due_days(obj, as_of or timezone.localdate())
    return unit_no(obj.unit_id) if name == "unit_id" else getattr(obj, name)


def name_totals(qs, names):
    """{pk of the last entry of a name in the list: [(column, total)]}, for names with more than one entry or with wastage."""
    fields, found = [n for n in names if n in TOTALS], {}
    for pk, name, *values in qs.values_list("pk", "name", *fields):
        t = found.setdefault(name_key(name), {"entries": 0, "sums": dict.fromkeys(fields, 0)})
        t["last"], t["entries"] = pk, t["entries"] + 1
        for n, v in zip(fields, values):
            t["sums"][n] += v
    return {t["last"]: {"entries": t["entries"], "cells": [(n, t["sums"].get(n, "")) for n in names],
                        "wastage": t["sums"]["wastage_kgs"], "before": t["sums"]["pending_kgs"] + t["sums"]["wastage_kgs"]}
            for t in found.values() if t["entries"] > 1 or t["sums"]["wastage_kgs"]}


def jobwork_list(request, page):
    need(request, page.module)
    g, qs = request.GET, records(request, page)
    q = g.get("q", "").strip()
    if q:
        found = Q(name__icontains=q) | Q(dc_no__icontains=q) | Q(count__icontains=q) | Q(remarks__icontains=q)
        if any(f.name == "received_count" for f in page.model._meta.fields):
            found |= Q(received_count__icontains=q)
        qs = qs.filter(found)
    qs = between_dates(qs, g)
    if g.get("unit"):
        qs = qs.filter(unit_id=g["unit"])
    if g.get("pending") == "yes":
        qs = qs.filter(pending_kgs__gt=0)
    elif g.get("pending") == "no":
        qs = qs.filter(pending_kgs=0)
    qs = only_name(qs, "name", request)
    try:
        as_of = min(parse_date(g.get("date_to", "")) or timezone.localdate(), timezone.localdate())
    except ValueError:
        as_of = timezone.localdate()
    if g.get("export"):
        return export(g["export"], f"{page.name} Dispatches Received", [c[0] for c in page.columns],
                      [[_cell(o, c[1], as_of) for c in page.columns] for o in by_name(qs, "name", oldest_first=bool(g.get("name")))[:20000]])
    params = g.copy()
    params.pop("page", None)
    names = [c[1] for c in page.columns]
    sums = qs.aggregate(**{f"sum_{n}": Sum(n) for n in names if n in TOTALS})
    current = grouped_page(qs, "name", g.get("page"), oldest_first=bool(g.get("name")))
    of_name = name_totals(by_name(qs, "name", oldest_first=bool(g.get("name"))), names)
    for o in current:
        o.name_total = of_name.get(o.pk)
    return render(request, "doubling/list.html", {
        "title": TITLE, "section": page.name, "urls": page, "page": current, "query": params.urlencode(),
        "columns": page.columns, "head": header(page)[0], "subhead": header(page)[1],
        "rows": [(o, [(n, _cell(o, n, as_of)) for n in names]) for o in current],
        "totals": [(n, sums.get(f"sum_{n}", "")) for n in names],
        "units": [(u.code, unit_no(u.code)) for u in my_units(request)],
        "can_edit": has_perm(request.user, page.module, "edit"), "can_delete": full_control(request.user),
    })


def jobwork_form(request, page, pk=None):
    need(request, page.module, "edit")
    obj = get_object_or_404(records(request, page), pk=pk) if pk else None
    Form = modelform_factory(page.model, fields=page.fields, formfield_callback=formfield_callback)
    form = name_dropdown(count_dropdown(style(Form(request.POST or None, instance=obj)), *page.counts), "name")
    form.fields["unit"].queryset = my_units(request)
    form.fields["unit"].label_from_instance = lambda u: unit_no(u.code)
    if request.method == "POST" and form.is_valid() and stock.allowed(request, form):
        rec = form.save()
        stock.saved(request, form, rec)
        messages.success(request, f"Saved: {rec}. Pending {rec.pending_kgs.normalize():f} kgs, payment Rs {rec.payment:,.2f}.")
        return redirect(page.list_url)
    return render(request, "doubling/form.html", {"form": form, "list_url": page.list_url, "count_add": page.count_add,
                                                  "counts": page.counts if page.count_add else (),
                                                  "title": f"{'Edit' if pk else 'New'} {page.name} {TITLE}"})


def jobwork_delete(request, page, pk):
    need(request, page.module, "edit")
    if not full_control(request.user):
        raise PermissionDenied("Only the owner or administrator can delete.")
    rec = get_object_or_404(records(request, page), pk=pk)
    label = str(rec)
    short = stock.after_delete(rec)
    rec.delete()
    messages.success(request, f"Deleted: {label}.")
    for text in short:
        messages.warning(request, text)
    return redirect(page.list_url)


def doubling_count_add(request):
    """"+ Add" beside Count / Received Count: the count goes into the one count list of every page."""
    need(request, "doubling", "edit")
    return add_option(request, YarnCount)


def doubling_list(request):
    return jobwork_list(request, DOUBLING)


def doubling_form(request, pk=None):
    return jobwork_form(request, DOUBLING, pk)


@require_POST
def doubling_delete(request, pk):
    return jobwork_delete(request, DOUBLING, pk)


# ------------------------------------------------------------------ wastage
WASTAGE_COLUMNS = [("Date", "date"), ("Name", "name"), ("DC No.", "dc_no"), ("Unit", "unit_id"), ("Wastage Name", "wastage_name_id"),
                   ("Received Kgs", "received_kgs")]


class WastagePage:
    def __init__(self, model, module, title, urls, norm=None):
        self.model, self.module, self.title, self.norm = model, module, title, norm
        self.list_url, self.new_url, self.edit_url, self.delete_url = (f"{urls}_{x}" for x in ("list", "new", "edit", "delete"))


DOUBLING_WASTAGE = WastagePage(DoublingWastage, "doubling", "Doubling Wastage", "wastage", DOUBLING_NORM)


def jobwork_wastage_list(request, page):
    need(request, page.module)
    g, qs = request.GET, page.model.objects.all()
    q = g.get("q", "").strip()
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(dc_no__icontains=q))
    qs = between_dates(qs, g)
    if g.get("wastage"):
        qs = qs.filter(wastage_name_id=g["wastage"])
    if g.get("unit"):
        qs = qs.filter(unit_id=g["unit"])
    qs = only_name(qs, "name", request)
    if g.get("export"):
        return export(g["export"], page.title, [c[0] for c in WASTAGE_COLUMNS],
                      [[unit_no(o.unit_id or "") if c[1] == "unit_id" else getattr(o, c[1]) for c in WASTAGE_COLUMNS]
                       for o in by_name(qs, "name", oldest_first=bool(g.get("name")))[:20000]])
    params = g.copy()
    params.pop("page", None)
    rows = grouped_page(qs, "name", g.get("page"), oldest_first=bool(g.get("name")))
    over = page.norm.excesses() if page.norm else {}
    for o in rows:
        o.excess, o.unit_no = over.get(entry_key(o)), unit_no(o.unit_id or "")
    return render(request, "doubling/wastage_list.html", {
        "title": page.title, "urls": page, "page": rows, "query": params.urlencode(),
        "total": qs.aggregate(s=Sum("received_kgs"))["s"], "wastage_names": WastageName.objects.all(),
        "units": [(u.code, unit_no(u.code)) for u in my_units(request)],
        "can_edit": has_perm(request.user, page.module, "edit"), "can_delete": full_control(request.user),
    })


def taken_text(wastage):
    """Which dispatches the wastage was taken from, and what is still pending there."""
    return "".join(f" DC {r.dc_no}: {kgs(taken)} kgs less, pending {kgs(r.pending_kgs)} kgs." for r, taken in wastage.taken_from)


def jobwork_wastage_form(request, page, pk=None):
    need(request, page.module, "edit")
    obj = get_object_or_404(page.model, pk=pk) if pk else None
    Form = modelform_factory(page.model, fields=["name", "dc_no", "date", "unit", "wastage_name", "received_kgs"],
                             formfield_callback=formfield_callback)
    form = name_dropdown(style(Form(request.POST or None, instance=obj)), "name")
    form.fields["unit"].queryset = my_units(request)
    form.fields["unit"].label_from_instance = lambda u: unit_no(u.code)
    form.fields["unit"].required = True
    if request.method == "POST" and form.is_valid():
        rec = form.save()
        messages.success(request, f"Saved: {rec}, {rec.received_kgs.normalize():f} kgs.{taken_text(rec)}")
        if rec.received_kgs and not rec.taken_from:
            messages.warning(request, f"No dispatch of {rec.name} was found in "
                                      f"Dispatches/Received, so no Pending Kgs was reduced.")
        excess = page.norm.excesses().get(entry_key(rec)) if page.norm else None
        if excess:
            messages.warning(request, excess.message)
        return redirect(page.list_url)
    return render(request, "doubling/wastage_form.html", {"form": form, "urls": page,
                                                         "title": f"{'Edit' if pk else 'New'} {page.title}"})


def jobwork_wastage_delete(request, page, pk):
    need(request, page.module, "edit")
    if not full_control(request.user):
        raise PermissionDenied("Only the owner or administrator can delete.")
    rec = get_object_or_404(page.model, pk=pk)
    label = str(rec)
    rec.delete()
    messages.success(request, f"Deleted: {label}.")
    return redirect(page.list_url)


def wastage_list(request):
    return jobwork_wastage_list(request, DOUBLING_WASTAGE)


def wastage_form(request, pk=None):
    return jobwork_wastage_form(request, DOUBLING_WASTAGE, pk)


@require_POST
def wastage_delete(request, pk):
    return jobwork_wastage_delete(request, DOUBLING_WASTAGE, pk)


@require_POST
def wastage_name_add(request):
    """The list of names is common to doubling and conversion."""
    if not has_perm(request.user, "conversion", "edit"):
        need(request, "doubling", "edit")
    return add_option(request, WastageName)
