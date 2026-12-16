import datetime
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from core.models import Unit
from masters.models import Machine


class Breakdown(models.Model):
    STATUS_CHOICES = [("OPEN", "Open"), ("CLOSED", "Closed")]
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT)
    machine = models.ForeignKey(Machine, on_delete=models.PROTECT, related_name="breakdowns")
    start = models.DateTimeField(default=timezone.now)
    end = models.DateTimeField(null=True, blank=True)
    problem = models.CharField(max_length=200)
    root_cause = models.CharField(max_length=200, blank=True)
    action_taken = models.CharField(max_length=200, blank=True)
    attended_by = models.CharField(max_length=80, blank=True)
    spares_cost = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    labour_cost = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="OPEN")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+", editable=False)

    class Meta:
        ordering = ["-start"]

    def __str__(self):
        return f"{self.machine} - {self.problem}"

    def clean(self):
        if self.machine_id and self.unit_id and self.machine.unit_id != self.unit_id:
            raise ValidationError({"machine": "Machine belongs to another unit."})
        if self.end and self.start and self.end < self.start:
            raise ValidationError({"end": "End is before start."})
        if self.status == "CLOSED" and not self.end:
            raise ValidationError({"end": "Enter the end time to close."})

    @property
    def downtime_minutes(self):
        end = self.end or timezone.now()
        return int((end - self.start).total_seconds() // 60)

    @property
    def total_cost(self):
        return self.spares_cost + self.labour_cost


class PMSchedule(models.Model):
    machine = models.ForeignKey(Machine, on_delete=models.PROTECT, related_name="pm_schedules")
    task = models.CharField(max_length=150)
    frequency_days = models.PositiveIntegerField()
    last_done = models.DateField(null=True, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["machine", "task"]
        verbose_name = "Preventive maintenance schedule"

    def __str__(self):
        return f"{self.machine} - {self.task}"

    @property
    def next_due(self):
        if not self.last_done:
            return timezone.localdate()
        return self.last_done + datetime.timedelta(days=self.frequency_days)

    @property
    def overdue(self):
        return self.active and self.next_due < timezone.localdate()


class PMRecord(models.Model):
    schedule = models.ForeignKey(PMSchedule, on_delete=models.PROTECT, related_name="records")
    done_on = models.DateField(default=timezone.localdate)
    done_by = models.CharField(max_length=80)
    findings = models.CharField(max_length=200, blank=True)
    cost = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+", editable=False)

    class Meta:
        ordering = ["-done_on"]
        verbose_name = "Preventive maintenance record"

    def __str__(self):
        return f"{self.schedule} on {self.done_on}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        s = self.schedule
        if not s.last_done or self.done_on > s.last_done:
            s.last_done = self.done_on
            s.save(update_fields=["last_done"])

    def delete(self, *args, **kwargs):
        s, done_on = self.schedule, self.done_on
        result = super().delete(*args, **kwargs)
        if s.last_done == done_on:   # next due date goes back to the previous service
            s.last_done = s.records.aggregate(d=models.Max("done_on"))["d"]
            s.save(update_fields=["last_done"])
        return result
