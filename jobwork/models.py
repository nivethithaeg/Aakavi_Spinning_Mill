from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Sum
from django.utils import timezone

from core.models import Config, DocStatus, Store, TxnDocument
from inventory.models import Location, TxnType
from masters.models import Item, ItemType, Party, WasteCategory, YarnCount

ZERO = Decimal("0")


class DoublingDispatch(TxnDocument):
    """Single yarn sent to an external doubling job worker (delivery challan)."""

    DOC_PREFIX = "DBL"
    DOC_KEY = "doubling_dispatch"
    MODULE = "doubling"

    party = models.ForeignKey(Party, on_delete=models.PROTECT, limit_choices_to={"is_doubler": True}, verbose_name="Job worker")
    store = models.ForeignKey(Store, null=True, blank=True, on_delete=models.PROTECT)
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+", verbose_name="Single yarn item",
                             limit_choices_to={"item_type": ItemType.SINGLE_YARN})
    count = models.ForeignKey(YarnCount, on_delete=models.PROTECT, related_name="+", verbose_name="Single yarn count")
    lot = models.CharField("Lot/Batch", max_length=40, blank=True)
    qty = models.DecimalField("Single yarn (kg)", max_digits=12, decimal_places=3)
    packages = models.IntegerField("Cones", default=0)
    expected_count = models.ForeignKey(YarnCount, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                       verbose_name="Expected double count", help_text="e.g. 2/42")
    vehicle_no = models.CharField(max_length=30, blank=True)
    transporter = models.CharField(max_length=80, blank=True)
    expected_return_date = models.DateField(null=True, blank=True)
    job_rate = models.DecimalField("Job charge / kg", max_digits=10, decimal_places=2, default=0)

    class Meta(TxnDocument.Meta):
        verbose_name = "Doubling dispatch"

    def clean(self):
        if self.qty is not None and self.qty <= 0:
            raise ValidationError({"qty": "Quantity must be positive."})

    def approval_value(self):
        return self.qty

    def stock_specs(self):
        base = dict(item=self.item, count=self.count, lot=self.lot, txn_type=TxnType.DOUBLING_ISSUE)
        return [
            dict(base, qty=-self.qty, packages=-self.packages, location=Location.STORE, store=self.store),
            dict(base, qty=self.qty, packages=self.packages, location=Location.PARTY, party=self.party),
        ]

    def before_reverse(self):
        if self.receipts.filter(status__in=[DocStatus.POSTED, DocStatus.SUBMITTED, DocStatus.APPROVED]).exists():
            raise ValidationError("Reverse or cancel the receipts against this dispatch first.")

    # ---------------------------------------------------------- reconciliation
    def reconciliation(self):
        agg = self.receipts.filter(status=DocStatus.POSTED).aggregate(
            received=Sum("received_kg"), rejected=Sum("rejected_kg"), wastage=Sum("wastage_kg"),
            returned=Sum("returned_single_kg"), loss=Sum("process_loss_kg"), charges=Sum("charges"),
        )
        r = {k: (v or ZERO) for k, v in agg.items()}
        issued = self.qty if self.status == DocStatus.POSTED else ZERO
        accounted = r["received"] + r["rejected"] + r["wastage"] + r["returned"] + r["loss"]
        r["issued"] = issued
        r["accounted"] = accounted
        r["pending"] = issued - accounted
        r["pending_pct"] = (r["pending"] / issued * 100).quantize(Decimal("0.01")) if issued else ZERO
        r["age_days"] = (timezone.localdate() - self.date).days
        r["overdue"] = bool(self.expected_return_date and self.expected_return_date < timezone.localdate()
                            and r["pending"] > 0)
        tol = Config.get_decimal("doubling_tolerance_pct")
        r["within_tolerance"] = issued > 0 and abs(r["pending_pct"]) <= tol
        return r

    def detail_panels(self):
        r = self.reconciliation()
        return [("Material reconciliation (issued - accepted output - accounted wastage/loss = pending)", [
            ("Single yarn issued (kg)", r["issued"]), ("Double yarn accepted (kg)", r["received"]),
            ("Rejected returned (kg)", r["rejected"]), ("Wastage accounted (kg)", r["wastage"]),
            ("Unused single yarn returned (kg)", r["returned"]), ("Approved process loss (kg)", r["loss"]),
            ("Pending / unexplained (kg)", r["pending"]), ("Pending %", r["pending_pct"]),
            ("Age (days)", r["age_days"]), ("Overdue", "YES" if r["overdue"] else "No"),
            ("Job charges booked (Rs)", r["charges"]),
        ])]

    @property
    def is_open(self):
        return self.status == DocStatus.POSTED and self.reconciliation()["pending"] > 0


