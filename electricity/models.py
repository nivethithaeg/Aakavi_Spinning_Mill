"""Electricity: the consumption (EB units) of unit 1, 2 and 3 on a date, typed in once a date. See electricity.views."""
from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone


def _units(label):
    return models.DecimalField(label, max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal("0"))])


class ElectricityEntry(models.Model):
    date = models.DateField(default=timezone.localdate, unique=True,
                            error_messages={"unique": "This date is already entered. Select the date again to change it."})
    unit_1 = _units("Unit 1")
    unit_2 = _units("Unit 2")
    unit_3 = _units("Unit 3")

    class Meta:
        db_table = "Electricity"
        ordering = ["-date"]
        verbose_name = "Electricity"

    def __str__(self):
        return f"Electricity {self.date:%d-%m-%Y}"

    @property
    def total(self):
        return self.unit_1 + self.unit_2 + self.unit_3
