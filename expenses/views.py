"""Receivable, Payable and Payment / Receipt pages. Receivable = unpaid Sales Records, payable = unpaid Daily expenses
and doubling payments, both less the entries of the Payment / Receipt page (see settlement.py)."""
import datetime
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Count, F, Q, Sum
from django.forms import modelform_factory
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from urllib.parse import urlencode
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.exports import export
from core.forms import formfield_callback, style
from core.grouping import by_name, grouped_page, matcher, name_options, only_name
from core.models import HiddenOption, full_control, has_perm
from core.views import add_option, delete_option, need, rename_option, scope_ids
from doubling.models import DoublingRecord
from doubling.norms import name_key
from doubling.views import between_dates
from sales.models import SalesCategory, SalesRecord

from .models import CashTransfer, CurrentBalance, ExpenseCategory, PartyName, PaymentReceipt
from .settlement import OTHER, PAYMENT, RECEIPT, balances, known_names, payable_roles, role_of
from purchase.models import PurchaseCategory, PurchaseOrder

ZERO = Decimal("0")


def _as_of(request):
    try:
        return datetime.date.fromisoformat(request.GET.get("as_of", ""))
    except ValueError:
        return timezone.localdate()


def _day(request, name):
    try:
        return datetime.date.fromisoformat(request.GET.get(name, ""))
    except ValueError:
        return None


def _age(as_of, date):
    days = (as_of - date).days
    return "Today" if days == 0 else f"{days} day{'' if days == 1 else 's'}"


DUE_DAYS = {"15": "Above 15 days", "30": "Above 30 days"}


def _due_filter(request, as_of, label="Due days"):
    """The Due days filter (Above 15 days, Above 30 days): days from the bill's date to `as_of`, as in the list. Gives
    the filter and the test for a bill's date (None: every bill)."""
    value = request.GET.get("due", "")
    field = dict(name="due", label=label, type="select", value=value if value in DUE_DAYS else "", options=list(DUE_DAYS.items()))
    if value not in DUE_DAYS:
        return field, None
    days = int(value)
    return field, lambda date: (as_of - date).days > days


def _summary(label, total, groups, bills):
    return [(label, total, f"{groups} part{'y' if groups == 1 else 'ies'} · {bills} bill{'' if bills == 1 else 's'}")]


TABLE_LOOK = {"Material payable": ("bi-box-seam", "amber"), "Packaging material": ("bi-bag", "teal"), "Conversion": ("bi-arrow-repeat", "blue"),
              "Doubling": ("bi-arrow-left-right", "violet"), "Spares": ("bi-tools", "red"), "Others": ("bi-three-dots", "indigo"),
              "Payment / Receipt": ("bi-cash-stack", "teal"), PurchaseCategory.SINGLE_YARN: ("bi-record-circle", "indigo"),
              PurchaseCategory.DOUBLE_YARN: ("bi-vinyl", "violet")}      # title of a table -> its icon and colour


def _cards(data, bills, as_of):
    """The cards above the table: the summary and, for a list of open `bills` [(date, balance)], how old they are, with
    the days of the Due days filter."""
    looks = [("indigo", "bi-wallet2"), ("teal", "bi-receipt")]
    cards = [dict(label=label, value=value, sub=sub, tone=tone, icon=icon) for (label, value, sub), (tone, icon) in zip(data["summary"], looks)]
    if bills is None:
        return cards
    for label, tone, icon, low, high in (("Up to 15 days", "teal", "bi-check-circle", None, 15), ("16 to 30 days", "amber", "bi-clock", 15, 30),
                                         ("Above 30 days", "red", "bi-exclamation-triangle", 30, None)):
        found = [left for day, left in bills if (low is None or (as_of - day).days > low) and (high is None or (as_of - day).days <= high)]
        cards.append(dict(label=f"{label} (Rs)", value=sum(found, ZERO), sub=f"{len(found)} bill{'' if len(found) == 1 else 's'}", tone=tone, icon=icon))
    return cards


def _with_sections(data, rows, heading):
    """`rows` with a heading row put before the rows that start a section (data["sections"]: [(row index, label)])."""
    out, starts = [], dict(data.get("sections") or ())
    for i, row in enumerate(rows):
        if i in starts:
            out.append(heading(starts[i]))
        out.append(row)
    return out


