"""Sales > Pending orders: what the parties have asked for, the oldest request first."""
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Sum
from django.forms import modelform_factory
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from core.exports import export
from core.forms import formfield_callback, style
from core.grouping import only_name
from core.models import full_control, has_perm
from core.names import name_dropdown
from spinning.counts import count_dropdown

from .models import PendingOrder
from .views import need

FIELDS = ["requested_date", "name", "count", "kgs", "bags"]


def order_list(request):
    need(request)
    g, orders = request.GET, PendingOrder.objects.all()
    counts = sorted(set(orders.order_by().values_list("count", flat=True)), key=str.casefold)
    for param, lookup in (("date_from", "requested_date__gte"), ("date_to", "requested_date__lte")):
        try:
            day = parse_date(g.get(param, ""))
        except ValueError:
            day = None
        if day:
            orders = orders.filter(**{lookup: day})
    if g.get("count"):
        orders = orders.filter(count__iexact=g["count"].strip())
    orders = only_name(orders, "name", request)
    if g.get("export"):
        return export(g["export"], "Pending Orders", ["Requested Date", "Party Name", "Count", "Quantity Kgs", "Quantity Bags"],
                      orders.values_list(*FIELDS))
    params = g.copy()
    params.pop("page", None)
    return render(request, "sales/orders.html", {
        "title": "Pending orders", "page": Paginator(orders, 50).get_page(g.get("page")), "query": params.urlencode(), "counts": counts,
        "totals": orders.aggregate(kgs=Sum("kgs"), bags=Sum("bags")),
        "can_edit": has_perm(request.user, "sales", "edit"), "can_delete": full_control(request.user)})


def order_form(request, pk=None):
    need(request, "edit")
    obj = get_object_or_404(PendingOrder, pk=pk) if pk else None
    Form = modelform_factory(PendingOrder, fields=FIELDS, formfield_callback=formfield_callback)
    form = name_dropdown(count_dropdown(style(Form(request.POST or None, instance=obj)), "count"), "name")
    if request.method == "POST" and form.is_valid():
        messages.success(request, f"Saved: {form.save()}.")
        return redirect("pending_order_list")
    return render(request, "sales/order_form.html", {"form": form, "title": f"{'Edit' if pk else 'New'} pending order"})


@require_POST
def order_delete(request, pk):
    need(request, "edit")
    if not full_control(request.user):
        raise PermissionDenied("Only the administrator can delete.")
    order = get_object_or_404(PendingOrder, pk=pk)
    label = str(order)
    order.delete()
    messages.success(request, f"Deleted: {label}.")
    return redirect("pending_order_list")
