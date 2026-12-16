from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

from doubling.models import JobWorkRecord, JobWorkWastage


class ConversionRecord(JobWorkRecord):
    """Bales issued to a conversion unit and the yarn received back."""

    bales = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    received_bags = models.PositiveIntegerField("Received Bags", default=0, blank=True)

    class Meta(JobWorkRecord.Meta):
        db_table = "Conversion Dispatches Received"

    def clean(self):
        if self.received_bags is None:
            self.received_bags = 0
        super().clean()


class ConversionWastage(JobWorkWastage):
    class Meta(JobWorkWastage.Meta):
        db_table = "Conversion Wastage"
        verbose_name_plural = "Conversion wastage"


class PackagingMaterial(models.Model):
    """Packing material given to a conversion unit.

    Pending is not stored: it depends on the bags received so far, see conversion.packaging.
    """

    CONE, CONE_COVER, SACK = "Cone", "Cone Cover", "Sack"
    PER_BAG = {CONE: 40, CONE_COVER: 40, SACK: 1}    # what one received bag contains

    conversion_name = models.CharField("Conversion Name", max_length=150)
    date = models.DateField(default=timezone.localdate, db_index=True)
    packaging_material = models.CharField("Packaging Material", max_length=20, choices=[(m, m) for m in PER_BAG])
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])

    class Meta:
        db_table = "Packaging Materials"
        ordering = ["-date", "-id"]

    def __str__(self):
        return f"{self.quantity} {self.packaging_material} - {self.conversion_name}"