def _render(request, title, as_of, data, keep=None, filters=None, subtitle=None, bills=None):
    """`filters`: the date inputs of the page (default: As of); `subtitle`: the period shown under the title;
    `bills`: the open bills of the list, for the cards."""
    subtitle = subtitle or f"As of {as_of:%d-%m-%Y}"
    if request.GET.get("export"):
        rows = _with_sections(data, data["rows"], lambda label: [label] + [""] * (len(data["columns"]) - 1))
        return export(request.GET["export"], title, data["columns"], rows, subtitle)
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
    rows = _with_sections(data, [(cls, [(v, links.get(k, "")) for k, v in enumerate(row)])
                                 for row, links, cls in zip(data["rows"], data["cell_links"], data["row_classes"])],
                          lambda label: ("section", [(label, "")]))
    for t in data.get("tables") or ():
        t["icon"], t["tone"] = TABLE_LOOK.get(t["title"], ("bi-list-ul", "blue"))
    return render(request, "reports/report.html", {
        "cards": _cards(data, bills, as_of),
        "title": title, "subtitle": subtitle, "data": data, "head_top": top, "head_sub": sub,
        "table_rows": rows, "filters": [*(filters or [dict(name="as_of", label="As of", type="date", value=as_of.isoformat())]),
                                        *(dict(name=k, label="", type="hidden", value=v) for k, v in (keep or {}).items())],
    })


def _name_filter(request, names, label="Name"):
    """The Name filter of Receivables / Payables (type a letter: the matching names are listed), and the test for the
    names to show (None: all names)."""
    options, typed = name_options(names), " ".join(request.GET.get("name", "").split())
    match = matcher(name_key(typed), options) if typed else None
    return dict(name="name", label=label, type="suggest", value=typed, options=options, suggest_id="suggest-name"), match


def receivable(request):
    need(request, "accounts")
    as_of, can_edit = _as_of(request), has_perm(request.user, "sales", "edit")
    can_edit_payment = has_perm(request.user, "accounts", "edit")
    groups = {k: p.open_bills for k, p in balances(as_of)[RECEIPT].items() if p.open_bills}
    name_field, match = _name_filter(request, (bills[0].name for bills in groups.values()))
    if match:
        groups = {k: bills for k, bills in groups.items() if match(bills[0].name)}
    due_field, overdue = _due_filter(request, as_of, "Due Date")
    if overdue:     # only the bills older than the days chosen
        groups = {k: [b for b in bills if overdue(b.date)] for k, bills in groups.items()}
        groups = {k: bills for k, bills in groups.items() if bills}
    categories = list(SalesCategory.objects.values_list("name", flat=True))
    category = request.GET.get("category", "")
    if category in categories:      # the Category filter: the bills of that sales category (an excess has none)
        groups = {k: [b for b in bills if not b.is_excess and b.obj.category_id == category] for k, bills in groups.items()}
        groups = {k: bills for k, bills in groups.items() if bills}
    category_field = dict(name="category", label="Category", type="select", value=category if category in categories else "",
                          options=[(c, c) for c in categories])
    rows, links, classes, total = [], [], [], ZERO
    for n, key in enumerate(sorted(groups), 1):
        running = ZERO
        for i, b in enumerate(groups[key]):
            running += b.balance
            rows.append([n if i == 0 else "", b.name if i == 0 else "", b.date, _age(as_of, b.date), b.label, b.amount,
                         b.settled or "", running, "" if b.is_excess else b.obj.category_id])
            page, allowed = ("payment_edit", can_edit_payment) if b.is_excess else ("sales_edit", can_edit)
            link = {1: f"{reverse('receivable_party')}?{urlencode({'name': b.name, 'as_of': as_of})}"} if i == 0 else {}
            links.append({**link, 4: reverse(page, args=[b.obj.pk])} if allowed else link)
            classes.append("group-first" if i == 0 else "group-more")
        total += running
    return _render(request, "Receivables", as_of, dict(
        columns=["S.No", "Name", "Invoice date", "Due Date", "Invoice number", "Value Rs", "Received Rs", "Balance Rs",
                 "Category"],
        rows=rows, cell_links=links, row_classes=classes,
        summary=_summary("Total receivable (Rs)", total, len(groups), len(rows)),
        notes="Sales Records marked Unpaid, less the receipts entered in Payment / Receipt (taken off the oldest bill first). "
              "A payment above the party's bills, or to a new name, is shown here as an excess. "
              "Balance = running total for each customer, so the last row is the customer's total due. A bill leaves this "
              "list when it is fully received or marked as paid. Click a name for all its entries from the first one."),
        filters=[name_field, category_field, due_field, dict(name="as_of", label="As of", type="date", value=as_of.isoformat())],
        bills=[(b.date, b.balance) for found in groups.values() for b in found])


