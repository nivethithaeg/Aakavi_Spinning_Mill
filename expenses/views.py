"""Receivable, Payable and Payment / Receipt pages. Receivable = unpaid Sales Records, payable = unpaid Daily expenses
and doubling payments, both less the entries of the Payment / Receipt page (see settlement.py)."""
import datetime
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.forms import modelform_factory
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.exports import export
from core.forms import formfield_callback, style
from core.models import full_control, has_perm
from core.views import add_option, need, scope_ids
from doubling.models import DoublingRecord
from doubling.norms import name_key
from doubling.views import between_dates

from .models import ExpenseCategory, PartyName, PaymentReceipt
from .settlement import OTHER, PAYMENT, RECEIPT, balances, known_names

ZERO = Decimal("0")


def _as_of(request):
    try:
        return datetime.date.fromisoformat(request.GET.get("as_of", ""))
    except ValueError:
        return timezone.localdate()


def _age(as_of, date):
    days = (as_of - date).days
    return "Today" if days == 0 else f"{days} day{'' if days == 1 else 's'}"


def _summary(label, total, groups, bills):
    return [(label, total, f"{groups} part{'y' if groups == 1 else 'ies'} · {bills} bill{'' if bills == 1 else 's'}")]


def _render(request, title, as_of, data):
    if request.GET.get("export"):
        return export(request.GET["export"], title, data["columns"], data["rows"], f"As of {as_of:%d-%m-%Y}")
    cols = data["columns"]
    groups = data.get("header_groups")
    top, sub, i = [], [], 0
    for label, span in groups or [(None, len(cols))]:
        if label is None:
            top += [(c, 1, 2 if groups else 1) for c in cols[i:i + span]]
        else:
            top.append((label, span, 1))
            sub += cols[i:i + span]
        i += span
    rows = [(cls, [(v, links.get(k, "")) for k, v in enumerate(row)])
            for row, links, cls in zip(data["rows"], data["cell_links"], data["row_classes"])]
    return render(request, "reports/report.html", {
        "title": title, "subtitle": f"As of {as_of:%d-%m-%Y}", "data": data, "head_top": top, "head_sub": sub,
        "table_rows": rows, "filters": [dict(name="as_of", label="As of", type="date", value=as_of.isoformat())],
    })


def receivable(request):
    need(request, "accounts")
    as_of, can_edit = _as_of(request), has_perm(request.user, "sales", "edit")
    can_edit_payment = has_perm(request.user, "accounts", "edit")
    groups = {k: p.open_bills for k, p in balances(as_of)[RECEIPT].items() if p.open_bills}
    rows, links, classes, total = [], [], [], ZERO
    for n, key in enumerate(sorted(groups), 1):
        running = ZERO
        for i, b in enumerate(groups[key]):
            running += b.balance
            rows.append([n if i == 0 else "", b.name if i == 0 else "", b.date, b.label, b.amount, b.settled or "", running,
                         _age(as_of, b.date), "" if b.is_excess else b.obj.category_id])
            page, allowed = ("payment_edit", can_edit_payment) if b.is_excess else ("sales_edit", can_edit)
            links.append({3: reverse(page, args=[b.obj.pk])} if allowed else {})
            classes.append("group-first" if i == 0 else "group-more")
        total += running
    return _render(request, "Receivables", as_of, dict(
        columns=["S.No", "Name", "Invoice date", "Invoice number", "Value Rs", "Received Rs", "Balance Rs",
                 "Days since invoice", "Category"],
        rows=rows, cell_links=links, row_classes=classes,
        summary=_summary("Total receivable (Rs)", total, len(groups), len(rows)),
        notes="Sales Records marked Unpaid, less the receipts entered in Payment / Receipt (taken off the oldest bill first). "
              "A payment above the party's bills, or to a new name, is shown here as an excess. "
              "Balance = running total for each customer, so the last row is the customer's total due. A bill leaves this "
              "list when it is fully received or marked as paid."))


def payable(request):
    need(request, "accounts")
    ROLES = ExpenseCategory.PAYABLE_ROLES
    as_of, can_edit_doubling, units = _as_of(request), has_perm(request.user, "doubling", "edit"), set(scope_ids(request))
    can_edit_receipt = has_perm(request.user, "accounts", "edit")
    groups = {}
    for key, p in balances(as_of)[PAYMENT].items():
        bills = [b for b in p.open_bills if b.unit_id in units or b.unit_id is None]
        if bills:
            groups[key] = dict(name=bills[0].name, bills=bills)
    rows, links, classes, total = [], [], [], ZERO
    for n, key in enumerate(sorted(groups), 1):
        g = groups[key]
        for i, b in enumerate(g["bills"]):
            first = i == 0
            if isinstance(b.obj, DoublingRecord):
                role, url = "Doubling", reverse("doubling_edit", args=[b.obj.pk]) if can_edit_doubling else ""
            elif b.is_excess:     # received more than the bills
                role, url = "Others", reverse("payment_edit", args=[b.obj.pk]) if can_edit_receipt else ""
            else:
                role, url = b.obj.category.name, reverse("doc_detail", args=["expense", b.obj.pk])
            k = ROLES.index(role if role in ROLES else "Others")
            roles = [b.balance if i == k else "" for i in range(len(ROLES))]
            rows.append([n if first else "", g["name"] if first else "", *roles, _age(as_of, b.date), b.date, b.amount])
            links.append({k + 2: url} if url else {})
            classes.append("group-first" if first else "group-more")
            total += b.balance
    return _render(request, "Payables", as_of, dict(
        columns=["S.No", "Party name", *ROLES, "Due date", "Date", "Amount"],
        header_groups=[(None, 2), ("Roles", len(ROLES)), (None, 3)],
        rows=rows, cell_links=links, row_classes=classes,
        summary=_summary("Total payable (Rs)", total, len(groups), len(rows)),
        notes="Balance still to be paid on each bill: payments entered in Payment / Receipt are taken off the oldest bill "
              "first. Unpaid Daily expenses are shown under their category (drafts are left out), and an added category under "
              "Others. Doubling also has the payment (received kgs x job charge) from Doubling Dispatches/Received. "
              "A receipt above the customer's bills is shown under Others as an excess. "
              "Date and Amount = the date and full amount of the bill as entered (Daily expenses, Doubling)."))


