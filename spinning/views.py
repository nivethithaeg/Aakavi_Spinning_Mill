from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Sum
from django.forms import modelform_factory
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from core import stock
from core.exports import export
from core.forms import formfield_callback, style
from core.models import full_control, has_perm, user_unit_ids
from core.views import add_option, need
from doubling.views import between_dates, my_units, unit_no

from .models import ProductionEntry, WastageCategory, WastageDepartment, WastageEntry, YarnCount
from .norms import NORM_PERCENT, excesses

FIELDS = ["date", "unit", "count", "processing_kgs", "spinning_kgs", "autoconer_kgs", "bags", "remarks"]


def records(request, model=ProductionEntry):
    return model.objects.filter(unit__pk__in=user_unit_ids(request.user))


def production_list(request):
    need(request, "production")
    g = request.GET
    qs = between_dates(records(request), g)
    for name in ("unit", "count"):
        if g.get(name):
            qs = qs.filter(**{f"{name}_id": g[name]})
    if g.get("export"):
        return export(g["export"], "Production Entries",
                      ["Date", "Unit", "Count", "Processing Kgs", "Spinning Kgs", "Autoconer Kgs", "Bags", "Remarks"],
                      [[o.date, unit_no(o.unit_id), o.count_id, o.processing_kgs, o.spinning_kgs, o.autoconer_kgs, o.bags, o.remarks]
                       for o in qs[:20000]])
    params = g.copy()
    params.pop("page", None)
    page = Paginator(qs, 50).get_page(g.get("page"))
    for o in page:
        o.unit_no = unit_no(o.unit_id)
    totals = qs.aggregate(processing=Sum("processing_kgs"), spinning=Sum("spinning_kgs"), autoconer=Sum("autoconer_kgs"), bags=Sum("bags"))
    return render(request, "spinning/list.html", {
        "title": "Production entries", "page": page, "query": params.urlencode(), "totals": totals,
        "units": [(u.code, unit_no(u.code)) for u in my_units(request)], "counts": YarnCount.objects.all(),
        "can_edit": has_perm(request.user, "production", "edit"), "can_delete": full_control(request.user),
    })


def production_form(request, pk=None):
    need(request, "production", "edit")
    obj = get_object_or_404(records(request), pk=pk) if pk else None
    Form = modelform_factory(ProductionEntry, fields=FIELDS, formfield_callback=formfield_callback)
    form = style(Form(request.POST or None, instance=obj))
    form.fields["unit"].queryset = my_units(request)
    form.fields["unit"].label_from_instance = lambda u: unit_no(u.code)
    if request.method == "POST" and form.is_valid() and stock.allowed(request, form):
        rec = form.save()
        stock.saved(request, form, rec)
        messages.success(request, f"Saved: {rec}, {rec.bags} bags.")
        return redirect("production_list")
    return render(request, "spinning/form.html", {"form": form, "title": f"{'Edit' if pk else 'New'} Production entry"})


@require_POST
def production_delete(request, pk):
    need(request, "production", "edit")
    if not full_control(request.user):
        raise PermissionDenied("Only the owner or administrator can delete.")
    rec = get_object_or_404(records(request), pk=pk)
    label = str(rec)
    short = stock.after_delete(rec)
    rec.delete()
    messages.success(request, f"Deleted: {label}.")
    for text in short:
        messages.warning(request, text)
    return redirect("production_list")


@require_POST
def count_add(request):
    need(request, "production", "edit")
    return add_option(request, YarnCount)


# ------------------------------------------------------------------ wastage entries
def wastage_list(request):
    need(request, "production")
    g = request.GET
    qs = between_dates(records(request, WastageEntry), g)
    for name in ("unit", "department", "category"):
        if g.get(name):
            qs = qs.filter(**{f"{name}_id": g[name]})
    if g.get("export"):
        return export(g["export"], "Wastage Entries", ["Date", "Unit", "Department", "Category", "Kgs"],
                      [[o.date, unit_no(o.unit_id), o.department_id, o.category_id, o.kgs] for o in qs[:20000]])
    params = g.copy()
    params.pop("page", None)
    page = Paginator(qs, 50).get_page(g.get("page"))
    over = excesses(user_unit_ids(request.user))
    for o in page:
        o.unit_no = unit_no(o.unit_id)
        o.excess = over.get((o.date, o.unit_id))
    return render(request, "spinning/wastage_list.html", {
        "norm": NORM_PERCENT,
        "title": "Wastage entries", "page": page, "query": params.urlencode(), "total": qs.aggregate(s=Sum("kgs"))["s"],
        "units": [(u.code, unit_no(u.code)) for u in my_units(request)], "departments": WastageDepartment.objects.all(),
        "categories": WastageCategory.objects.all(),
        "can_edit": has_perm(request.user, "production", "edit"), "can_delete": full_control(request.user),
    })


def wastage_form(request, pk=None):
    need(request, "production", "edit")
    obj = get_object_or_404(records(request, WastageEntry), pk=pk) if pk else None
    Form = modelform_factory(WastageEntry, fields=["date", "unit", "department", "category", "kgs"],
                             formfield_callback=formfield_callback)
    form = style(Form(request.POST or None, instance=obj))
    form.fields["unit"].queryset = my_units(request)
    form.fields["unit"].label_from_instance = lambda u: unit_no(u.code)
    if request.method == "POST" and form.is_valid():
        rec = form.save()
        messages.success(request, f"Saved: {rec}, {rec.kgs.normalize():f} kgs.")
        excess = excesses(user_unit_ids(request.user)).get((rec.date, rec.unit_id))
        if excess:
            messages.warning(request, excess.message)
        return redirect("wastage_entry_list")
    return render(request, "spinning/wastage_form.html", {"form": form, "title": f"{'Edit' if pk else 'New'} Wastage entry"})


@require_POST
def wastage_delete(request, pk):
    need(request, "production", "edit")
    if not full_control(request.user):
        raise PermissionDenied("Only the owner or administrator can delete.")
    rec = get_object_or_404(records(request, WastageEntry), pk=pk)
    label = str(rec)
    rec.delete()
    messages.success(request, f"Deleted: {label}.")
    return redirect("wastage_entry_list")


@require_POST
def wastage_category_add(request):
    need(request, "production", "edit")
    return add_option(request, WastageCategory)


@require_POST
def wastage_department_add(request):
    need(request, "production", "edit")
    return add_option(request, WastageDepartment)