def _party_entries(request, key, as_of):
    """Every entry of a name, both sides: (date, order, pk, entry, reference, link, receivable change, note).
    The change is what the entry adds to what the party owes us (a bill we owe them takes off)."""
    from .models import Expense
    from .settlement import LIVE
    units = set(scope_ids(request))
    can = {m: has_perm(request.user, m, "edit") for m in ("sales", "accounts", "doubling")}
    out = []
    for s in SalesRecord.objects.filter(date__lte=as_of):
        if name_key(s.name) == key:
            link = reverse("sales_edit", args=[s.pk]) if can["sales"] else ""
            out.append((s.date, 0, s.pk, "Sale", s.invoice, link, s.total_amount, s.category_id))
            if s.payment_terms_status == SalesRecord.PAID and s.total_amount > s.adjusted_amount:
                # marked as paid on the Sales Record: the part not received through Payment / Receipt
                out.append((s.date, 1, s.pk, "Sale marked as paid", s.invoice, link, s.adjusted_amount - s.total_amount, ""))
    for x in Expense.objects.filter(status__in=LIVE, date__lte=as_of, unit__pk__in=units).select_related("category"):
        if name_key(x.payee) == key:
            ref, link = x.bill_no or x.doc_no, reverse("doc_detail", args=["expense", x.pk])
            out.append((x.date, 0, x.pk, "Daily expense", ref, link, -x.amount, x.category.name))
            if x.payment_status != "UNPAID" and x.amount > x.adjusted_amount:
                out.append((x.date, 1, x.pk, "Expense marked as paid", ref, link, x.amount - x.adjusted_amount, ""))
    for dr in DoublingRecord.objects.filter(payment__gt=0, date__lte=as_of, unit__pk__in=units):
        if name_key(dr.name) == key:
            out.append((dr.date, 0, dr.pk, "Doubling", f"DC {dr.dc_no}", reverse("doubling_edit", args=[dr.pk]) if can["doubling"] else "",
                        -dr.payment, f"{dr.received_kgs.normalize():f} kgs"))
    for po in PurchaseOrder.objects.filter(total_payment__gt=0, date__lte=as_of, unit__pk__in=units):
        if name_key(po.supplier_id) == key:
            out.append((po.date, 0, po.pk, f"Purchase ({po.category_id})", po.invoice_number,
                        reverse("purchase_edit", args=[po.pk]) if has_perm(request.user, "purchase", "edit") else "",
                        -po.total_payment, f"{po.quantity.normalize():f} {po.item_id}"))
    for pr in PaymentReceipt.objects.filter(date__lte=as_of):
        if name_key(pr.name) == key:
            out.append((pr.date, 2, pr.pk, pr.entry_type, pr.mode, reverse("payment_edit", args=[pr.pk]) if can["accounts"] else "",
                        pr.amount if pr.entry_type == PAYMENT else -pr.amount, ""))
    return sorted(out, key=lambda e: (e[0], e[1], e[3], e[2]))


def _statement(request, side):
    """Statement of one name from its first entry up to the date: sales, receipts, payments, Daily expenses and
    Doubling payments together, with the balance after each entry. `side` RECEIPT: the balance is what the party owes us;
    PAYMENT: what we owe the party."""
    need(request, "accounts")
    as_of, key, name = _as_of(request), name_key(request.GET.get("name", "")), request.GET.get("name", "").strip()
    sign = 1 if side == RECEIPT else -1
    rows, links, balance = [], [], ZERO
    for n, (day, _, _, entry, ref, link, change, note) in enumerate(_party_entries(request, key, as_of), 1):
        change *= sign
        balance += change
        rows.append([n, day, entry, ref, change if change > 0 else "", -change if change < 0 else "", balance, note])
        links.append({3: link} if link else {})
    due = balances(as_of)[side].get(key)
    receivable = side == RECEIPT
    data = dict(
        columns=["S.No", "Date", "Entry", "Invoice / bill / mode", "Sale / paid Rs" if receivable else "Bill / received Rs",
                 "Received / bill Rs" if receivable else "Paid / sale Rs", "Balance Rs", "Category / kgs"],
        rows=rows, cell_links=links, row_classes=[""] * len(rows),
        totals=["", "", "Total", "", sum((r[4] or ZERO for r in rows), ZERO), sum((r[5] or ZERO for r in rows), ZERO),
                balance, ""],
        summary=[("Balance (Rs)", balance, f"{len(rows)} entr{'y' if len(rows) == 1 else 'ies'}"),
                 ("Receivable now (Rs)" if receivable else "Payable now (Rs)", due.balance if due else ZERO,
                  f"as on the {'Receivables' if receivable else 'Payables'} page")],
        notes="Every entry of this name, from the first one, in date order: Sales Records, Daily expenses (drafts left out), "
              "Doubling payments, Purchase orders and Payment / Receipt. A bill marked as paid takes off what was not settled through Payment / "
              "Receipt. Balance = " + ("what the party owes us after that entry (below 0: we owe them)." if receivable
                                       else "what we owe the party after that entry (below 0: they owe us)."))
    if request.GET.get("export"):
        return export(request.GET["export"], f"Statement - {name}", data["columns"], rows, f"Up to {as_of:%d-%m-%Y}")
    return _render(request, f"Statement · {name}", as_of, data, keep={"name": name})