# ------------------------------------------------------------------ Payment / Receipt
def payment_list(request):
    need(request, "accounts")
    g, qs = request.GET, PaymentReceipt.objects.all()
    if g.get("q", "").strip():
        qs = qs.filter(name__icontains=g["q"].strip())
    qs = between_dates(qs, g)
    if g.get("mode"):
        qs = qs.filter(mode=g["mode"])
    if g.get("type"):
        qs = qs.filter(entry_type=g["type"])
    if g.get("export"):
        return export(g["export"], "Payment / Receipt", ["Date", "Name", "Mode", "Receipt Rs", "Payment Rs"],
                      [[o.date, o.name, o.mode, o.amount if o.entry_type == RECEIPT else "",
                        o.amount if o.entry_type == PAYMENT else ""] for o in qs[:20000]])
    params = g.copy()
    params.pop("page", None)
    return render(request, "expenses/payment_list.html", {
        "title": "Payment / Receipt", "page": Paginator(qs, 50).get_page(g.get("page")), "query": params.urlencode(),
        "totals": qs.aggregate(receipt=Sum("amount", filter=Q(entry_type=RECEIPT)),
                               payment=Sum("amount", filter=Q(entry_type=PAYMENT))),
        "modes": [PaymentReceipt.BANK, PaymentReceipt.CASH], "types": [RECEIPT, PAYMENT],
        "can_edit": has_perm(request.user, "accounts", "edit"), "can_delete": full_control(request.user),
    })


def payment_form(request, pk=None):
    need(request, "accounts", "edit")
    obj = get_object_or_404(PaymentReceipt, pk=pk) if pk else None
    groups = balances(exclude=pk)
    names = known_names(*groups.values())
    if obj:
        names[name_key(obj.name)] = obj.name
    Form = modelform_factory(PaymentReceipt, fields=["name", "date", "mode", "entry_type", "amount"],
                             formfield_callback=formfield_callback)
    Form.base_fields["name"] = forms.ChoiceField(choices=[("", "---------")] + [(n, n) for n in names.values()])
    form = style(Form(request.POST or None, instance=obj))
    if request.method == "POST" and form.is_valid():
        rec = form.save()
        now = balances()
        party = now[rec.entry_type][name_key(rec.name)]
        excess = sum(b.balance for b in now[OTHER[rec.entry_type]][name_key(rec.name)].bills if b.obj == rec)
        word = "receive" if rec.entry_type == RECEIPT else "pay"
        text = f"Saved: {rec}. Balance to {word}: Rs {party.balance:,.2f}."
        if excess:
            page = "Payable" if rec.entry_type == RECEIPT else "Receivable"
            text += f" Rs {excess:,.2f} is more than the bills, so it is added to {page}."
        messages.success(request, text)
        return redirect("payment_list")
    pending = {name: {kind: {"total": str(g[key].balance), "bill": g[key].open_bills[0].label,
                              "first": str(g[key].open_bills[0].balance)}
                       for kind, g in groups.items() if key in g and g[key].open_bills} for key, name in names.items()}
    return render(request, "expenses/payment_form.html", {
        "form": form, "balances": pending, "title": f"{'Edit' if pk else 'New'} Payment / Receipt"})


@require_POST
def payment_delete(request, pk):
    need(request, "accounts", "edit")
    if not full_control(request.user):
        raise PermissionDenied("Only the owner or administrator can delete.")
    rec = get_object_or_404(PaymentReceipt, pk=pk)
    label = str(rec)
    rec.delete()
    messages.success(request, f"Deleted: {label}.")
    return redirect("payment_list")


@require_POST
def payment_name_add(request):
    need(request, "accounts", "edit")
    name = known_names(*balances().values()).get(name_key(request.POST.get("name", "")))
    return JsonResponse({"id": name, "name": name}) if name else add_option(request, PartyName)


@require_POST
def category_add(request):
    """"+ Add" beside the category of a daily expense. Payable shows new ones under Others."""
    need(request, "expenses", "edit")
    name = " ".join(request.POST.get("name", "").split())
    if not name or len(name) > 60:
        return JsonResponse({"error": "Enter a name (up to 60 characters)."}, status=400)
    same = ExpenseCategory.objects.filter(name__iexact=name)
    cat = same.filter(active=True).first() or same.first() or ExpenseCategory.objects.create(group="OTHER", name=name)
    if not cat.active:
        cat.active = True
        cat.save()
    return JsonResponse({"id": cat.pk, "name": str(cat)})
