"""Daily attendance entry: the total spindles of the mill, the office staff and the mill staff, see daily_attendance.views."""
from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models

from core.models import Unit


class TotalSpindles(models.Model):
    """One row, always number 1: the figure in the corner of the page."""

    spindles = models.PositiveIntegerField("Total spindles", validators=[MinValueValidator(1)])

    class Meta:
        db_table = "Total Spindles"
        verbose_name = "Total spindles"

    def save(self, *args, **kwargs):
        self.pk = self.pk or 1
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Total spindles {self.spindles:,}"


class Staff(models.Model):
    name = models.CharField(max_length=150)
    salary = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])

    class Meta:
        abstract = True
        ordering = ["id"]

    def __str__(self):
        return f"{self._meta.verbose_name} {self.name}"


class OfficeStaff(Staff):
    """The salary per spindle = salary / total spindles is always worked out, never stored."""

    class Meta(Staff.Meta):
        db_table = "Office Staff"
        verbose_name = verbose_name_plural = "Office staff"


class MillStaff(Staff):
    # empty only in rows entered before the field was added
    unit = models.ForeignKey(Unit, to_field="code", db_column="unit", null=True, on_delete=models.PROTECT, related_name="+")

    class Meta(Staff.Meta):
        db_table = "Mill Staff"
        verbose_name = verbose_name_plural = "Mill staff"
