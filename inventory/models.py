from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from core.models import Department, Store, TxnDocument, Unit
from masters.models import Item, Machine, Party, YarnCount


class Location(models.TextChoices):
    STORE = "STORE", "In store (available)"
    HOLD = "HOLD", "Quality hold / blocked"
    TRANSIT = "TRANSIT", "In transit (inter-unit)"
    PARTY = "PARTY", "With job-work / conversion party"


class TxnType(models.TextChoices):
    OPENING = "OPENING", "Opening balance"
    PURCHASE = "PURCHASE", "Purchase receipt"
    PURCHASE_RETURN = "PURCHASE_RETURN", "Purchase return"
    PRODUCTION = "PRODUCTION", "Production"
    CONSUMPTION = "CONSUMPTION", "Consumption"
    WASTAGE = "WASTAGE", "Wastage generated"
    ISSUE = "ISSUE", "Issue"
    RETURN = "RETURN", "Return to store"
    SALE = "SALE", "Sale / dispatch"
    SALE_RETURN = "SALE_RETURN", "Sales return"
    DOUBLING_ISSUE = "DOUBLING_ISSUE", "Issue to doubling"
    DOUBLING_RECEIPT = "DOUBLING_RECEIPT", "Receipt from doubling"
    DOUBLING_LOSS = "DOUBLING_LOSS", "Doubling wastage / process loss"
    CONVERSION_ISSUE = "CONVERSION_ISSUE", "Issue to conversion"
    CONVERSION_RECEIPT = "CONVERSION_RECEIPT", "Receipt from conversion"
    CONVERSION_LOSS = "CONVERSION_LOSS", "Conversion wastage / loss"
    TRANSFER_OUT = "TRANSFER_OUT", "Transfer out"
    TRANSFER_IN = "TRANSFER_IN", "Transfer in"
    TRANSIT_LOSS = "TRANSIT_LOSS", "Transit shortage / excess"
    ADJUSTMENT = "ADJUSTMENT", "Authorised adjustment"
    PHYSICAL_COUNT = "PHYSICAL_COUNT", "Physical count difference"
    QUALITY = "QUALITY", "Quality hold / release"


class StockMove(models.Model):
    """Immutable stock ledger row. Balances are always SUM(qty) of posted rows."""

    date = models.DateField(db_index=True)
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="stock_moves")
    store = models.ForeignKey(Store, null=True, blank=True, on_delete=models.PROTECT)
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="moves")
    count = models.ForeignKey(YarnCount, null=True, blank=True, on_delete=models.PROTECT)
    lot = models.CharField(max_length=40, blank=True, default="", db_index=True)
    location = models.CharField(max_length=10, choices=Location.choices, default=Location.STORE, db_index=True)
    party = models.ForeignKey(Party, null=True, blank=True, on_delete=models.PROTECT)
    qty = models.DecimalField(max_digits=14, decimal_places=3)
    packages = models.IntegerField(default=0)
    txn_type = models.CharField(max_length=20, choices=TxnType.choices, db_index=True)
    doc_key = models.CharField(max_length=40)
    doc_id = models.PositiveBigIntegerField()
    doc_no = models.CharField(max_length=40, db_index=True)
    is_reversal = models.BooleanField(default=False)
    remarks = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["date", "id"]
        indexes = [
            models.Index(fields=["unit", "item", "count", "location"]),
            models.Index(fields=["doc_key", "doc_id"]),
            models.Index(fields=["party", "location"]),
        ]

    def __str__(self):
        return f"{self.doc_no} {self.item} {self.qty}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Stock ledger rows are immutable; post a reversal or adjustment instead.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Stock ledger rows cannot be deleted.")


# ------------------------------------------------------------------ line base
class StockLineBase(models.Model):
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    count = models.ForeignKey(YarnCount, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    lot = models.CharField("Lot/Batch", max_length=40, blank=True)
    qty = models.DecimalField("Qty", max_digits=14, decimal_places=3)
    packages = models.IntegerField("Pkgs", default=0, help_text="Cones / bales / cartons")

    class Meta:
        abstract = True

    def clean(self):
        if self.item_id and self.item.uses_count and not self.count_id:
            raise ValidationError({"count": "Count is required for yarn items."})


# ------------------------------------------------------------------ opening stock
class OpeningStock(TxnDocument):
    DOC_PREFIX = "OPN"
    DOC_KEY = "opening"
    MODULE = "inventory"
    store = models.ForeignKey(Store, null=True, blank=True, on_delete=models.PROTECT)

    class Meta(TxnDocument.Meta):
        verbose_name = "Opening stock"

    def stock_specs(self):
        return [dict(item=l.item, count=l.count, lot=l.lot, qty=l.qty, packages=l.packages,
                     store=self.store, txn_type=TxnType.OPENING) for l in self.lines.all()]


class OpeningStockLine(StockLineBase):
    doc = models.ForeignKey(OpeningStock, on_delete=models.CASCADE, related_name="lines")


# ------------------------------------------------------------------ issue / return
class StockIssue(TxnDocument):
    DOC_PREFIX = "ISS"
    DOC_KEY = "issue"
    MODULE = "inventory"
    KIND_CHOICES = [("ISSUE", "Issue from store"), ("RETURN", "Return to store")]
    PURPOSE_CHOICES = [
        ("PRODUCTION", "Production / mixing"), ("PACKING", "Packing"), ("MAINTENANCE", "Maintenance / repair"),
        ("GENERAL", "General consumption"), ("OTHER_JOB", "Other job work"),
    ]
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default="ISSUE")
    purpose = models.CharField(max_length=20, choices=PURPOSE_CHOICES, default="PRODUCTION")
    store = models.ForeignKey(Store, null=True, blank=True, on_delete=models.PROTECT)
    department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.PROTECT)
    machine = models.ForeignKey(Machine, null=True, blank=True, on_delete=models.PROTECT)
    issued_to = models.CharField(max_length=80, blank=True)

    class Meta(TxnDocument.Meta):
        verbose_name = "Stock issue / return"

    def clean(self):
        if self.machine_id and self.unit_id and self.machine.unit_id != self.unit_id:
            raise ValidationError({"machine": "Machine belongs to another unit."})

    def stock_specs(self):
        sign = Decimal(-1) if self.kind == "ISSUE" else Decimal(1)
        ttype = TxnType.ISSUE if self.kind == "ISSUE" else TxnType.RETURN
        return [dict(item=l.item, count=l.count, lot=l.lot, qty=sign * l.qty, packages=int(sign) * l.packages,
                     store=self.store, txn_type=ttype) for l in self.lines.all()]


