"""Daily attendance entry: the total spindles of the mill, the office staff, the mill staff and the labour salary of a date, see daily_attendance.views."""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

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
    # empty only in rows entered before the field was added
    date = models.DateField(default=timezone.localdate, null=True, db_index=True)
    name = models.CharField(max_length=150)
    salary = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])

    class Meta:
        abstract = True
        ordering = [models.F("date").desc(nulls_last=True), "id"]

    def __str__(self):
        return f"{self._meta.verbose_name} {self.name}" + (f", {self.date:%d-%m-%Y}" if self.date else "")


class OfficeStaff(Staff):
    """The salary per spindle = salary / total spindles is always worked out, never stored."""

    # empty: works for all the units
    unit = models.ForeignKey(Unit, to_field="code", db_column="unit", null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Meta(Staff.Meta):
        db_table = "Office Staff"
        verbose_name = verbose_name_plural = "Office staff"


class MillStaff(Staff):
    # empty only in rows entered before the field was added
    unit = models.ForeignKey(Unit, to_field="code", db_column="unit", null=True, on_delete=models.PROTECT, related_name="+")

    class Meta(Staff.Meta):
        db_table = "Mill Staff"
        verbose_name = verbose_name_plural = "Mill staff"


def _salary(unit):
    return models.DecimalField(f"Total labour salary Unit {unit}", max_digits=14, decimal_places=2, default=0, blank=True,
                               validators=[MinValueValidator(Decimal("0"))])


class LabourSalary(models.Model):
    """The total labour salary of unit 1, 2 and 3 on a date, typed in once a date. A unit left empty is saved as 0."""

    date = models.DateField(default=timezone.localdate, unique=True,
                            error_messages={"unique": "This date is already entered. Use Edit on that date to change it."})
    unit_1 = _salary(1)
    unit_2 = _salary(2)
    unit_3 = _salary(3)

    class Meta:
        db_table = "Labour Salary"
        ordering = ["-date"]
        verbose_name = verbose_name_plural = "Labour salary"

    def __str__(self):
        return f"Labour salary {self.date:%d-%m-%Y}"

    def clean(self):
        given = [self.unit_1, self.unit_2, self.unit_3]
        self.unit_1, self.unit_2, self.unit_3 = (v or Decimal("0") for v in given)      # emptied on the form
        if not any(given):
            raise ValidationError("Enter the total labour salary of at least one unit.")
