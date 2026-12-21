from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from conversion.models import PackagingMaterial
from core.models import Unit

POSITIVE = [MinValueValidator(Decimal("0.01"))]


class Choice(models.Model):
    """A dropdown list that users extend with "+ Add" on the form."""

    name = models.CharField(max_length=60, unique=True)

    class Meta:
        abstract = True
        ordering = ["name"]

    def __str__(self):
        return self.name


class Supplier(Choice):
    class Meta(Choice.Meta):
        db_table = "Supplier Name"


class Item(Choice):
    class Meta(Choice.Meta):
        db_table = "Item Name"


class PurchaseCategory(Choice):
    PACKAGING = "Packaging material"
    SINGLE_YARN = "Single yarn stock"      # bought single yarn: Inventory adds it to the single yarn stock, by count
    DOUBLE_YARN = "Double yarn stock"      # bought double yarn: Inventory adds it to the double yarn stock, by count
    YARN = (SINGLE_YARN, DOUBLE_YARN)

    class Meta(Choice.Meta):
        db_table = "Purchase Category"
        ordering = ["id"]
        verbose_name_plural = "Purchase categories"


def chosen(model, label):
    """Stored as the name itself, so the table is readable on its own."""
    return models.ForeignKey(model, verbose_name=label, to_field="name", on_delete=models.PROTECT, related_name="+")


class PurchaseOrder(models.Model):
    """One item bought. The total payment is always calculated here, never typed in."""

    unit = models.ForeignKey(Unit, to_field="code", db_column="unit", on_delete=models.PROTECT, related_name="+")
    date = models.DateField(default=timezone.localdate, db_index=True)
    supplier = chosen(Supplier, "Supplier Name")
    item = chosen(Item, "Item Name")
    description = models.CharField(max_length=250, blank=True)
    quantity = models.DecimalField(max_digits=14, decimal_places=3, validators=POSITIVE)
    bag = models.PositiveIntegerField("Bag", null=True, blank=True)     # number of bags, for information only
    rate = models.DecimalField(max_digits=12, decimal_places=2, validators=POSITIVE)
    gst_percent = models.DecimalField("GST (%)", max_digits=5, decimal_places=2,
                                      validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("100"))])
    category = chosen(PurchaseCategory, "Category")
    # Cone, Cone Cover or Sack; only for the category "Packaging material"
    packaging_material = models.CharField("Packaging Material", max_length=20, blank=True,
                                          choices=[(m, m) for m in PackagingMaterial.PER_BAG])
    # the yarn count; needed for the category "Double yarn stock" (Inventory shows double yarn by count)
    count = models.CharField("Count", max_length=40, blank=True)
    invoice_number = models.CharField("Invoice Number", max_length=40)
    total_payment = models.DecimalField("Total Payment", max_digits=16, decimal_places=2, editable=False)
    remarks = models.TextField(blank=True)

    class Meta:
        db_table = "Purchase Order"
        ordering = ["-date", "-id"]

    def __str__(self):
        return f"{self.invoice_number} - {self.supplier_id}"

    def clean(self):
        if self.category_id and self.category_id != PurchaseCategory.PACKAGING:
            self.packaging_material = ""
        elif self.category_id and not self.packaging_material:
            raise ValidationError({"packaging_material": "Choose Cone, Cone Cover or Sack."})
        if (self.category_id or "").casefold() in [c.casefold() for c in PurchaseCategory.YARN] and not (self.count or "").strip():
            raise ValidationError({"count": f"Choose the count of the {self.category_id.lower().removesuffix(' stock')}."})

    def save(self, *args, **kwargs):
        def money(v):
            return v.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        qty, rate, gst = (Decimal(str(v)) for v in (self.quantity, self.rate, self.gst_percent))
        basic = money(qty * rate)
        self.total_payment = basic + money(basic * gst / 100)
        super().save(*args, **kwargs)