def receivable_party(request):
    return _statement(request, RECEIPT)


def payable(request):
    need(request, "accounts")
    ROLES = payable_roles()
    # From / To: the bills dated in the period, with what is still to be paid on them on the To date
    date_from = _day(request, "date_from")
    as_of = _day(request, "date_to") or _day(request, "as_of") or timezone.localdate()
    can_edit_doubling, units = has_perm(request.user, "doubling", "edit"), set(scope_ids(request))
    can_edit_receipt = has_perm(request.user, "accounts", "edit")
    groups = {}
    for key, p in balances(as_of)[PAYMENT].items():
        bills = [b for b in p.open_bills if (b.unit_id in units or b.unit_id is None) and not (date_from and b.date < date_from)]
        if bills:
            groups[key] = dict(name=bills[0].name, bills=bills)
    name_field, match = _name_filter(request, (g["name"] for g in groups.values()), "Party name")
    if match:
        groups = {k: g for k, g in groups.items() if match(g["name"])}
    # by role (Material payable, the Purchase categories, Conversion, Doubling, Spares, Others), then by party
    can_edit_purchase = has_perm(request.user, "purchase", "edit")
    found = []
    for key, g in groups.items():
        for order, b in enumerate(g["bills"]):
            if isinstance(b.obj, DoublingRecord):
                url = reverse("doubling_edit", args=[b.obj.pk]) if can_edit_doubling else ""
            elif isinstance(b.obj, PurchaseOrder):
                url = reverse("purchase_edit", args=[b.obj.pk]) if can_edit_purchase else ""
            elif b.is_excess:     # received more than the bills
                url = reverse("payment_edit", args=[b.obj.pk]) if can_edit_receipt else ""
            else:
                url = reverse("doc_detail", args=["expense", b.obj.pk])
            found.append((ROLES.index(role_of(b, ROLES)), key, order, g["name"], b, url))
    found.sort(key=lambda f: f[:3])
    kind = request.GET.get("type", "")
    if kind in ROLES:       # the Type filter: one role only
        found = [f for f in found if ROLES[f[0]] == kind]
    due_field, overdue = _due_filter(request, as_of, "Due Days")
    if overdue:             # the Due Days filter: only the bills older than the days chosen
        found = [f for f in found if overdue(f[4].date)]
    rows, links, classes, sections, tables, total, n, last = [], [], [], [], [], ZERO, 0, None
    for k, key, _, name, b, url in found:
        if last is None or k != last[0]:       # each role in a table of its own, with its total
            role_total = sum((f[4].balance for f in found if f[0] == k), ZERO)
            sections.append((len(rows), f"{ROLES[k]} · Rs {role_total:,.2f}"))
            tables.append(dict(title=ROLES[k], total=role_total, parties=0, rows=[],
                               columns=[("S.No", True), ("Party name", False), ("Date", False), ("Due Days", False),
                                        (f"{ROLES[k]} Rs", True), ("Total Balance", True)]))
        first = (k, key) != last
        if first:
            n, last, running = n + 1, (k, key), ZERO
            tables[-1]["parties"] += 1
        running += b.balance        # Total Balance: running total of the party's bills in this role
        roles = [b.balance if i == k else "" for i in range(len(ROLES))]
        rows.append([n if first else "", name if first else "", b.date, _age(as_of, b.date), *roles, running])
        link = {1: f"{reverse('payable_party')}?{urlencode({'name': name, 'as_of': as_of})}"} if first else {}
        links.append({**link, k + 4: url} if url else link)
        classes.append("group-first" if first else "group-more")
        tables[-1]["rows"].append(("group-first" if first else "group-more", [
            (tables[-1]["parties"] if first else "", ""), (name if first else "", link.get(1, "")), (b.date, ""), (_age(as_of, b.date), ""),
            (b.balance, url), (running, "")]))
        total += b.balance
    for t in tables:
        t["sub"] = f"· {t['parties']} part{'y' if t['parties'] == 1 else 'ies'} · {len(t['rows'])} bill{'' if len(t['rows']) == 1 else 's'}"
        t["totals"] = ["Total", "", "", "", t["total"], ""]
    return _render(request, "Payables", as_of, dict(
        columns=["S.No", "Party name", "Date", "Due Days", *ROLES, "Total Balance"],
        header_groups=[(None, 4), ("Roles", len(ROLES)), (None, 1)],
        rows=rows, cell_links=links, row_classes=classes,
        summary=_summary("Total payable (Rs)", total, len({f[1] for f in found}), len(rows)), sections=sections, tables=tables,
        notes="Balance still to be paid on each bill: payments entered in Payment / Receipt are taken off the oldest bill "
              "first. Unpaid Daily expenses are shown under their category (drafts are left out), and an added category under "
              "Others. Doubling also has the payment (received kgs x job charge) from Doubling Dispatches/Received, and each "
              "Purchase order the total payment to the supplier, in a table of its Purchase category. "
              "A receipt above the customer's bills is shown under Others as an excess. "
              "Date (next to the party name) = the date of the bill as entered (Daily expenses, Doubling). "
              "Total Balance = running total for each party, so the party's last row is its total payable. "
              "Rows follow the roles: Material payable first, then Conversion, Doubling, Spares and Others, each by party name. "
              "From / To: the bills dated in that period, with what is left to pay on them on the To date. "
              "Click a name for all its entries from the first one."),
        filters=[name_field, dict(name="type", label="Type", type="select", value=kind if kind in ROLES else "",
                                  options=[(r, r) for r in ROLES]), due_field,
                 dict(name="date_from", label="From", type="date", value=date_from.isoformat() if date_from else ""),
                 dict(name="date_to", label="To", type="date", value=as_of.isoformat())],
        subtitle=f"From {date_from:%d-%m-%Y} to {as_of:%d-%m-%Y}" if date_from else f"Up to {as_of:%d-%m-%Y}",
        bills=[(f[4].date, f[4].balance) for f in found])


