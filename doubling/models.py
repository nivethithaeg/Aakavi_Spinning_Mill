from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

from core.models import Unit

POSITIVE = [MinValueValidator(Decimal("0.01"))]


class JobWorkRecord(models.Model):
    """Material issued to a job worker and what came back, one row per DC. Shared by doubling and conversion.

    Pending kgs and payment are always calculated here, never typed in.
    """

    date = models.DateField(default=timezone.localdate, db_index=True)
    name = models.CharField(max_length=150)
    dc_no = models.CharField("DC No.", max_length=40)
    # stored as the unit code (U1, U2, U3), so the table is readable on its own
    unit = models.ForeignKey(Unit, to_field="code", db_column="unit", on_delete=models.PROTECT, related_name="+")
    issued_kgs = models.DecimalField("Issued Kgs", max_digits=14, decimal_places=3, validators=POSITIVE)
    count = models.CharField("Count", max_length=40, blank=True)
    received_kgs = models.DecimalField("Received Kgs", max_digits=14, decimal_places=3, default=0, blank=True,
                                       validators=[MinValueValidator(Decimal("0"))],
                                       help_text="Leave 0 until it comes back, then edit the entry")
    # what the Wastage page says came back as wastage, see doubling.pending
    wastage_kgs = models.DecimalField("Wastage Kgs", max_digits=14, decimal_places=3, default=0, editable=False)
    pending_kgs = models.DecimalField("Pending Kgs", max_digits=14, decimal_places=3, editable=False)
    job_charge = models.DecimalField("Job Charge / kg", max_digits=12, decimal_places=2, validators=POSITIVE)
    payment = models.DecimalField(max_digits=16, decimal_places=2, editable=False)
    remarks = models.TextField(blank=True)

    class Meta:
        abstract = True
        ordering = ["-date", "-id"]

    def __str__(self):
        return f"DC {self.dc_no} - {self.name}"

    def clean(self):
        if self.received_kgs is None:
            self.received_kgs = Decimal("0")
        if self.issued_kgs is not None and self.received_kgs > self.issued_kgs:
            raise ValidationError({"received_kgs": "Received Kgs cannot be more than Issued Kgs."})

    def save(self, *args, **kwargs):
        issued, received, charge = (Decimal(str(v or 0)) for v in (self.issued_kgs, self.received_kgs, self.job_charge))
        self.received_kgs = received
        self.pending_kgs = issued - received - Decimal(str(self.wastage_kgs or 0))
        self.payment = (received * charge).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        super().save(*args, **kwargs)


class DoublingRecord(JobWorkRecord):
    """Issued and Received each show Kg, Bags and Count. Nothing of issued or received is required, and more may come
    back than was issued (then Pending Kgs is below 0)."""

    issued_kgs = models.DecimalField("Issued Kgs", max_digits=14, decimal_places=3, default=0, blank=True,
                                     validators=[MinValueValidator(Decimal("0"))])
    issued_bags = models.PositiveIntegerField("Issued Bags", default=0, blank=True)
    received_bags = models.PositiveIntegerField("Received Bags", default=0, blank=True)
    received_count = models.CharField("Received Count", max_length=40, blank=True)

    class Meta(JobWorkRecord.Meta):
        db_table = "Doubling Dispatches Received"

    def clean(self):
        self.issued_kgs = self.issued_kgs or Decimal("0")
        self.issued_bags, self.received_bags = self.issued_bags or 0, self.received_bags or 0      # emptied on the form
        self.received_kgs = self.received_kgs or Decimal("0")


class WastageName(models.Model):
    """Dropdown choices for doubling and conversion wastage. Users add them with "+ Add" on the form."""

    name = models.CharField(max_length=60, unique=True)

    class Meta:
        db_table = "Wastage Name"
        ordering = ["name"]

    def __str__(self):
        return self.name


class JobWorkWastage(models.Model):
    """Wastage received back from a job worker. Shared by doubling and conversion."""

    name = models.CharField(max_length=150)
    dc_no = models.CharField("DC No.", max_length=40, blank=True)
    date = models.DateField(default=timezone.localdate, db_index=True)
    # the unit the wastage belongs to; empty only on entries made before the field was added
    unit = models.ForeignKey(Unit, to_field="code", db_column="unit", on_delete=models.PROTECT, related_name="+", null=True)
    # stored as the name itself, so the table is readable on its own
    wastage_name = models.ForeignKey(WastageName, to_field="name", db_column="wastage_name", on_delete=models.PROTECT)
    received_kgs = models.DecimalField("Received Kgs", max_digits=14, decimal_places=3, validators=POSITIVE)

    class Meta:
        abstract = True
        ordering = ["-date", "-id"]

    def __str__(self):
        return f"{self.wastage_name_id} - {self.name}"


class DoublingWastage(JobWorkWastage):
    # not needed on doubling: an empty Received Kgs is saved as 0
    received_kgs = models.DecimalField("Received Kgs", max_digits=14, decimal_places=3, default=0, blank=True,
                                       validators=[MinValueValidator(0)])

    class Meta(JobWorkWastage.Meta):
        db_table = "Doubling Wastage"
        verbose_name_plural = "Doubling wastage"

    def clean(self):
        if self.received_kgs is None:
            self.received_kgs = Decimal("0")
        super().clean()
