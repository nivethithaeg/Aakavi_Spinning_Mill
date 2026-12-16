from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models

from core.models import Department, TxnDocument
from inventory.models import Location, StockLineBase, TxnType
from masters.models import Item, ItemType, Machine, Shift, WasteCategory, YarnCount


class ProductionEntry(TxnDocument):
    """Shift-wise production for one machine/frame. Posting adds output to stock
    and consumes the raw material lines."""

    DOC_PREFIX = "PRD"
    DOC_KEY = "production"
    MODULE = "production"
    LINES_REQUIRED = False   # material may instead be issued through a stock issue

    shift = models.ForeignKey(Shift, on_delete=models.PROTECT)
    department = models.ForeignKey(Department, on_delete=models.PROTECT, limit_choices_to={"is_production": True})
    machine = models.ForeignKey(Machine, on_delete=models.PROTECT)
    output_item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+",
                                    limit_choices_to={"item_type__in": [ItemType.SINGLE_YARN, ItemType.DOUBLE_YARN, ItemType.WIP]})
    count = models.ForeignKey(YarnCount, null=True, blank=True, on_delete=models.PROTECT)
    lot = models.CharField("Production lot", max_length=40, blank=True)
    supervisor = models.ForeignKey("hr.Employee", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    operator = models.ForeignKey("hr.Employee", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    opening_reading = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    closing_reading = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    production_kg = models.DecimalField("Production (kg)", max_digits=12, decimal_places=3)
    packages = models.IntegerField("Cones / packages", default=0)
    downtime_minutes = models.PositiveIntegerField(default=0)
    downtime_reason = models.CharField(max_length=150, blank=True)

    class Meta(TxnDocument.Meta):
        verbose_name = "Production entry"
        verbose_name_plural = "Production entries"

    def clean(self):
        errors = {}
        if self.machine_id and self.unit_id and self.machine.unit_id != self.unit_id:
            errors["machine"] = "Machine belongs to another unit."
        if self.machine_id and self.department_id and self.machine.department_id != self.department_id:
            errors["machine"] = "Machine is not in the selected department."
        if self.output_item_id and self.output_item.uses_count and not self.count_id:
            errors["count"] = "Count is required for yarn output."
        if self.production_kg is not None and self.production_kg <= 0:
            errors["production_kg"] = "Production must be positive."
        if self.opening_reading is not None and self.closing_reading is not None and self.closing_reading < self.opening_reading:
            errors["closing_reading"] = "Closing reading is below opening reading."
        if errors:
            raise ValidationError(errors)

    def approval_value(self):
        return self.production_kg

    def stock_specs(self):
        specs = [dict(item=self.output_item, count=self.count, lot=self.lot, qty=self.production_kg,
                      packages=self.packages, txn_type=TxnType.PRODUCTION)]
        for l in self.lines.all():
            specs.append(dict(item=l.item, count=l.count, lot=l.lot, qty=-l.qty, packages=-l.packages,
                              txn_type=TxnType.CONSUMPTION))
        return specs

    def detail_panels(self):
        return [("Production summary", [
            ("Output (kg)", self.production_kg), ("Material consumed (kg)", self.consumed_kg),
            ("Machine target (kg/shift)", self.machine.target_kg_per_shift if self.machine_id else None),
            ("Efficiency %", self.efficiency_pct),
            ("Linked wastage (kg)", sum((w.qty for w in self.wastageentry_set.exclude(status__in=["CANCELLED", "REVERSED"])), Decimal("0"))),
        ])]

    @property
    def consumed_kg(self):
        return sum((l.qty for l in self.lines.all()), Decimal("0"))

    @property
    def efficiency_pct(self):
        t = self.machine.target_kg_per_shift if self.machine_id else None
        if t:
            return (self.production_kg / t * 100).quantize(Decimal("0.1"))
        return None


class ProductionConsumption(StockLineBase):
    """Raw material / input consumed by the production entry."""

    doc = models.ForeignKey(ProductionEntry, on_delete=models.CASCADE, related_name="lines")

    class Meta:
        verbose_name = "Material consumed"


class WastageEntry(TxnDocument):
    DOC_PREFIX = "WST"
    DOC_KEY = "wastage"
    MODULE = "production"
    DISPOSITION_CHOICES = [
        ("STOCK", "Stored as waste stock"), ("REUSE", "Reused in mixing"), ("SALE", "Held for sale"),
        ("DISPOSED", "Disposed / scrapped"),
    ]

    shift = models.ForeignKey(Shift, null=True, blank=True, on_delete=models.PROTECT)
    department = models.ForeignKey(Department, on_delete=models.PROTECT, limit_choices_to={"is_production": True})
    machine = models.ForeignKey(Machine, null=True, blank=True, on_delete=models.PROTECT)
    category = models.ForeignKey(WasteCategory, on_delete=models.PROTECT, verbose_name="Waste category")
    count = models.ForeignKey(YarnCount, null=True, blank=True, on_delete=models.PROTECT)
    lot = models.CharField("Count batch / lot", max_length=40, blank=True)
    qty = models.DecimalField("Waste (kg)", max_digits=12, decimal_places=3)
    disposition = models.CharField(max_length=10, choices=DISPOSITION_CHOICES, default="STOCK")
    destination = models.CharField("Disposal / reuse destination", max_length=120, blank=True)
    responsible = models.ForeignKey("hr.Employee", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    production = models.ForeignKey(ProductionEntry, null=True, blank=True, on_delete=models.PROTECT,
                                   help_text="Link to the production entry, if any")

    class Meta(TxnDocument.Meta):
        verbose_name = "Wastage entry"
        verbose_name_plural = "Wastage entries"

    def clean(self):
        if self.machine_id and self.unit_id and self.machine.unit_id != self.unit_id:
            raise ValidationError({"machine": "Machine belongs to another unit."})
        if self.qty is not None and self.qty <= 0:
            raise ValidationError({"qty": "Quantity must be positive."})

    def approval_value(self):
        return self.qty

    def stock_specs(self):
        # Waste kept in stock (for reuse / sale) becomes a waste stock item.
        if self.disposition in ("STOCK", "SALE", "REUSE") and self.category.stock_item_id:
            return [dict(item=self.category.stock_item, count=None, lot=self.lot, qty=self.qty,
                         txn_type=TxnType.WASTAGE, remarks=str(self.category))]
        return []