def payable_party(request):
    """Statement of one party we pay, from its first entry up to the date: a table for each role (Material payable,
    Conversion, Doubling, Spares, Others) with every bill, what was paid on it and what is left, then a table of the
    Payment / Receipt entries. Paid on a bill follows the Payables page: payments are taken off the oldest bill first."""
    from .models import Expense
    from .settlement import LIVE
    need(request, "accounts")
    ROLES = payable_roles()
    as_of, key, name = _as_of(request), name_key(request.GET.get("name", "")), request.GET.get("name", "").strip()
    units = set(scope_ids(request))
    party = balances(as_of)[PAYMENT].get(key)
    open_bills = {(type(b.obj), b.obj.pk): b for b in party.bills} if party else {}
    can_doubling, can_payment = has_perm(request.user, "doubling", "edit"), has_perm(request.user, "accounts", "edit")
    found = {r: [] for r in ROLES}     # role -> [(date, pk, bill no, link, amount, balance, status)]

    def left(obj, amount, marked_paid):
        """What is still to be paid on a bill: as on the Payables page; nothing once it is marked as paid."""
        b = open_bills.get((type(obj), obj.pk))
        return ZERO if marked_paid or b is None or b.closed else b.balance

    for x in Expense.objects.filter(status__in=LIVE, date__lte=as_of, unit__pk__in=units).select_related("category"):
        if name_key(x.payee) == key:
            paid_marked = x.payment_status != "UNPAID"
            role = x.category.name if x.category.name in ROLES else "Others"
            found[role].append((x.date, x.pk, x.bill_no or x.doc_no, reverse("doc_detail", args=["expense", x.pk]), x.amount,
                                left(x, x.amount, paid_marked), "Marked as paid" if paid_marked else ""))
    for d in DoublingRecord.objects.filter(payment__gt=0, date__lte=as_of, unit__pk__in=units):
        if name_key(d.name) == key:
            found["Doubling"].append((d.date, d.pk, f"DC {d.dc_no}", reverse("doubling_edit", args=[d.pk]) if can_doubling else "",
                                      d.payment, left(d, d.payment, False), ""))
    for po in PurchaseOrder.objects.filter(total_payment__gt=0, date__lte=as_of, unit__pk__in=units):
        if name_key(po.supplier_id) == key:
            role = po.category_id if po.category_id in ROLES else "Others"
            found[role].append((po.date, po.pk, po.invoice_number,
                                reverse("purchase_edit", args=[po.pk]) if has_perm(request.user, "purchase", "edit") else "",
                                po.total_payment, left(po, po.total_payment, False), ""))
    for b in (party.bills if party else []):
        if b.is_excess:      # received more than the bills: money we owe the party
            found["Others"].append((b.date, b.obj.pk, b.label, reverse("payment_edit", args=[b.obj.pk]) if can_payment else "",
                                    b.amount, b.balance, ""))
    columns = ["S.No", "Date", "Bill no.", "Amount Rs", "Paid Rs", "Balance Rs", "Status"]
    rows, links, sections, tables = [], [], [], []
    for role in ROLES:
        bills = sorted(found[role])
        if not bills:
            continue
        sections.append((len(rows), role))
        t = dict(title=role, columns=[(c, c.endswith("Rs") or c == "S.No") for c in columns], rows=[])
        for n, (day, _, ref, link, amount, balance, status) in enumerate(bills, 1):
            status = status or ("Paid" if balance == 0 else "Part paid" if balance < amount else "Unpaid")
            row = [n, day, ref, amount, amount - balance, balance, status]
            rows.append(row)
            links.append({2: link} if link else {})
            t["rows"].append(("", [(v, link if i == 2 else "") for i, v in enumerate(row)]))
        t["total"] = sum((b[5] for b in bills), ZERO)
        t["sub"] = f"to pay · {len(bills)} bill{'' if len(bills) == 1 else 's'}"
        t["totals"] = ["Total", "", "", sum((b[4] for b in bills), ZERO), sum((b[4] - b[5] for b in bills), ZERO), t["total"], ""]
        tables.append(t)
    entries = sorted((pr.date, pr.pk, pr) for pr in PaymentReceipt.objects.filter(date__lte=as_of) if name_key(pr.name) == key)
    if entries:
        sections.append((len(rows), "Payment / Receipt"))
        t = dict(title="Payment / Receipt", total=None, sub=f"{len(entries)} entr{'y' if len(entries) == 1 else 'ies'}", rows=[],
                 columns=[("S.No", True), ("Date", False), ("Entry", False), ("Paid Rs", True), ("Received Rs", True), ("Mode", False)])
        for n, (day, _, pr) in enumerate(entries, 1):
            link = reverse("payment_edit", args=[pr.pk]) if can_payment else ""
            paid = pr.entry_type == PAYMENT
            row = [n, day, pr.entry_type, pr.amount if paid else "", "" if paid else pr.amount, pr.mode]
            rows.append([n, day, pr.entry_type, pr.amount, "", "", pr.mode])     # in the columns of the bills, for the export
            links.append({2: link} if link else {})
            t["rows"].append(("", [(v, link if i == 2 else "") for i, v in enumerate(row)]))
        t["totals"] = ["Total", "", "", sum((e[2].amount for e in entries if e[2].entry_type == PAYMENT), ZERO),
                       sum((e[2].amount for e in entries if e[2].entry_type != PAYMENT), ZERO), ""]
        tables.append(t)
    due = party.balance if party else ZERO
    data = dict(columns=columns, rows=rows, cell_links=links, row_classes=[""] * len(rows), sections=sections, tables=tables,
                summary=[("Payable now (Rs)", due, "as on the Payables page"),
                         ("Bills (Rs)", sum((b[4] for bills in found.values() for b in bills), ZERO),
                          f"{sum(len(b) for b in found.values())} bills from the first one")],
                notes="Every bill of this name from the first one, a table for each role, then the Payment / Receipt entries. "
                      "Paid = taken off the bill by the payments (oldest bill first, as on the Payables page), or the bill "
                      "was marked as paid. Balance = what is still to be paid on it.")
    if request.GET.get("export"):
        return _render(request, f"Statement - {name}", as_of, data)
    return _render(request, f"Statement · {name}", as_of, data, keep={"name": name})


