from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

from core import cash
from core.models import Config, Department, TxnDocument, attachment_path


class ExpenseCategory(models.Model):
    GROUP_CHOICES = [
        ("LABOUR", "Labour"), ("UTILITIES", "Utilities"), ("RAW_STORES", "Raw material & stores"),
        ("REPAIRS", "Repairs & maintenance"), ("TRANSPORT", "Transport & logistics"),
        ("ADMIN", "Factory & administration"), ("OTHER", "Other"),
    ]
    # columns of the Payable page; an unpaid expense is shown under its category, any other category under Others
    PAYABLE_ROLES = ["Material payable", "Conversion", "Doubling", "Spares", "Others"]

    group = models.CharField(max_length=20, choices=GROUP_CHOICES)
    name = models.CharField(max_length=80)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["id"]
        unique_together = [("group", "name")]
        verbose_name_plural = "Expense categories"

    def __str__(self):
        return self.name


class Expense(TxnDocument):
    """Daily cash / bank expense book entry."""

    DOC_PREFIX = "EXP"
    DOC_KEY = "expense"
    MODULE = "expenses"
    CORRECTABLE = True
    MODE_CHOICES = [("CASH", "Cash"), ("BANK", "Bank transfer"), ("CHEQUE", "Cheque"), ("UPI", "UPI"), ("CARD", "Card")]

    department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.PROTECT)
    category = models.ForeignKey(ExpenseCategory, on_delete=models.PROTECT, limit_choices_to={"active": True})
    description = models.CharField(max_length=250)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    PAY_STATUS_CHOICES = [("PAID", "Paid"), ("UNPAID", "Unpaid"), ("CHEQUE", "Cheque")]

    payment_mode = models.CharField(max_length=10, choices=MODE_CHOICES, default="CASH")
    cash_at = cash.cash_at_field()
    payment_status = models.CharField(max_length=10, choices=PAY_STATUS_CHOICES, default="PAID",
                                      help_text="Paid, not yet paid, or paid by cheque that is yet to clear")
    paid_on = models.DateField(null=True, blank=True, editable=False)
    # received / paid through the Payment / Receipt page before the bill was marked as paid (see expenses.settlement)
    adjusted_amount = models.DecimalField(max_digits=16, decimal_places=2, default=0, editable=False)
    payment_ref = models.CharField("Payment reference", max_length=60, blank=True)
    payee = models.CharField("Party name", max_length=120)
    bill_no = models.CharField(max_length=40, blank=True)
    bill = models.FileField("Bill / photo", upload_to=attachment_path, null=True, blank=True)

    class Meta(TxnDocument.Meta):
        verbose_name = "Expense"

    def clean(self):
        if self.amount is not None and self.amount <= 0:
            raise ValidationError({"amount": "Amount must be positive."})
        cash.check(self, "payment_mode")

    @property
    def mode_label(self):
        return cash.label(self.get_payment_mode_display(), self.cash_at)

    def approval_value(self):
        return self.amount

    def requires_approval(self):
        limit = Config.get_decimal("expense_approval_limit")
        return (self.amount or Decimal("0")) > limit

    def detail_panels(self):
        return [("Approval", [("Approval limit (Rs)", Config.get("expense_approval_limit")),
                              ("Needs approval", "Yes" if self.requires_approval() else "No (auto-posted on submit)")])]


class PartyName(models.Model):
    """Names added with "+ Add" on the Payment / Receipt form."""

    name = models.CharField(max_length=60, unique=True)

    class Meta:
        db_table = "Payment Receipt Name"
        ordering = ["name"]

    def __str__(self):
        return self.name


class PaymentReceipt(models.Model):
    """Money received from or paid to a party. expenses.settlement takes it off the party's oldest bills."""

    RECEIPT, PAYMENT = "Receipt", "Payment"
    BANK, CASH = "Bank Transfer", "Cash"

    name = models.CharField(max_length=150)
    date = models.DateField(default=timezone.localdate, db_index=True)
    mode = models.CharField(max_length=20, choices=[(BANK, BANK), (CASH, CASH)])
    cash_at = cash.cash_at_field()
    entry_type = models.CharField("Receipt / Payment", db_column="receipt_or_payment", max_length=10,
                                  choices=[(RECEIPT, RECEIPT), (PAYMENT, PAYMENT)])
    amount = models.DecimalField(max_digits=16, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])

    class Meta:
        db_table = "Payment Receipt"
        ordering = ["-date", "-id"]

    def __str__(self):
        return f"{self.entry_type} Rs {self.amount:,.2f} - {self.name}"

    def clean(self):
        cash.check(self, "mode")

    @property
    def mode_label(self):
        return cash.label(self.mode, self.cash_at)


class CurrentBalance(models.Model):
    """The bank and cash balance. The administrator enters it once; after that it is read-only for everyone."""

    bank_transfer = models.DecimalField("Bank", max_digits=16, decimal_places=2)
    # the cash at each place; Cash is their total
    cash_ho = models.DecimalField("HO", max_digits=16, decimal_places=2, null=True)
    cash_mill = models.DecimalField("Mill", max_digits=16, decimal_places=2, null=True)
    cash = models.DecimalField("Cash", max_digits=16, decimal_places=2)
    entered_by = models.ForeignKey("auth.User", null=True, on_delete=models.SET_NULL, related_name="+")
    entered_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "Current Balance"

    def save(self, *args, **kwargs):
        if self.cash_ho is not None and self.cash_mill is not None:
            self.cash = self.cash_ho + self.cash_mill
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Bank Rs {self.bank_transfer:,.2f}, Cash Rs {self.cash:,.2f}"


class CashTransfer(models.Model):
    """Cash moved between HO and the Mill, entered on the Current balance page. The total cash stays the same."""

    date = models.DateField(default=timezone.localdate, db_index=True)
    from_place = models.CharField("From", max_length=4, choices=cash.CHOICES)
    to_place = models.CharField("To", max_length=4, choices=cash.CHOICES)
    amount = models.DecimalField("Cash Rs", max_digits=16, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    entered_by = models.ForeignKey("auth.User", null=True, on_delete=models.SET_NULL, related_name="+")
    entered_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "Cash Transfer"
        ordering = ["-date", "-id"]

    def __str__(self):
        return f"Cash Rs {self.amount:,.2f} from {self.from_place} to {self.to_place}"

    def clean(self):
        if self.from_place and self.from_place == self.to_place:
            raise ValidationError({"to_place": "From and To must be different."})
