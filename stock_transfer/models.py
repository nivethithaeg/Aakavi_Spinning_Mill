from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

from conversion.models import PackagingMaterial
from core.models import Unit


class TransferCategory(models.Model):
    """Dropdown choices for a transfer. Users add more with "+ Add" on the form."""

    PACKAGING = "Packaging material stock"
    SINGLE_YARN, DOUBLE_YARN = "Single yarn stock", "Double yarn stock"     # moved by count
    YARN = (SINGLE_YARN, DOUBLE_YARN)

    name = models.CharField(max_length=60, unique=True)

    class Meta:
        db_table = "Transfer Category"
        ordering = ["id"]
        verbose_name_plural = "Transfer categories"

    def __str__(self):
        return self.name


class Transfer(models.Model):
    """Stock moved from one unit to another."""

    date = models.DateField(default=timezone.localdate, db_index=True)
    # units and category are stored as the code / name itself, so the table is readable on its own
    from_unit = models.ForeignKey(Unit, verbose_name="From", to_field="code", db_column="from_unit",
                                  on_delete=models.PROTECT, related_name="+")
    to_unit = models.ForeignKey(Unit, verbose_name="To", to_field="code", db_column="to_unit",
                                on_delete=models.PROTECT, related_name="+")
    category = models.ForeignKey(TransferCategory, to_field="name", db_column="category", on_delete=models.PROTECT, related_name="+")
    # Cone, Cone Cover or Sack; only for the category "Packaging material stock"
    packaging_material = models.CharField("Packaging Material", max_length=20, blank=True,
                                          choices=[(m, m) for m in PackagingMaterial.PER_BAG])
    quantity = models.DecimalField(max_digits=14, decimal_places=3, validators=[MinValueValidator(Decimal("0.01"))])
    # the yarn count and its bags; only for the single and double yarn categories. Empty in transfers entered before.
    count = models.CharField("Count", max_length=60, blank=True)
    bags = models.PositiveIntegerField("Bags", default=0, blank=True)
    reason = models.CharField(max_length=250, blank=True)

    class Meta:
        db_table = "Transfer"
        ordering = ["-date", "-id"]

    def __str__(self):
        return f"{self.date:%d-%m-%Y} - {self.packaging_material or self.category_id}"

    def clean(self):
        errors = {}
        if self.from_unit_id and self.from_unit_id == self.to_unit_id:
            errors["to_unit"] = "From and To cannot be the same unit."
        if self.category_id and self.category_id != TransferCategory.PACKAGING:
            self.packaging_material = ""
        elif self.category_id and not self.packaging_material:
            errors["packaging_material"] = "Choose Cone, Cone Cover or Sack."
        if self.category_id not in TransferCategory.YARN:
            self.count, self.bags = "", 0
        elif not (self.count or "").strip():
            errors["count"] = "Choose the count of the yarn."
        self.bags = self.bags or 0
        if errors:
            raise ValidationError(errors)