# ------------------------------------------------------------------ Payment / Receipt
def balance_breakdown(saved):
    """The current Bank Transfer and Cash balance: the amount the administrator entered, plus the receipts and the
    paid Sales Records, less the payments and the paid Daily expenses, of each mode. Only entries dated on or after the day it was entered count:
    the entered amount already holds what came before."""
    modes = [PaymentReceipt.BANK, PaymentReceipt.CASH]
    since = timezone.localtime(saved.entered_at).date()

    def by_mode(qs, amount):
        got = dict(qs.filter(date__gte=since).order_by().values("mode").annotate(s=Sum(amount)).values_list("mode", "s"))
        return [got.get(m) or Decimal(0) for m in modes]

    entries = PaymentReceipt.objects.all()
    receipts = by_mode(entries.filter(entry_type=RECEIPT), "amount")
    # a paid sale counts for the part not already received through a Receipt (adjusted_amount), as in the ledger
    sales = by_mode(SalesRecord.objects.filter(payment_terms_status=SalesRecord.PAID), F("total_amount") - F("adjusted_amount"))
    payments = by_mode(entries.filter(entry_type=PAYMENT), "amount")
    # paid Daily expenses: Cash off Cash, every other mode (bank transfer, cheque, UPI, card) off Bank Transfer;
    # the part not already paid through a Payment entry (adjusted_amount), as in the ledger
    from .models import Expense
    from .settlement import LIVE
    paid = Expense.objects.filter(payment_status="PAID", status__in=LIVE, date__gte=since).order_by()
    net = Sum(F("amount") - F("adjusted_amount"))
    cash_out = paid.filter(payment_mode="CASH").aggregate(s=net)["s"] or Decimal(0)
    bank_out = paid.exclude(payment_mode="CASH").aggregate(s=net)["s"] or Decimal(0)
    expenses = [bank_out, cash_out]
    entered = [saved.bank_transfer, saved.cash]
    rows = [(f"Entered balance ({since:%d-%m-%Y})", "", entered), ("Receipts", "+", receipts),
            ("Sales Records - Paid", "+", sales), ("Payments", "-", payments), ("Daily expenses - Paid", "-", expenses)]
    total = [e + r + s - p - x for e, r, s, p, x in zip(entered, receipts, sales, payments, expenses)]
    no_mode = SalesRecord.objects.filter(payment_terms_status=SalesRecord.PAID, mode="", date__gte=since).count()
    inflow = [r + s for r, s in zip(receipts, sales)]
    outflow = [p + x for p, x in zip(payments, expenses)]
    mix = None      # share of Bank and of Cash in the balance, for the bar; no share to show when one is below zero
    if min(total) >= 0 and sum(total) > 0:
        bank = round(total[0] * 100 / sum(total), 1)
        mix = [bank, 100 - bank]
    return {"since": since, "rows": rows, "total": total, "inflow": inflow, "outflow": outflow, "mix": mix,
            "sales_without_mode": no_mode}


