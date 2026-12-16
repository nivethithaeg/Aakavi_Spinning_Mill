from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.db.models import Sum

from core.models import DocStatus, Store, TxnDocument, Unit
from inventory.models import Location, StockLineBase, TxnType
from masters.models import Item, Party

TWO = Decimal("0.01")


class LedgerEntry(models.Model):
    """Immutable party ledger (receivables / payables). Debit = party owes us."""

    TYPE_CHOICES = [
        ("SALES", "Sales invoice"), ("SALES_RETURN", "Sales return"), ("PURCHASE", "Purchase"),
        ("PURCHASE_RETURN", "Purchase return"), ("JOB_CHARGE", "Job-work charges"),
        ("CONVERSION_CHARGE", "Conversion charges"), ("RECEIPT", "Receipt"), ("PAYMENT", "Payment"),
        ("ADJUSTMENT", "Adjustment"),
    ]
    date = models.DateField(db_index=True)
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT)
    party = models.ForeignKey(Party, on_delete=models.PROTECT, related_name="ledger")
    entry_type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    debit = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    credit = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    narration = models.CharField(max_length=250, blank=True)
    doc_key = models.CharField(max_length=40)
    doc_id = models.PositiveBigIntegerField()
    doc_no = models.CharField(max_length=40, db_index=True)
    due_date = models.DateField(null=True, blank=True)
    is_reversal = models.BooleanField(default=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["date", "id"]
        indexes = [models.Index(fields=["doc_key", "doc_id"])]
        verbose_name_plural = "Ledger entries"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Ledger entries are immutable.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Ledger entries cannot be deleted.")


# ------------------------------------------------------------------ priced line
class PricedLineBase(StockLineBase):
    rate = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    gst_pct = models.DecimalField("GST %", max_digits=5, decimal_places=2, default=0)

    class Meta:
        abstract = True

    @property
    def amount(self):
        return (self.qty * self.rate).quantize(TWO)

    @property
    def tax(self):
        return (self.amount * self.gst_pct / 100).quantize(TWO)

    @property
    def total(self):
        return self.amount + self.tax


CATEGORY_CHOICES = [("PSF", "PSF"), ("VSF", "VSF"), ("SOLAR", "Solar"), ("OTHERS", "Others")]


class TotalsMixin:
    def totals(self):
        lines = list(self.lines.all())
        amount = sum((l.amount for l in lines), Decimal("0"))
        tax = sum((l.tax for l in lines), Decimal("0"))
        qty = sum((l.qty for l in lines), Decimal("0"))
        return {"qty": qty, "amount": amount, "tax": tax, "total": amount + tax}

    def approval_value(self):
        return self.totals()["total"]


# ------------------------------------------------------------------ purchase
class PurchaseOrder(TotalsMixin, TxnDocument):
    DOC_PREFIX = "PO"
    DOC_KEY = "po"
    MODULE = "purchase"
    CORRECTABLE = True
    party = models.ForeignKey(Party, on_delete=models.PROTECT, limit_choices_to={"is_supplier": True}, verbose_name="Supplier")
    expected_date = models.DateField(null=True, blank=True)
    terms = models.TextField(blank=True)

    class Meta(TxnDocument.Meta):
        verbose_name = "Purchase order"

    def before_correct(self):
        if self.goodsreceipt_set.exists():
            raise ValidationError("Goods receipts exist against this order, so it cannot be edited.")

    def detail_panels(self):
        return [("Receipt status", [(f"{l.item} {l.count or ''}", f"ordered {l.qty} / received {l.received_qty()}")
                                    for l in self.lines.all()])]


class PurchaseOrderLine(PricedLineBase):
    doc = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="lines")
    lot = models.CharField(max_length=40, blank=True, editable=False)
    packages = models.IntegerField(default=0, editable=False)

    def received_qty(self):
        return (GoodsReceiptLine.objects.filter(doc__po=self.doc, doc__status=DocStatus.POSTED, item=self.item,
                                                count=self.count).aggregate(s=Sum("qty"))["s"] or Decimal("0"))


class GoodsReceipt(TotalsMixin, TxnDocument):
    DOC_PREFIX = "GRN"
    DOC_KEY = "grn"
    MODULE = "purchase"
    party = models.ForeignKey(Party, on_delete=models.PROTECT, limit_choices_to={"is_supplier": True}, verbose_name="Supplier")
    po = models.ForeignKey(PurchaseOrder, null=True, blank=True, on_delete=models.PROTECT, verbose_name="Purchase order")
    invoice_no = models.CharField(max_length=40, blank=True)
    invoice_date = models.DateField(null=True, blank=True)
    category = models.CharField(max_length=10, choices=CATEGORY_CHOICES, default="OTHERS")
    store = models.ForeignKey(Store, null=True, blank=True, on_delete=models.PROTECT)
    vehicle_no = models.CharField(max_length=30, blank=True)
    weighment_slip = models.CharField(max_length=40, blank=True)

    class Meta(TxnDocument.Meta):
        verbose_name = "Goods receipt (purchase)"

    def stock_specs(self):
        return [dict(item=l.item, count=l.count, lot=l.lot, qty=l.qty, packages=l.packages, store=self.store,
                     txn_type=TxnType.PURCHASE) for l in self.lines.all()]

    def ledger_specs(self):
        t = self.totals()
        return [dict(party=self.party, entry_type="PURCHASE", credit=t["total"], due_days=self.party.credit_days,
                     narration=f"Purchase inv {self.invoice_no}")]


