from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.forms import modelform_factory
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from core.exports import export
from core.forms import formfield_callback, style
from core.models import Unit, full_control, has_perm, user_unit_ids
from core.views import add_option, need

from .models import DoublingRecord, DoublingWastage, WastageName
from .norms import DOUBLING_NORM, entry_key

TITLE = "Dispatches/Received"


class JobWorkPage:
    """What differs between the doubling and the conversion Dispatches/Received pages."""

    def __init__(self, model, module, name, urls, fields, columns):
        self.model, self.module, self.name, self.fields, self.columns = model, module, name, fields, columns
        self.list_url, self.new_url, self.edit_url, self.delete_url = (f"{urls}_{x}" for x in ("list", "new", "edit", "delete"))


DOUBLING = JobWorkPage(
    DoublingRecord, "doubling", "Doubling", "doubling",
    ["date", "name", "dc_no", "unit", "issued_kgs", "count", "received_kgs", "job_charge", "remarks"],
    [("Date", "date"), ("Name", "name"), ("DC No.", "dc_no"), ("Unit", "unit_id"), ("Issued Kgs", "issued_kgs"),
     ("Count", "count"), ("Received Kgs", "received_kgs"), ("Pending Kgs", "pending_kgs"),
     ("Job Charge", "job_charge"), ("Payment", "payment"), ("Remarks", "remarks")])
TOTALS = ("bales", "issued_kgs", "received_kgs", "received_bags", "pending_kgs", "payment")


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


def _cell(obj, name):
    return unit_no(obj.unit_id) if name == "unit_id" else getattr(obj, name)


def jobwork_list(request, page):
    need(request, page.module)
    g, qs = request.GET, records(request, page)
    q = g.get("q", "").strip()
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(dc_no__icontains=q) | Q(count__icontains=q) | Q(remarks__icontains=q))
    qs = between_dates(qs, g)
    if g.get("unit"):
        qs = qs.filter(unit_id=g["unit"])
    if g.get("pending") == "yes":
        qs = qs.filter(pending_kgs__gt=0)
    elif g.get("pending") == "no":
        qs = qs.filter(pending_kgs=0)
    if g.get("export"):
        return export(g["export"], f"{page.name} Dispatches Received", [c[0] for c in page.columns],
                      [[_cell(o, c[1]) for c in page.columns] for o in qs[:20000]])
    params = g.copy()
    params.pop("page", None)
    names = [c[1] for c in page.columns]
    sums = qs.aggregate(**{f"sum_{n}": Sum(n) for n in names if n in TOTALS})
    current = Paginator(qs, 50).get_page(g.get("page"))
    return render(request, "doubling/list.html", {
        "title": TITLE, "section": page.name, "urls": page, "page": current, "query": params.urlencode(),
        "columns": [(label, n in TOTALS or n == "job_charge") for label, n in page.columns],
        "rows": [(o, [(n, _cell(o, n)) for n in names]) for o in current],
        "totals": [(n, sums.get(f"sum_{n}", "")) for n in names],
        "units": [(u.code, unit_no(u.code)) for u in my_units(request)],
        "can_edit": has_perm(request.user, page.module, "edit"), "can_delete": full_control(request.user),
    })


def jobwork_form(request, page, pk=None):
    need(request, page.module, "edit")
    obj = get_object_or_404(records(request, page), pk=pk) if pk else None
    Form = modelform_factory(page.model, fields=page.fields, formfield_callback=formfield_callback)
    form = style(Form(request.POST or None, instance=obj))
    form.fields["unit"].queryset = my_units(request)
    form.fields["unit"].label_from_instance = lambda u: unit_no(u.code)
    if request.method == "POST" and form.is_valid():
        rec = form.save()
        messages.success(request, f"Saved: {rec}. Pending {rec.pending_kgs.normalize():f} kgs, payment Rs {rec.payment:,.2f}.")
        return redirect(page.list_url)
    return render(request, "doubling/form.html", {"form": form, "list_url": page.list_url,
                                                  "title": f"{'Edit' if pk else 'New'} {page.name} {TITLE}"})


def jobwork_delete(request, page, pk):
    need(request, page.module, "edit")
    if not full_control(request.user):
        raise PermissionDenied("Only the owner or administrator can delete.")
    rec = get_object_or_404(records(request, page), pk=pk)
    label = str(rec)
    rec.delete()
    messages.success(request, f"Deleted: {label}.")
    return redirect(page.list_url)


def doubling_list(request):
    return jobwork_list(request, DOUBLING)


def doubling_form(request, pk=None):
    return jobwork_form(request, DOUBLING, pk)


@require_POST
def doubling_delete(request, pk):
    return jobwork_delete(request, DOUBLING, pk)


# ------------------------------------------------------------------ wastage
WASTAGE_COLUMNS = [("Date", "date"), ("Name", "name"), ("DC No.", "dc_no"), ("Wastage Name", "wastage_name_id"),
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
    if g.get("export"):
        return export(g["export"], page.title, [c[0] for c in WASTAGE_COLUMNS],
                      [[getattr(o, c[1]) for c in WASTAGE_COLUMNS] for o in qs[:20000]])
    params = g.copy()
    params.pop("page", None)
    rows = Paginator(qs, 50).get_page(g.get("page"))
    if page.norm:
        over = page.norm.excesses()
        for o in rows:
            o.excess = over.get(entry_key(o))
    return render(request, "doubling/wastage_list.html", {
        "title": page.title, "urls": page, "page": rows, "query": params.urlencode(),
        "total": qs.aggregate(s=Sum("received_kgs"))["s"], "wastage_names": WastageName.objects.all(),
        "can_edit": has_perm(request.user, page.module, "edit"), "can_delete": full_control(request.user),
    })


def jobwork_wastage_form(request, page, pk=None):
    need(request, page.module, "edit")
    obj = get_object_or_404(page.model, pk=pk) if pk else None
    Form = modelform_factory(page.model, fields=["name", "dc_no", "date", "wastage_name", "received_kgs"],
                             formfield_callback=formfield_callback)
    form = style(Form(request.POST or None, instance=obj))
    if request.method == "POST" and form.is_valid():
        rec = form.save()
        messages.success(request, f"Saved: {rec}, {rec.received_kgs.normalize():f} kgs.")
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