def current_balance(request, transfer_form=None):
    """Bank Transfer and Cash balance: entered once, by the administrator only; then read-only for everyone,
    with receipts and paid sales added and payments and paid expenses taken off (balance_breakdown)."""
    need(request, "accounts")
    saved = CurrentBalance.objects.first()
    data = balance_breakdown(saved) if saved else None
    if request.GET.get("export"):
        cols = ["", "Bank Rs", "Cash Rs"]
        if not data:
            return export(request.GET["export"], "Current balance", cols, [], "Not entered yet")
        rows = [[f"{sign} {label}".strip(), *vals] for label, sign, vals in data["rows"]] + [["Current balance", *data["total"]]]
        return export(request.GET["export"], "Current balance", cols, rows, f"As on {timezone.localdate():%d-%m-%Y}")
    can_enter = saved is None and full_control(request.user)
    Form = modelform_factory(CurrentBalance, fields=["bank_transfer", "cash_ho", "cash_mill"], formfield_callback=formfield_callback)
    if request.method == "POST" and transfer_form is None:
        if not can_enter:
            raise PermissionDenied("The current balance is already entered." if saved else
                                   "Only the administrator can enter the current balance.")
        form = style(Form(request.POST))
        if form.is_valid():
            obj = form.save(commit=False)
            obj.entered_by = request.user
            obj.save()
            messages.success(request, "Current balance saved. It cannot be changed now.")
            return redirect("current_balance")
    else:
        form = style(Form(instance=saved))
    if not can_enter:
        for f in form.fields.values():
            f.disabled = True
    return render(request, "expenses/current_balance.html",
                  {"title": "Current balance", "form": form, "saved": saved, "can_enter": can_enter, "data": data,
                   "today": timezone.localdate(), **_transfer_context(request, transfer_form)})


TransferForm = modelform_factory(CashTransfer, fields=["date", "from_place", "to_place", "amount"], formfield_callback=formfield_callback)


def _transfer_context(request, form=None):
    """The Transfer box and its history on the Current balance page."""
    can_edit = has_perm(request.user, "accounts", "edit")
    return {"transfer_form": form or style(TransferForm()), "transfers": CashTransfer.objects.select_related("entered_by")[:200],
            "can_transfer": can_edit, "can_delete_transfer": can_edit and full_control(request.user),
            "transfer_open": form is not None}


@require_POST
def cash_transfer(request):
    """Transfer box: cash from HO to the Mill or from the Mill to HO."""
    need(request, "accounts", "edit")
    form = style(TransferForm(request.POST))
    if form.is_valid():
        rec = form.save(commit=False)
        rec.entered_by = request.user
        rec.save()
        messages.success(request, f"Saved: {rec}.")
        return redirect(reverse("current_balance") + "#transfers")
    return current_balance(request, transfer_form=form)    # shows the errors, Transfer box open


