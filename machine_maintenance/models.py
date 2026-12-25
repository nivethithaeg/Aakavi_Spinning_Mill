from django.db import models
from django.utils import timezone

from core.models import Unit

DEPARTMENTS = ["Blowroom", "Carding", "Drawing", "Simplex", "Spinning", "Autoconer"]
CATEGORIES = ["Problem", "Work"]
STATUSES = ["Pending", "Completed"]


def _choices(values):
    return [(v, v) for v in values]


class MaintenanceEntry(models.Model):
    """The machine work of one department of a unit on one day; its machines are the lines below."""

    date = models.DateField(default=timezone.localdate, db_index=True)
    unit = models.ForeignKey(Unit, to_field="code", db_column="unit", on_delete=models.PROTECT, related_name="+")
    department = models.CharField(max_length=20, choices=_choices(DEPARTMENTS))

    class Meta:
        db_table = "Maintenance"
        ordering = ["-date", "unit", "department", "-id"]
        verbose_name_plural = "Maintenance entries"

    def __str__(self):
        return f"{self.date:%d-%m-%Y} - {self.department}"


class MaintenanceLine(models.Model):
    """One machine of a maintenance entry. Its department is the entry's."""

    entry = models.ForeignKey(MaintenanceEntry, on_delete=models.CASCADE, related_name="lines")
    machine_no = models.CharField("Machine No", max_length=30)
    category = models.CharField(max_length=10, choices=_choices(CATEGORIES))
    status = models.CharField(max_length=10, choices=_choices(STATUSES), default="Pending")

    remarks = models.CharField("Description / remarks", max_length=250, blank=True)

    class Meta:
        db_table = "Maintenance Machine"
        ordering = ["id"]

    def __str__(self):
        return f"Machine {self.machine_no}"
