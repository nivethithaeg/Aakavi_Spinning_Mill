from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from core.models import Unit

DEPARTMENTS = ["Carding", "Drawing", "Simplex", "Spinning", "Autoconer"]


class QualityEntry(models.Model):
    """The average hank and CV% of one department of a unit on one day."""

    date = models.DateField(default=timezone.localdate, db_index=True)
    unit = models.ForeignKey(Unit, to_field="code", db_column="unit", on_delete=models.PROTECT, related_name="+")
    department = models.CharField(max_length=20, choices=[(d, d) for d in DEPARTMENTS])
    average_hank = models.DecimalField("Average Hank", max_digits=12, decimal_places=4,
                                       validators=[MinValueValidator(Decimal("0.0001"))])
    average_cv = models.DecimalField("Average CV%", max_digits=6, decimal_places=2,
                                     validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("100"))])

    remarks = models.CharField(max_length=250, blank=True)

    class Meta:
        db_table = "Quality"
        ordering = ["-date", "unit", "department", "-id"]
        verbose_name_plural = "Quality entries"

    def __str__(self):
        return f"{self.date:%d-%m-%Y} - {self.department}"