@require_POST
def cash_transfer_delete(request, pk):
    need(request, "accounts", "edit")
    if not full_control(request.user):
        raise PermissionDenied("Only the owner or administrator can delete.")
    rec = get_object_or_404(CashTransfer, pk=pk)
    label = str(rec)
    rec.delete()
    messages.success(request, f"Deleted: {label}.")
    return redirect(reverse("current_balance") + "#transfers")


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
    qs = only_name(qs, "name", request)
    if g.get("export"):
        return export(g["export"], "Payment / Receipt", ["Date", "Name", "Mode", "Receipt Rs", "Payment Rs"],
                      [[o.date, o.name, o.mode_label, o.amount if o.entry_type == RECEIPT else "",
                        o.amount if o.entry_type == PAYMENT else ""] for o in by_name(qs, "name", oldest_first=bool(g.get("name")))[:20000]])
    params = g.copy()
    params.pop("page", None)
    totals = qs.aggregate(receipt=Sum("amount", filter=Q(entry_type=RECEIPT)), payment=Sum("amount", filter=Q(entry_type=PAYMENT)),
                          receipts=Count("id", filter=Q(entry_type=RECEIPT)), payments=Count("id", filter=Q(entry_type=PAYMENT)))
    received, paid = totals["receipt"] or ZERO, totals["payment"] or ZERO

    def entries(n):
        return f"{n} entr{'y' if n == 1 else 'ies'}"
    return render(request, "expenses/payment_list.html", {
        "title": "Payment / Receipt", "page": grouped_page(qs, "name", g.get("page"), oldest_first=bool(g.get("name"))), "query": params.urlencode(),
        "totals": totals, "cards": [
            dict(label="Received (Rs)", value=received, sub=entries(totals["receipts"]), tone="teal", icon="bi-arrow-down-left"),
            dict(label="Paid (Rs)", value=paid, sub=entries(totals["payments"]), tone="red", icon="bi-arrow-up-right"),
            dict(label="Received less paid (Rs)", value=received - paid, sub="of the entries listed", tone="indigo", icon="bi-wallet2")],
        "modes": [PaymentReceipt.BANK, PaymentReceipt.CASH], "types": [RECEIPT, PAYMENT],
        "can_edit": has_perm(request.user, "accounts", "edit"), "can_delete": full_control(request.user),
    })


def payment_form(request, pk=None):
    need(request, "accounts", "edit")
    obj = get_object_or_404(PaymentReceipt, pk=pk) if pk else None
    groups = balances(exclude=pk)
    from core.names import all_names
    hidden = {name_key(n) for n in HiddenOption.values(PartyName)}
    names = {k: v for k, v in {**all_names(), **known_names(*groups.values())}.items() if k not in hidden}
    if obj:
        names[name_key(obj.name)] = obj.name
    Form = modelform_factory(PaymentReceipt, fields=["name", "date", "mode", "cash_at", "entry_type", "amount"],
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
    """"+ Add" beside the name: the one name list of every page (core.names)."""
    from core.names import name_add
    need(request, "accounts", "edit")
    if request.POST.get("delete"):
        return hide_payment_name(request)
    name = known_names(*balances().values()).get(name_key(request.POST.get("name", "")))
    if name:
        HiddenOption.objects.filter(model=PartyName._meta.label, value__iexact=name).delete()
        return JsonResponse({"id": name, "name": name, "existing": True})
    return name_add(request)


def hide_payment_name(request):
    """The names come from bills and payments too, so a deleted name only leaves the dropdown."""
    from core.models import HiddenOption
    from core.views import _option_check
    error = _option_check(request)
    if error:
        return error
    name = " ".join(request.POST.get("value", "").split())
    if not name:
        return JsonResponse({"error": "Choose the name first."}, status=400)
    PartyName.objects.filter(name__iexact=name).delete()
    used = name_key(name) in known_names(*balances().values())     # still on a bill or a payment
    if used:
        HiddenOption.objects.update_or_create(model=PartyName._meta.label, value=name, defaults={
            "reason": request.POST["change_reason"].strip(), "hidden_by": request.user})
    return JsonResponse({"deleted": request.POST.get("value"), "hidden": used, "name": name})


@require_POST
def category_add(request):
    """"+ Add" beside the category of a daily expense. Payable shows new ones under Others."""
    need(request, "expenses", "edit")
    if request.POST.get("delete"):
        return delete_option(request, ExpenseCategory, "pk")
    if request.POST.get("rename"):
        return rename_option(request, ExpenseCategory, "pk")
    name = " ".join(request.POST.get("name", "").split())
    if not name or len(name) > 60:
        return JsonResponse({"error": "Enter a name (up to 60 characters)."}, status=400)
    same = ExpenseCategory.objects.filter(name__iexact=name)
    cat = same.filter(active=True).first() or same.first() or ExpenseCategory.objects.create(group="OTHER", name=name)
    if not cat.active:
        cat.active = True
        cat.save()
    return JsonResponse({"id": cat.pk, "name": str(cat)})