class GoodsReceiptLine(PricedLineBase):
    doc = models.ForeignKey(GoodsReceipt, on_delete=models.CASCADE, related_name="lines")


class PurchaseReturn(TotalsMixin, TxnDocument):
    DOC_PREFIX = "PRT"
    DOC_KEY = "purchase_return"
    MODULE = "purchase"
    party = models.ForeignKey(Party, on_delete=models.PROTECT, limit_choices_to={"is_supplier": True}, verbose_name="Supplier")
    grn = models.ForeignKey(GoodsReceipt, null=True, blank=True, on_delete=models.PROTECT, verbose_name="Against GRN")
    reason = models.CharField(max_length=200, blank=True)

    class Meta(TxnDocument.Meta):
        verbose_name = "Purchase return"

    def stock_specs(self):
        return [dict(item=l.item, count=l.count, lot=l.lot, qty=-l.qty, packages=-l.packages,
                     txn_type=TxnType.PURCHASE_RETURN) for l in self.lines.all()]

    def ledger_specs(self):
        return [dict(party=self.party, entry_type="PURCHASE_RETURN", debit=self.totals()["total"],
                     narration=self.reason)]


class PurchaseReturnLine(PricedLineBase):
    doc = models.ForeignKey(PurchaseReturn, on_delete=models.CASCADE, related_name="lines")


# ------------------------------------------------------------------ sales
class SalesCategory(models.Model):
    """Sales order categories. Users add more with "+ Add" on the sales order form."""

    name = models.CharField(max_length=60, unique=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "Sales categories"

    def __str__(self):
        return self.name


class SalesOrder(TxnDocument):
    """Single-entry sales order. Amounts are always calculated here, never typed in."""

    DOC_PREFIX = "SO"
    DOC_KEY = "so"
    MODULE = "sales"
    CORRECTABLE = True
    PAY_STATUS_CHOICES = [("PAID", "Paid"), ("UNPAID", "Unpaid")]
    POSITIVE = [MinValueValidator(Decimal("0.01"))]
    PERCENT = [MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("50"))]

    customer_name = models.CharField("Name", max_length=150)
    invoice_no = models.CharField("Invoice No.", max_length=40)
    phone = models.CharField("Phone number", max_length=20, validators=[
        RegexValidator(r"^\+?(?:[ -]?\d){10,13}$", "Enter a valid phone number (10 digits, country code optional).")])
    count = models.CharField("Count", max_length=40, blank=True)
    kgs = models.DecimalField("Kgs", max_digits=14, decimal_places=3, validators=POSITIVE)
    rate = models.DecimalField("Rate / kg", max_digits=12, decimal_places=2, validators=POSITIVE)
    basic_amount = models.DecimalField(max_digits=16, decimal_places=2, default=0, editable=False)
    cgst_pct = models.DecimalField("CGST %", max_digits=5, decimal_places=2, validators=PERCENT)
    sgst_pct = models.DecimalField("SGST %", max_digits=5, decimal_places=2, validators=PERCENT)
    cgst_amount = models.DecimalField("CGST", max_digits=16, decimal_places=2, default=0, editable=False)
    sgst_amount = models.DecimalField("SGST", max_digits=16, decimal_places=2, default=0, editable=False)
    total_amount = models.DecimalField(max_digits=16, decimal_places=2, default=0, editable=False)
    payment_status = models.CharField("Payment terms status", max_length=10, choices=PAY_STATUS_CHOICES)
    paid_on = models.DateField(null=True, blank=True, editable=False)
    category = models.ForeignKey(SalesCategory, on_delete=models.PROTECT)

    class Meta(TxnDocument.Meta):
        verbose_name = "Sales order"

    def calculate(self):
        def money(v):
            return v.quantize(TWO, rounding=ROUND_HALF_UP)
        kgs, rate, cgst, sgst = (Decimal(str(v)) for v in (self.kgs, self.rate, self.cgst_pct, self.sgst_pct))
        self.basic_amount = money(kgs * rate)
        self.cgst_amount = money(self.basic_amount * cgst / 100)
        self.sgst_amount = money(self.basic_amount * sgst / 100)
        self.total_amount = self.basic_amount + self.cgst_amount + self.sgst_amount

    def save(self, *args, **kwargs):
        if not kwargs.get("update_fields"):
            self.calculate()
        super().save(*args, **kwargs)

    def approval_value(self):
        return self.total_amount

    def detail_panels(self):
        rows = [("Basic amount", self.basic_amount), ("CGST", self.cgst_amount), ("SGST", self.sgst_amount),
                ("Total amount", self.total_amount)]
        if self.paid_on:
            rows.append(("Paid on", self.paid_on))
        return [("Amount (Rs)", rows)]


