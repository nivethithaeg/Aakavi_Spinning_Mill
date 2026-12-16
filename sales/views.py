from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.forms import modelform_factory
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from core.exports import export
from core.forms import formfield_callback, style
from core.menu import PAGES
from core.models import full_control, has_perm
from core.views import add_option

from .models import SalesCategory, SalesRecord

FORM_FIELDS = ["date", "name", "invoice", "phone_number", "count", "kgs", "rate", "cgst_percent", "sgst_percent",
               "payment_terms_status", "category"]
COLUMNS = [("Invoice Date", "date"), ("Name", "name"), ("Invoice Number", "invoice"), ("Phone Number", "phone_number"),
           ("Count", "count"), ("Kgs", "kgs"), ("Rate", "rate"), ("Basic Amount", "basic_amount"), ("CGST %", "cgst_percent"),
           ("SGST %", "sgst_percent"), ("CGST Rs", "cgst"), ("SGST Rs", "sgst"), ("Total Amount", "total_amount"), ("Category", "category_id"),
           ("Payment Terms Status", "payment_terms_status")]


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


def sales_list(request):
    need(request)
    g, qs = request.GET, SalesRecord.objects.all()
    q = g.get("q", "").strip()
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(invoice__icontains=q) | Q(phone_number__icontains=q) | Q(count__icontains=q))
    for param, lookup in (("date_from", "date__gte"), ("date_to", "date__lte")):
        try:
            day = parse_date(g.get(param, ""))
        except ValueError:
            day = None
        if day:
            qs = qs.filter(**{lookup: day})
    if g.get("category"):
        qs = qs.filter(category_id=g["category"])
    if g.get("payment"):
        qs = qs.filter(payment_terms_status=g["payment"])
    if g.get("export"):
        return export(g["export"], "Sales Record", [c[0] for c in COLUMNS],
                      [[getattr(o, c[1]) for c in COLUMNS] for o in qs[:20000]])
    params = g.copy()
    params.pop("page", None)
    return render(request, "sales/list.html", {
        "title": "Sales Record", "page": Paginator(qs, 50).get_page(g.get("page")), "query": params.urlencode(),
        "totals": qs.aggregate(kgs=Sum("kgs"), basic=Sum("basic_amount"),
                               total=Sum("total_amount")),
        "categories": SalesCategory.objects.all(), "can_edit": has_perm(request.user, "sales", "edit"),
        "can_delete": full_control(request.user),
    })


def sales_form(request, pk=None):
    need(request, "edit")
    obj = get_object_or_404(SalesRecord, pk=pk) if pk else None
    Form = modelform_factory(SalesRecord, fields=FORM_FIELDS, formfield_callback=formfield_callback)
    form = style(Form(request.POST or None, instance=obj))
    if request.method == "POST" and form.is_valid():
        rec = form.save()
        messages.success(request, f"Saved: {rec}.")
        return redirect("sales_list")
    return render(request, "sales/form.html", {"form": form, "title": "Edit Sales Record" if pk else "New Sales Record"})


@require_POST
def sales_paid(request, pk):
    need(request, "edit")
    rec = get_object_or_404(SalesRecord, pk=pk)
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
