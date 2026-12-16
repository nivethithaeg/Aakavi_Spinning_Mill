from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from core.models import Config, DocStatus, Store, TxnDocument, Unit
from inventory.models import Location, StockLineBase, TxnType

ZERO = Decimal("0")


def _agg(lines):
    out, objs, pk = {}, {}, {}
    for l in lines:
        k = (l.item_id, l.count_id, l.lot)
        out[k] = out.get(k, ZERO) + l.qty
        pk[k] = pk.get(k, 0) + (l.packages or 0)
        objs.setdefault(k, l)
    return out, objs, pk


class StockTransfer(TxnDocument):
    """Transfer challan from the source unit (self.unit) to a destination unit.

    Flow: post (source dispatch) -> stock IN TRANSIT -> destination posts a
    TransferReceipt -> any shortage/excess stays open (state DIFFERENCE) until an
    approved TransferResolution closes it.
    """

    DOC_PREFIX = "TRF"
    DOC_KEY = "transfer"
    MODULE = "transfers"
    STATE_CHOICES = [("NA", "-"), ("IN_TRANSIT", "In transit"), ("DIFFERENCE", "Received - difference open"),
                     ("CLOSED", "Closed")]

    to_unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="+", verbose_name="Destination unit")
    from_store = models.ForeignKey(Store, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    transporter = models.CharField(max_length=80, blank=True)
    vehicle_no = models.CharField(max_length=30, blank=True)
    transfer_state = models.CharField(max_length=12, choices=STATE_CHOICES, default="NA", editable=False)

    class Meta(TxnDocument.Meta):
        verbose_name = "Inter-unit transfer"

    def clean(self):
        if self.unit_id and self.to_unit_id and self.unit_id == self.to_unit_id:
            raise ValidationError({"to_unit": "Destination must be a different unit."})

    def related_unit_ids(self):
        return [self.unit_id, self.to_unit_id]

    @classmethod
    def unit_scope_q(cls, ids):
        return models.Q(unit_id__in=ids) | models.Q(to_unit_id__in=ids)

    def detail_panels(self):
        rows = [("Transit state", self.get_transfer_state_display()), ("Sent qty", self.sent_qty()),
                ("Hours in transit", self.hours_in_transit), ("Acknowledgement overdue", "YES" if self.ack_overdue else "No")]
        for (item_id, count_id, lot), diff in self.differences().items():
            from masters.models import Item
            rows.append((f"Difference {Item.objects.get(pk=item_id)} {lot}", diff))
        return [("Transfer status", rows)]

    def approval_value(self):
        return sum((l.qty for l in self.lines.all()), ZERO)

    def stock_specs(self):
        specs = []
        for l in self.lines.all():
            base = dict(item=l.item, count=l.count, lot=l.lot, txn_type=TxnType.TRANSFER_OUT)
            specs.append(dict(base, qty=-l.qty, packages=-l.packages, store=self.from_store,
                              remarks=f"To {self.to_unit.code}"))
            specs.append(dict(base, qty=l.qty, packages=l.packages, location=Location.TRANSIT,
                              remarks=f"In transit to {self.to_unit.code}"))
        return specs

    def after_post(self, user):
        StockTransfer.objects.filter(pk=self.pk).update(transfer_state="IN_TRANSIT")
        self.transfer_state = "IN_TRANSIT"

    def after_reverse(self, user):
        StockTransfer.objects.filter(pk=self.pk).update(transfer_state="NA")

    def before_reverse(self):
        if self.receipts.exclude(status__in=[DocStatus.CANCELLED, DocStatus.REVERSED, DocStatus.DRAFT]).exists():
            raise ValidationError("The destination has acknowledged this transfer; reverse the receipt first.")

    @property
    def hours_in_transit(self):
        if self.posted_at and self.transfer_state == "IN_TRANSIT":
            return int((timezone.now() - self.posted_at).total_seconds() // 3600)
        return None

    @property
    def ack_overdue(self):
        h = self.hours_in_transit
        return h is not None and h > int(Config.get_decimal("transfer_ack_hours"))

    def sent_qty(self):
        return sum((l.qty for l in self.lines.all()), ZERO)

    def posted_receipt(self):
        return self.receipts.filter(status=DocStatus.POSTED).first()

    def differences(self):
        """{(item_id, count_id, lot): received - sent} for the posted receipt."""
        rec = self.posted_receipt()
        if not rec:
            return {}
        sent, _, _ = _agg(self.lines.all())
        recd, _, _ = _agg(rec.lines.all())
        return {k: recd.get(k, ZERO) - sent.get(k, ZERO) for k in set(sent) | set(recd)
                if recd.get(k, ZERO) != sent.get(k, ZERO)}


class StockTransferLine(StockLineBase):
    doc = models.ForeignKey(StockTransfer, on_delete=models.CASCADE, related_name="lines")


class TransferReceipt(TxnDocument):
    """Destination acknowledgement (unit = destination unit)."""

    DOC_PREFIX = "TRR"
    DOC_KEY = "transfer_receipt"
    MODULE = "transfers"

    transfer = models.ForeignKey(StockTransfer, on_delete=models.PROTECT, related_name="receipts",
                                 limit_choices_to={"status": DocStatus.POSTED, "transfer_state": "IN_TRANSIT"})
    to_store = models.ForeignKey(Store, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    damage_remarks = models.CharField("Shortage / excess / damage remarks", max_length=200, blank=True)

    class Meta(TxnDocument.Meta):
        verbose_name = "Transfer receipt (acknowledgement)"

    def clean(self):
        if self.transfer_id and self.unit_id and self.unit_id != self.transfer.to_unit_id:
            raise ValidationError({"unit": f"Receipt must be entered by the destination unit ({self.transfer.to_unit})."})

    def related_unit_ids(self):
        return [self.unit_id, self.transfer.unit_id] if self.transfer_id else [self.unit_id]

    @classmethod
    def unit_scope_q(cls, ids):
        return models.Q(unit_id__in=ids) | models.Q(transfer__unit_id__in=ids)

    def validate_for_post(self):
        if self.transfer.transfer_state != "IN_TRANSIT":
            raise ValidationError("This transfer is not in transit.")

    def stock_specs(self):
        t = self.transfer
        sent, objs, _ = _agg(t.lines.all())
        recd, robjs, rpk = _agg(self.lines.all())
        specs = []
        for k in set(sent) | set(recd):
            l = objs.get(k) or robjs.get(k)
            matched = min(sent.get(k, ZERO), recd.get(k, ZERO))
            if matched:
                specs.append(dict(unit=t.unit, item=l.item, count=l.count, lot=l.lot, qty=-matched,
                                  location=Location.TRANSIT, txn_type=TxnType.TRANSFER_IN,
                                  remarks=f"Acknowledged by {self.unit.code}"))
                specs.append(dict(item=l.item, count=l.count, lot=l.lot, qty=matched, packages=rpk.get(k, 0),
                                  store=self.to_store, txn_type=TxnType.TRANSFER_IN, remarks=f"From {t.unit.code}"))
        return specs

    def after_post(self, user):
        state = "DIFFERENCE" if self.transfer.differences() else "CLOSED"
        StockTransfer.objects.filter(pk=self.transfer_id).update(transfer_state=state)

    def before_reverse(self):
        if self.transfer.resolutions.filter(status=DocStatus.POSTED).exists():
            raise ValidationError("Reverse the difference resolution first.")

    def after_reverse(self, user):
        StockTransfer.objects.filter(pk=self.transfer_id).update(transfer_state="IN_TRANSIT")


class TransferReceiptLine(StockLineBase):
    QTY_RULE = "nonnegative"
    doc = models.ForeignKey(TransferReceipt, on_delete=models.CASCADE, related_name="lines")


class TransferResolution(TxnDocument):
    """Approved resolution of a transfer shortage / excess. Closes the transfer."""

    DOC_PREFIX = "TRD"
    DOC_KEY = "transfer_resolution"
    MODULE = "transfers"
    SHORT_CHOICES = [("WRITE_OFF", "Write off as transit loss"), ("RETURN_SOURCE", "Found at source - return to source stock")]
    EXCESS_CHOICES = [("ACCEPT", "Accept excess into destination stock"), ("REJECT", "Excess sent back - do not book")]

    transfer = models.ForeignKey(StockTransfer, on_delete=models.PROTECT, related_name="resolutions",
                                 limit_choices_to={"transfer_state": "DIFFERENCE"})
    shortage_action = models.CharField(max_length=15, choices=SHORT_CHOICES, default="WRITE_OFF")
    excess_action = models.CharField(max_length=10, choices=EXCESS_CHOICES, default="ACCEPT")
    investigation = models.TextField("Investigation findings")

    class Meta(TxnDocument.Meta):
        verbose_name = "Transfer difference resolution"

    def related_unit_ids(self):
        return [self.transfer.unit_id, self.transfer.to_unit_id] if self.transfer_id else [self.unit_id]

    @classmethod
    def unit_scope_q(cls, ids):
        return models.Q(unit_id__in=ids) | models.Q(transfer__unit_id__in=ids) | models.Q(transfer__to_unit_id__in=ids)

    def validate_for_post(self):
        if self.transfer.transfer_state != "DIFFERENCE":
            raise ValidationError("This transfer has no open difference.")

    def requires_approval(self):
        return True

    def stock_specs(self):
        t = self.transfer
        rec = t.posted_receipt()
        _, objs, _ = _agg(t.lines.all())
        _, robjs, _ = _agg(rec.lines.all())
        specs = []
        for k, diff in t.differences().items():
            l = objs.get(k) or robjs.get(k)
            base = dict(item=l.item, count=l.count, lot=l.lot)
            if diff < 0:   # shortage still sitting in transit at source
                short = -diff
                specs.append(dict(base, unit=t.unit, qty=-short, location=Location.TRANSIT,
                                  txn_type=TxnType.TRANSIT_LOSS if self.shortage_action == "WRITE_OFF" else TxnType.TRANSFER_IN,
                                  remarks="Transit shortage written off" if self.shortage_action == "WRITE_OFF" else "Shortage returned to source"))
                if self.shortage_action == "RETURN_SOURCE":
                    specs.append(dict(base, unit=t.unit, qty=short, store=t.from_store, txn_type=TxnType.TRANSFER_IN,
                                      remarks="Shortage found at source"))
            elif diff > 0 and self.excess_action == "ACCEPT":
                specs.append(dict(base, unit=t.to_unit, qty=diff, store=rec.to_store, txn_type=TxnType.TRANSIT_LOSS,
                                  remarks="Transit excess accepted"))
        return specs

    def after_post(self, user):
        StockTransfer.objects.filter(pk=self.transfer_id).update(transfer_state="CLOSED")

    def after_reverse(self, user):
        StockTransfer.objects.filter(pk=self.transfer_id).update(transfer_state="DIFFERENCE")
