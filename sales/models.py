from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.utils import timezone

from core import cash
from core.models import Unit

POSITIVE = [MinValueValidator(Decimal("0.01"))]
PERCENT = [MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("50"))]
PHONE = RegexValidator(r"^\+?(?:[ -]?\d){10,13}$", "Enter a valid phone number (10 digits, country code optional).")


class SalesCategory(models.Model):
    """Dropdown choices for a sales record. Users add more with "+ Add" on the form."""

    name = models.CharField(max_length=60, unique=True)

    class Meta:
        db_table = "Sales Category"
        ordering = ["name"]
        verbose_name_plural = "Sales categories"

    def __str__(self):
        return self.name


class SalesRecord(models.Model):
    """One sale. The amounts are always calculated here, never typed in."""

    PAID, UNPAID = "Paid", "Unpaid"

    date = models.DateField("Invoice Date", db_column="invoice_date", default=timezone.localdate, db_index=True)
    # stored as the unit code (U1, U2, U3); empty only in sales entered before the field was added
    unit = models.ForeignKey(Unit, to_field="code", db_column="unit", null=True, on_delete=models.PROTECT, related_name="+")
    name = models.CharField(max_length=150)
    invoice = models.CharField("Invoice Number", db_column="invoice_number", max_length=40)
    phone_number = models.CharField(max_length=20, validators=[PHONE])
    count = models.CharField(max_length=40, blank=True)
    kgs = models.DecimalField("Kgs", max_digits=14, decimal_places=3, validators=POSITIVE)
    bags = models.PositiveIntegerField("Bags", default=0, blank=True)
    rate = models.DecimalField(max_digits=12, decimal_places=2, validators=POSITIVE)
    basic_amount = models.DecimalField(max_digits=16, decimal_places=2, editable=False)
    cgst_percent = models.DecimalField("CGST %", max_digits=5, decimal_places=2, validators=PERCENT)
    cgst = models.DecimalField("CGST", max_digits=16, decimal_places=2, editable=False)
    sgst_percent = models.DecimalField("SGST %", max_digits=5, decimal_places=2, validators=PERCENT)
    sgst = models.DecimalField("SGST", max_digits=16, decimal_places=2, editable=False)
    total_amount = models.DecimalField(max_digits=16, decimal_places=2, editable=False)
    payment_terms_status = models.CharField(max_length=10, choices=[(PAID, PAID), (UNPAID, UNPAID)])
    BANK_TRANSFER, CASH = "Bank Transfer", "Cash"
    # how the sale is paid; empty while it is unpaid and in sales entered before the field was added
    mode = models.CharField("Mode", max_length=20, blank=True, choices=[(BANK_TRANSFER, BANK_TRANSFER), (CASH, CASH)])
    cash_at = cash.cash_at_field()
    # received / paid through the Payment / Receipt page before the bill was marked as paid (see expenses.settlement)
    adjusted_amount = models.DecimalField(max_digits=16, decimal_places=2, default=0, editable=False)
    # stored as the category name, so the table is readable on its own
    category = models.ForeignKey(SalesCategory, to_field="name", db_column="category", on_delete=models.PROTECT)

    class Meta:
        db_table = "Sales Record"
        ordering = ["-date", "-id"]

    def __str__(self):
        return f"{self.invoice} - {self.name}"

    def clean(self):
        self.bags = self.bags or 0      # emptied on the form
        if self.payment_terms_status == self.PAID and not self.mode:
            raise ValidationError({"mode": "Choose how it was paid."})
        cash.check(self, "mode")

    @property
    def mode_label(self):
        return cash.label(self.mode, self.cash_at)

    def save(self, *args, **kwargs):
        def money(v):
            return v.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        kgs, rate, c, s = (Decimal(str(v)) for v in (self.kgs, self.rate, self.cgst_percent, self.sgst_percent))
        self.basic_amount = money(kgs * rate)
        self.cgst, self.sgst = money(self.basic_amount * c / 100), money(self.basic_amount * s / 100)
        self.total_amount = self.basic_amount + self.cgst + self.sgst
        super().save(*args, **kwargs)


class PendingOrder(models.Model):
    """Yarn a party has asked for and not received yet. It changes no stock and no account: the Sales Record does."""

    requested_date = models.DateField("Requested Date", default=timezone.localdate, db_index=True)
    name = models.CharField("Party Name", max_length=150)
    count = models.CharField(max_length=40)
    kgs = models.DecimalField("Kgs", max_digits=14, decimal_places=3, validators=POSITIVE)
    bags = models.PositiveIntegerField("Bags")

    class Meta:
        db_table = "Pending Order"
        ordering = ["requested_date", "id"]

    def __str__(self):
        return f"{self.name}, {self.count}, {self.requested_date:%d-%m-%Y}"
