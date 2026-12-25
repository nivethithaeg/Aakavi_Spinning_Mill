"""Bills still to be received / paid, after taking off the entries of the Payment / Receipt page.

Bills to pay: unpaid Daily expenses, Doubling payments and Purchase orders (the total payment, to the supplier).

Receipts are taken off a customer's unpaid Sales Records and payments off a party's unpaid bills (Daily expenses and
doubling), oldest bill first. What is above the bills goes to the other side: an excess receipt is money we owe
(Payable), an excess payment is money owed to us (Receivable). The party's next bill, or giving the money back, uses it
up. All of it is worked out live, in date order, so correcting or deleting an entry corrects the balances too.
"""
import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import Q
from django.db.models.signals import pre_save
from django.dispatch import receiver

from core.models import DocStatus
from doubling.models import DoublingRecord
from doubling.norms import name_key
from purchase.models import PurchaseOrder
from sales.models import SalesRecord

from .models import Expense, PartyName, PaymentReceipt

ZERO = Decimal("0")
FAR = datetime.date.max
RECEIPT, PAYMENT = PaymentReceipt.RECEIPT, PaymentReceipt.PAYMENT
LIVE = [DocStatus.SUBMITTED, DocStatus.APPROVED, DocStatus.POSTED]


OTHER = {RECEIPT: PAYMENT, PAYMENT: RECEIPT}


class Bill:
    """An amount to be received or paid: a bill, or the excess of a Payment / Receipt entry."""

    def __init__(self, obj, name, label, amount, unit_id=None, closed=False):
        self.obj, self.name, self.label, self.amount, self.unit_id = obj, name, label, amount, unit_id
        self.date, self.balance, self.closed = obj.date, amount, closed

    @property
    def is_excess(self):
        return isinstance(self.obj, PaymentReceipt)

    @property
    def settled(self):
        return self.amount - self.balance

    def take(self, amount):
        """Settle up to this amount and return what is left of it."""
        used = min(amount, self.balance)
        self.balance -= used
        return amount - used


class Party:
    def __init__(self):
        self.bills = []

    @property
    def open_bills(self):
        return [b for b in self.bills if b.balance > 0 and not b.closed]

    @property
    def balance(self):
        return sum((b.balance for b in self.open_bills), ZERO)


def _bills(kind, as_of):
    """Unpaid bills, and the bills marked as paid on their own page for the part they had taken before (closed)."""
    if kind == RECEIPT:
        sales = SalesRecord.objects.filter(Q(payment_terms_status=SalesRecord.UNPAID) | Q(adjusted_amount__gt=0), date__lte=as_of)
        return [Bill(s, s.name, s.invoice, s.adjusted_amount or s.total_amount, closed=s.adjusted_amount > 0) for s in sales]
    expenses = Expense.objects.filter(Q(payment_status="UNPAID") | Q(adjusted_amount__gt=0), status__in=LIVE, date__lte=as_of)
    return [Bill(x, x.payee, x.bill_no or x.doc_no, x.adjusted_amount or x.amount, x.unit_id, closed=x.adjusted_amount > 0)
            for x in expenses.select_related("category")] + \
           [Bill(d, d.name, f"DC {d.dc_no}", d.payment, d.unit.pk)
            for d in DoublingRecord.objects.filter(payment__gt=0, date__lte=as_of).select_related("unit")] + \
           [Bill(p, p.supplier_id, p.invoice_number, p.total_payment, p.unit.pk)
            for p in PurchaseOrder.objects.filter(total_payment__gt=0, date__lte=as_of).select_related("unit")]


def balances(as_of=FAR, exclude=None):
    """{RECEIPT: {name_key: Party}, PAYMENT: {name_key: Party}}: to be received from / to be paid to each party."""
    sides = {RECEIPT: defaultdict(Party), PAYMENT: defaultdict(Party)}
    events = [(b.date, 0, b.obj._meta.model_name, b.obj.pk, kind, b) for kind in sides for b in _bills(kind, as_of)]
    events += [(e.date, 1, "", e.pk, e.entry_type, e) for e in PaymentReceipt.objects.filter(date__lte=as_of) if e.pk != exclude]
    for *_, kind, x in sorted(events, key=lambda e: e[:4]):
        mine, other = (sides[k][name_key(x.name)].bills for k in (kind, OTHER[kind]))
        if isinstance(x, Bill):     # a new bill first uses the excess this party already gave (or got)
            for b in other:
                if b.is_excess:
                    b.balance = x.take(b.balance)
            mine.append(x)
        else:
            left = x.amount
            for b in mine:
                left = b.take(left)
            if left:
                other.append(Bill(x, x.name, f"Advance {'received' if kind == RECEIPT else 'paid'} {x.date:%d-%m-%Y}", left))
    return sides


def payable_roles():
    """The tables of the Payables page, in order: Material payable, the other Purchase categories, then Conversion,
    Doubling, Spares and Others (the Daily expense categories)."""
    from purchase.models import PurchaseCategory
    from .models import ExpenseCategory
    roles = ExpenseCategory.PAYABLE_ROLES
    bought = [c for c in PurchaseCategory.objects.values_list("name", flat=True) if c not in roles]
    return [roles[0], *bought, *roles[1:]]


def role_of(bill, roles):
    """The table of the Payables page a bill is shown in."""
    obj = bill.obj
    if isinstance(obj, PurchaseOrder):
        role = obj.category_id
    elif isinstance(obj, DoublingRecord):
        role = "Doubling"
    elif isinstance(obj, PaymentReceipt):      # received more than the bills
        role = "Others"
    else:
        role = obj.category.name
    return role if role in roles else "Others"


def known_names(*groups):
    """{name_key: name} for the dropdown: parties with a balance, names used before and names added with "+ Add"."""
    names = list(PaymentReceipt.objects.order_by("id").values_list("name", flat=True))   # first, so a spelling stays
    names += [p.open_bills[0].name for g in groups for p in g.values() if p.open_bills]
    names += PartyName.objects.values_list("name", flat=True)
    out = {}
    for n in names:
        out.setdefault(name_key(n), " ".join(n.split()))
    return dict(sorted(out.items()))


@receiver(pre_save, sender=SalesRecord)
@receiver(pre_save, sender=Expense)
def remember_adjusted_amount(sender, instance, raw=False, **kwargs):
    """A bill marked as paid leaves the list. Keep what it had taken, so that money does not move to the next bill."""
    if raw:
        return
    field, unpaid, kind = (("payment_terms_status", SalesRecord.UNPAID, RECEIPT) if sender is SalesRecord
                           else ("payment_status", "UNPAID", PAYMENT))
    if getattr(instance, field) == unpaid:
        instance.adjusted_amount = ZERO
    elif instance.pk and sender.objects.filter(pk=instance.pk, **{field: unpaid}).exists():
        instance.adjusted_amount = sum((b.settled for p in balances()[kind].values() for b in p.bills if b.obj == instance), ZERO)