class DoublingReceipt(TxnDocument):
    """Double yarn received back (partial receipts allowed), with wastage,
    rejections and approved process loss. A SHORTAGE receipt writes off the
    remaining pending quantity after management approval."""

    DOC_PREFIX = "DBR"
    DOC_KEY = "doubling_receipt"
    MODULE = "doubling"
    TYPE_CHOICES = [("RECEIPT", "Material receipt"), ("SHORTAGE", "Shortage write-off / settlement")]
    QUALITY_CHOICES = [("ACCEPTED", "Accepted"), ("HOLD", "Quality hold")]

    receipt_type = models.CharField(max_length=10, choices=TYPE_CHOICES, default="RECEIPT")
    dispatch = models.ForeignKey(DoublingDispatch, on_delete=models.PROTECT, related_name="receipts",
                                 limit_choices_to={"status": DocStatus.POSTED})
    party_challan_no = models.CharField(max_length=40, blank=True)
    party_challan_date = models.DateField(null=True, blank=True)
    store = models.ForeignKey(Store, null=True, blank=True, on_delete=models.PROTECT)
    item = models.ForeignKey(Item, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                             verbose_name="Double yarn item", limit_choices_to={"item_type": ItemType.DOUBLE_YARN})
    count = models.ForeignKey(YarnCount, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                              verbose_name="Double yarn count")
    lot = models.CharField("Receipt lot", max_length=40, blank=True)
    received_kg = models.DecimalField("Double yarn accepted (kg)", max_digits=12, decimal_places=3, default=0)
    packages = models.IntegerField("Cones", default=0)
    quality_status = models.CharField(max_length=10, choices=QUALITY_CHOICES, default="ACCEPTED")
    rejected_kg = models.DecimalField("Rejected (kg)", max_digits=12, decimal_places=3, default=0,
                                      help_text="Rejected double yarn returned - booked into quality hold")
    wastage_kg = models.DecimalField("Wastage (kg)", max_digits=12, decimal_places=3, default=0)
    wastage_returned = models.BooleanField(default=False, help_text="Tick if the wastage was physically returned to us")
    waste_category = models.ForeignKey(WasteCategory, null=True, blank=True, on_delete=models.PROTECT)
    returned_single_kg = models.DecimalField("Single yarn returned unused (kg)", max_digits=12, decimal_places=3, default=0)
    process_loss_kg = models.DecimalField("Approved process loss / shortage (kg)", max_digits=12, decimal_places=3, default=0)
    job_rate = models.DecimalField("Job charge / kg", max_digits=10, decimal_places=2, null=True, blank=True,
                                   help_text="Defaults to the dispatch rate")
    charges = models.DecimalField(max_digits=14, decimal_places=2, default=0, editable=False)

    class Meta(TxnDocument.Meta):
        verbose_name = "Doubling receipt"

    def clean(self):
        errors = {}
        if self.dispatch_id:
            if self.unit_id and self.dispatch.unit_id != self.unit_id:
                errors["dispatch"] = "Receipt unit must match the dispatch unit."
        for f in ("received_kg", "rejected_kg", "wastage_kg", "returned_single_kg", "process_loss_kg"):
            if (getattr(self, f) or 0) < 0:
                errors[f] = "Cannot be negative."
        total = sum((getattr(self, f) or ZERO) for f in ("received_kg", "rejected_kg", "wastage_kg",
                                                         "returned_single_kg", "process_loss_kg"))
        if total <= 0:
            errors["received_kg"] = "Enter at least one quantity."
        if (self.received_kg or 0) > 0 or (self.rejected_kg or 0) > 0:
            if not self.item_id:
                errors["item"] = "Select the double yarn item."
            if not self.count_id:
                errors["count"] = "Select the double yarn count."
        if self.wastage_returned and (self.wastage_kg or 0) > 0 and not self.waste_category_id:
            errors["waste_category"] = "Select the waste category for returned wastage."
        if errors:
            raise ValidationError(errors)

    def validate_for_post(self):
        rec = self.dispatch.reconciliation()
        total = self.accounted_kg
        if total > rec["pending"] + Decimal("0.0005"):
            raise ValidationError(f"This receipt accounts for {total} kg but only {rec['pending']} kg is pending "
                                  f"on {self.dispatch.doc_no}.")

    @property
    def accounted_kg(self):
        return ((self.received_kg or ZERO) + (self.rejected_kg or ZERO) + (self.wastage_kg or ZERO)
                + (self.returned_single_kg or ZERO) + (self.process_loss_kg or ZERO))

    def requires_approval(self):
        if self.receipt_type == "SHORTAGE" or (self.process_loss_kg or 0) > 0:
            return True
        return super().requires_approval()

    def approval_value(self):
        return self.accounted_kg

    def stock_specs(self):
        d = self.dispatch
        party_base = dict(item=d.item, count=d.count, lot=d.lot, location=Location.PARTY, party=d.party)
        specs = []
        # single yarn leaves party custody for everything accounted
        consumed = (self.received_kg or ZERO) + (self.rejected_kg or ZERO)
        if consumed:
            specs.append(dict(party_base, qty=-consumed, txn_type=TxnType.DOUBLING_RECEIPT))
        if self.wastage_kg:
            specs.append(dict(party_base, qty=-self.wastage_kg, txn_type=TxnType.DOUBLING_LOSS, remarks="Wastage"))
        if self.process_loss_kg:
            specs.append(dict(party_base, qty=-self.process_loss_kg, txn_type=TxnType.DOUBLING_LOSS,
                              remarks="Approved process loss / shortage"))
        if self.returned_single_kg:
            specs.append(dict(party_base, qty=-self.returned_single_kg, txn_type=TxnType.DOUBLING_RECEIPT))
            specs.append(dict(item=d.item, count=d.count, lot=d.lot, qty=self.returned_single_kg, store=self.store,
                              txn_type=TxnType.DOUBLING_RECEIPT, remarks="Unused single yarn returned"))
        # double yarn into our stock
        if self.received_kg:
            loc = Location.STORE if self.quality_status == "ACCEPTED" else Location.HOLD
            specs.append(dict(item=self.item, count=self.count, lot=self.lot, qty=self.received_kg,
                              packages=self.packages, location=loc, store=self.store,
                              txn_type=TxnType.DOUBLING_RECEIPT))
        if self.rejected_kg:
            specs.append(dict(item=self.item, count=self.count, lot=self.lot, qty=self.rejected_kg,
                              location=Location.HOLD, txn_type=TxnType.DOUBLING_RECEIPT, remarks="Rejected"))
        if self.wastage_kg and self.wastage_returned and self.waste_category and self.waste_category.stock_item_id:
            specs.append(dict(item=self.waste_category.stock_item, qty=self.wastage_kg,
                              txn_type=TxnType.DOUBLING_RECEIPT, remarks="Doubling wastage returned"))
        return specs

    def ledger_specs(self):
        rate = self.job_rate if self.job_rate is not None else self.dispatch.job_rate
        self.charges = ((self.received_kg or ZERO) * (rate or ZERO)).quantize(Decimal("0.01"))
        DoublingReceipt.objects.filter(pk=self.pk).update(charges=self.charges)
        if not self.charges:
            return []
        return [dict(party=self.dispatch.party, entry_type="JOB_CHARGE", credit=self.charges,
                     due_days=self.dispatch.party.credit_days,
                     narration=f"Doubling charges {self.received_kg} kg @ {rate} ({self.dispatch.doc_no})")]

    def related_unit_ids(self):
        return [self.unit_id]