class StockIssueLine(StockLineBase):
    doc = models.ForeignKey(StockIssue, on_delete=models.CASCADE, related_name="lines")


# ------------------------------------------------------------------ authorised adjustment
class StockAdjustment(TxnDocument):
    DOC_PREFIX = "ADJ"
    DOC_KEY = "adjustment"
    MODULE = "inventory"
    location = models.CharField(max_length=10, choices=Location.choices, default=Location.STORE)
    party = models.ForeignKey(Party, null=True, blank=True, on_delete=models.PROTECT,
                              help_text="Only for stock lying with a party")
    reason = models.CharField(max_length=200)

    class Meta(TxnDocument.Meta):
        verbose_name = "Stock adjustment"

    def stock_specs(self):
        return [dict(item=l.item, count=l.count, lot=l.lot, qty=l.qty, packages=l.packages,
                     location=self.location, party=self.party, txn_type=TxnType.ADJUSTMENT)
                for l in self.lines.all()]


class StockAdjustmentLine(StockLineBase):
    QTY_RULE = "nonzero"
    doc = models.ForeignKey(StockAdjustment, on_delete=models.CASCADE, related_name="lines")
    qty =models.DecimalField("Qty (+/-)", max_digits=14, decimal_places=3, help_text="Positive to add, negative to reduce")


# ------------------------------------------------------------------ physical stock count
class PhysicalCount(TxnDocument):
    DOC_PREFIX = "PHY"
    DOC_KEY = "physical"
    MODULE = "inventory"
    store = models.ForeignKey(Store, null=True, blank=True, on_delete=models.PROTECT)
    counted_by = models.CharField(max_length=80, blank=True)

    class Meta(TxnDocument.Meta):
        verbose_name = "Physical stock count"

    def stock_specs(self):
        from .services import balance
        specs = []
        for l in self.lines.all():
            system = balance(unit=self.unit, item=l.item, count=l.count, lot=l.lot, location=Location.STORE,
                             as_of=self.date, exact_lot=True)
            diff = l.qty - system
            l.system_qty = system
            l.save(update_fields=["system_qty"])
            if diff:
                specs.append(dict(item=l.item, count=l.count, lot=l.lot, qty=diff, store=self.store,
                                  txn_type=TxnType.PHYSICAL_COUNT, remarks=f"System {system} / physical {l.qty}"))
        return specs


class PhysicalCountLine(StockLineBase):
    QTY_RULE = "nonnegative"
    doc = models.ForeignKey(PhysicalCount, on_delete=models.CASCADE, related_name="lines")
    qty = models.DecimalField("Physical qty", max_digits=14, decimal_places=3)
    system_qty = models.DecimalField(max_digits=14, decimal_places=3, null=True, blank=True, editable=False)


# ------------------------------------------------------------------ quality hold / release
class QualityStatusChange(TxnDocument):
    DOC_PREFIX = "QSC"
    DOC_KEY = "qstatus"
    MODULE = "quality"
    ACTION_CHOICES = [("HOLD", "Move to quality hold"), ("RELEASE", "Release to available stock")]
    action = models.CharField(max_length=10, choices=ACTION_CHOICES, default="HOLD")
    reason = models.CharField(max_length=200, blank=True)

    class Meta(TxnDocument.Meta):
        verbose_name = "Quality hold / release"

    def stock_specs(self):
        src, dst = (Location.STORE, Location.HOLD) if self.action == "HOLD" else (Location.HOLD, Location.STORE)
        specs = []
        for l in self.lines.all():
            base = dict(item=l.item, count=l.count, lot=l.lot, txn_type=TxnType.QUALITY)
            specs.append(dict(base, qty=-l.qty, packages=-l.packages, location=src))
            specs.append(dict(base, qty=l.qty, packages=l.packages, location=dst))
        return specs


class QualityStatusChangeLine(StockLineBase):
    doc = models.ForeignKey(QualityStatusChange, on_delete=models.CASCADE, related_name="lines")