class SalesInvoice(TotalsMixin, TxnDocument):
    DOC_PREFIX = "INV"
    DOC_KEY = "invoice"
    MODULE = "sales"
    party = models.ForeignKey(Party, on_delete=models.PROTECT, limit_choices_to={"is_customer": True}, verbose_name="Customer")
    sales_order = models.ForeignKey(SalesOrder, null=True, blank=True, on_delete=models.PROTECT)
    category = models.CharField(max_length=10, choices=CATEGORY_CHOICES, default="OTHERS")
    store = models.ForeignKey(Store, null=True, blank=True, on_delete=models.PROTECT)
    transporter = models.ForeignKey(Party, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                    limit_choices_to={"is_transporter": True})
    vehicle_no = models.CharField(max_length=30, blank=True)
    lr_no = models.CharField("LR / docket no.", max_length=40, blank=True)
    eway_bill = models.CharField("E-way bill", max_length=30, blank=True)
    delivery_address = models.TextField(blank=True)
    delivered_on = models.DateField(null=True, blank=True, help_text="Filled when delivery is confirmed")

    class Meta(TxnDocument.Meta):
        verbose_name = "Sales invoice / dispatch"

    def stock_specs(self):
        return [dict(item=l.item, count=l.count, lot=l.lot, qty=-l.qty, packages=-l.packages, store=self.store,
                     txn_type=TxnType.SALE) for l in self.lines.all()]

    def ledger_specs(self):
        return [dict(party=self.party, entry_type="SALES", debit=self.totals()["total"],
                     due_days=self.party.credit_days, narration="Sales invoice")]


class SalesInvoiceLine(PricedLineBase):
    doc = models.ForeignKey(SalesInvoice, on_delete=models.CASCADE, related_name="lines")


class SalesReturn(TotalsMixin, TxnDocument):
    DOC_PREFIX = "SRT"
    DOC_KEY = "sales_return"
    MODULE = "sales"
    party = models.ForeignKey(Party, on_delete=models.PROTECT, limit_choices_to={"is_customer": True}, verbose_name="Customer")
    invoice = models.ForeignKey(SalesInvoice, null=True, blank=True, on_delete=models.PROTECT)
    to_location = models.CharField(max_length=10, choices=[(Location.HOLD, "Quality hold (inspect)"),
                                                           (Location.STORE, "Available stock")], default=Location.HOLD)
    reason = models.CharField(max_length=200, blank=True)

    class Meta(TxnDocument.Meta):
        verbose_name = "Sales return"

    def stock_specs(self):
        return [dict(item=l.item, count=l.count, lot=l.lot, qty=l.qty, packages=l.packages,
                     location=self.to_location, txn_type=TxnType.SALE_RETURN) for l in self.lines.all()]

    def ledger_specs(self):
        return [dict(party=self.party, entry_type="SALES_RETURN", credit=self.totals()["total"], narration=self.reason)]


class SalesReturnLine(PricedLineBase):
    doc = models.ForeignKey(SalesReturn, on_delete=models.CASCADE, related_name="lines")


# ------------------------------------------------------------------ receipts / payments
class Voucher(TxnDocument):
    DOC_PREFIX = "VCH"
    DOC_KEY = "voucher"
    MODULE = "accounts"
    TYPE_CHOICES = [("RECEIPT", "Receipt from party"), ("PAYMENT", "Payment to party")]
    MODE_CHOICES = [("CASH", "Cash"), ("BANK", "Bank transfer"), ("CHEQUE", "Cheque"), ("UPI", "UPI")]
    voucher_type = models.CharField(max_length=10, choices=TYPE_CHOICES)
    party = models.ForeignKey(Party, on_delete=models.PROTECT)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    mode = models.CharField(max_length=10, choices=MODE_CHOICES, default="BANK")
    reference = models.CharField("Cheque / UTR ref.", max_length=60, blank=True)
    against = models.CharField("Against bills", max_length=200, blank=True)

    class Meta(TxnDocument.Meta):
        verbose_name = "Receipt / payment voucher"

    def approval_value(self):
        return self.amount

    def clean(self):
        if self.amount is not None and self.amount <= 0:
            raise ValidationError({"amount": "Amount must be positive."})

    def ledger_specs(self):
        if self.voucher_type == "RECEIPT":
            return [dict(party=self.party, entry_type="RECEIPT", credit=self.amount, narration=self.reference)]
        return [dict(party=self.party, entry_type="PAYMENT", debit=self.amount, narration=self.reference)]
