from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from core.models import Unit
from masters.models import Item, QualityParameter, YarnCount


class QualityTest(models.Model):
    """Batch-linked laboratory test. A HOLD/REJECT result can block stock of the
    lot through a QualityStatusChange document."""

    RESULT_CHOICES = [("PASS", "Pass"), ("HOLD", "Hold"), ("REJECT", "Reject")]
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT)
    test_date = models.DateField(default=timezone.localdate)
    item = models.ForeignKey(Item, on_delete=models.PROTECT)
    count = models.ForeignKey(YarnCount, null=True, blank=True, on_delete=models.PROTECT)
    lot = models.CharField("Lot / batch", max_length=40)
    reference = models.CharField("Source doc / sample ref.", max_length=60, blank=True)
    actual_count = models.DecimalField("Actual count (Ne)", max_digits=7, decimal_places=2, null=True, blank=True)
    count_cv = models.DecimalField("Count CV%", max_digits=6, decimal_places=2, null=True, blank=True)
    lea_strength = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    csp = models.DecimalField("CSP", max_digits=8, decimal_places=1, null=True, blank=True)
    u_pct = models.DecimalField("U%", max_digits=6, decimal_places=2, null=True, blank=True)
    cv_pct = models.DecimalField("CV%", max_digits=6, decimal_places=2, null=True, blank=True)
    ipi = models.PositiveIntegerField("IPI (thin+thick+neps)", null=True, blank=True)
    hairiness = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    tpi = models.DecimalField("TPI", max_digits=6, decimal_places=2, null=True, blank=True)
    result = models.CharField(max_length=10, choices=RESULT_CHOICES, default="PASS")
    remarks = models.TextField(blank=True)
    tested_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+", editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-test_date", "-id"]

    def __str__(self):
        return f"QT-{self.pk} {self.item} {self.lot} {self.result}"

    def out_of_spec(self):
        """Compare configured parameters (by code) against their limits."""
        issues = []
        for p in QualityParameter.objects.filter(active=True):
            val = getattr(self, p.code, None)
            if val is None:
                r = self.readings.filter(parameter=p).first()
                val = r.value if r else None
            if val is None:
                continue
            if p.min_value is not None and Decimal(val) < p.min_value:
                issues.append(f"{p.name} {val} < {p.min_value}")
            if p.max_value is not None and Decimal(val) > p.max_value:
                issues.append(f"{p.name} {val} > {p.max_value}")
        return issues


class QualityReading(models.Model):
    """Additional configurable parameter readings."""

    test = models.ForeignKey(QualityTest, on_delete=models.CASCADE, related_name="readings")
    parameter = models.ForeignKey(QualityParameter, on_delete=models.PROTECT)
    value = models.DecimalField(max_digits=12, decimal_places=3)

    class Meta:
        unique_together = [("test", "parameter")]
