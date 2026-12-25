from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

from core.models import Unit


class YarnCount(models.Model):
    """Dropdown choices for a production entry. Users add them with "+ Add" on the form."""

    name = models.CharField("Count", max_length=60, unique=True)

    class Meta:
        db_table = "Yarn Count"
        ordering = ["name"]

    def __str__(self):
        return self.name


class ProductionEntry(models.Model):
    """A day's production of one count in one unit."""

    date = models.DateField(default=timezone.localdate, db_index=True)
    # unit and count are stored as the code / name itself, so the table is readable on its own
    unit = models.ForeignKey(Unit, to_field="code", db_column="unit", on_delete=models.PROTECT, related_name="+")
    count = models.ForeignKey(YarnCount, to_field="name", db_column="count", on_delete=models.PROTECT, related_name="+")
    # may be left empty; entries made before the column was added have none
    processing_kgs = models.DecimalField("Processing Kgs", max_digits=14, decimal_places=3, null=True, blank=True,
                                         validators=[MinValueValidator(Decimal("0"))])
    spinning_kgs = models.DecimalField("Spinning Kgs", max_digits=14, decimal_places=3, validators=[MinValueValidator(Decimal("0"))])
    autoconer_kgs = models.DecimalField("Autoconer Kgs", max_digits=14, decimal_places=3, validators=[MinValueValidator(Decimal("0"))])
    bags = models.PositiveIntegerField("Bags")
    remarks = models.CharField(max_length=250, blank=True)

    class Meta:
        db_table = "Production Entry"
        ordering = ["-date", "-id"]
        verbose_name_plural = "Production entries"

    def __str__(self):
        return f"{self.date:%d-%m-%Y} - {self.count_id}"

    def clean(self):
        if not any((self.processing_kgs, self.spinning_kgs, self.autoconer_kgs, self.bags)) and None not in (self.spinning_kgs, self.autoconer_kgs, self.bags):
            raise ValidationError("Enter Processing Kgs, Spinning Kgs, Autoconer Kgs or Bags. All of them cannot be 0.")


class WastageDepartment(models.Model):
    """Dropdown choices for a wastage entry. Users add them with "+ Add" on the form."""

    name = models.CharField(max_length=60, unique=True)

    class Meta:
        db_table = "Wastage Department"
        ordering = ["id"]       # the process order, then the added ones

    def __str__(self):
        return self.name


class WastageCategory(models.Model):
    """Dropdown choices for a wastage entry. Users add them with "+ Add" on the form."""

    name = models.CharField(max_length=60, unique=True)

    class Meta:
        db_table = "Wastage Category"
        ordering = ["name"]
        verbose_name_plural = "Wastage categories"

    def __str__(self):
        return self.name


class WastageEntry(models.Model):
    """Wastage of a department in production."""

    date = models.DateField(default=timezone.localdate, db_index=True)
    unit = models.ForeignKey(Unit, to_field="code", db_column="unit", on_delete=models.PROTECT, related_name="+")
    department = models.ForeignKey(WastageDepartment, to_field="name", db_column="department", on_delete=models.PROTECT, related_name="+")
    category = models.ForeignKey(WastageCategory, to_field="name", db_column="category", on_delete=models.PROTECT, related_name="+")
    kgs = models.DecimalField("Kgs", max_digits=14, decimal_places=3, validators=[MinValueValidator(Decimal("0.01"))])

    class Meta:
        db_table = "Wastage Entry"
        ordering = ["-date", "-id"]
        verbose_name_plural = "Wastage entries"

    def __str__(self):
        return f"{self.date:%d-%m-%Y} - {self.department_id} - {self.category_id}"
