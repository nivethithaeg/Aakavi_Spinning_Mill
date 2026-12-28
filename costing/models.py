"""Conversion cost: what it costs a unit to spin a kg of yarn on a day, and that per count (C.C).

Typed in for each date and unit: the total spindles, the target production (T.P) and the amount of each cost head.
Taken from the Production entries of that date and unit: the actual production (A.P, spinning kgs) and the average
count. See costing.views.
"""
from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

from core.models import Unit


class CostHead(models.Model):
    """A row of the conversion cost sheet: Office staff, Mill staff, Labour salary, Power, ... Users add them on the sheet."""

    name = models.CharField("Cost head", max_length=80, unique=True)

    class Meta:
        db_table = "Cost Head"
        ordering = ["id"]

    def __str__(self):
        return self.name


class CostSheet(models.Model):
    """The typed-in figures of one unit on one date."""

    date = models.DateField(default=timezone.localdate, db_index=True)
    unit = models.ForeignKey(Unit, to_field="code", db_column="unit", on_delete=models.PROTECT, related_name="+")
    spindles = models.PositiveIntegerField("Total spindles", default=0)
    target_kgs = models.DecimalField("Target production (T.P) kgs", max_digits=14, decimal_places=3, default=0,
                                     validators=[MinValueValidator(Decimal("0"))])

    class Meta:
        db_table = "Cost Sheet"
        ordering = ["-date", "unit"]
        constraints = [models.UniqueConstraint(fields=["date", "unit"], name="one_cost_sheet_a_unit_a_day")]

    def __str__(self):
        return f"Conversion cost {self.unit_id} {self.date:%d-%m-%Y}"


class CostAmount(models.Model):
    sheet = models.ForeignKey(CostSheet, on_delete=models.CASCADE, related_name="amounts")
    head = models.ForeignKey(CostHead, to_field="name", db_column="head", on_delete=models.PROTECT, related_name="+")
    amount = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal("0"))])

    class Meta:
        db_table = "Cost Amount"
        constraints = [models.UniqueConstraint(fields=["sheet", "head"], name="one_amount_a_head")]

    def __str__(self):
        return f"{self.head_id}: {self.amount}"


class ProfitLossEntry(models.Model):
    """A figure of the Profit & Loss page typed in for a month: stock, an EB bill, bank interest, ... A typed figure is used
    instead of what the entries of the other pages give. See costing.profit_loss."""

    month = models.DateField(db_index=True)         # the first day of the month
    section = models.CharField(max_length=20)
    party = models.CharField("Unit", max_length=150, blank=True)       # a conversion unit, or the unit of a target
    head = models.CharField(max_length=120)
    kgs = models.DecimalField("Kgs / units", max_digits=16, decimal_places=3, null=True, blank=True)
    rate = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    amount = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)

    class Meta:
        db_table = "Profit Loss Entry"
        ordering = ["month", "id"]
        verbose_name_plural = "Profit loss entries"
        constraints = [models.UniqueConstraint(fields=["month", "section", "party", "head"], name="one_figure_a_head_a_month")]

    def __str__(self):
        return f"Profit & Loss {self.month:%m-%Y}: {self.party + ', ' if self.party else ''}{self.head}"


class ProfitLossLock(models.Model):
    """A closed month: its Profit & Loss stays as it was when it was locked, whatever is entered later."""

    month = models.DateField(unique=True)
    locked_figures = models.JSONField()
    locked_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "Profit Loss Lock"
        ordering = ["-month"]

    def __str__(self):
        return f"Profit & Loss {self.month:%m-%Y} locked"
