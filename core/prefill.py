"""Pre-fill hooks for new documents created from another document
(e.g. receipt from a dispatch) and related-document links on detail pages."""
from django.urls import reverse

from .models import DocStatus


def _get(model, pk):
    try:
        return model.objects.get(pk=pk)
    except (model.DoesNotExist, ValueError, TypeError):
        return None


def link(key, label, **params):
    from urllib.parse import urlencode
    return (label, reverse("doc_create", args=[key]) + ("?" + urlencode(params) if params else ""))


# --------------------------------------------------------------- doubling
def party_rate(request, initial, lines):
    from masters.models import Party
    p = _get(Party, request.GET.get("party"))
    if p:
        initial.setdefault("job_rate", p.default_job_rate)
        initial.setdefault("conversion_rate", p.default_job_rate)
    return initial, lines


def doubling_receipt(request, initial, lines):
    from jobwork.models import DoublingDispatch
    d = _get(DoublingDispatch, request.GET.get("dispatch"))
    if d:
        initial.update(unit=d.unit_id, dispatch=d.pk, job_rate=d.job_rate, count=d.expected_count_id, lot=d.lot)
        if request.GET.get("receipt_type") == "SHORTAGE":
            initial.update(receipt_type="SHORTAGE", process_loss_kg=d.reconciliation()["pending"], received_kg=0)
    return initial, lines


def doubling_links(obj, user):
    if obj.status == DocStatus.POSTED and obj.reconciliation()["pending"] > 0:
        return [link("doubling_receipt", "Record receipt from job worker", dispatch=obj.pk),
                link("doubling_receipt", "Settle shortage / process loss", dispatch=obj.pk, receipt_type="SHORTAGE")]
    return []


# --------------------------------------------------------------- conversion
def conversion_child(request, initial, lines):
    from conversion.models import ConversionDispatch
    d = _get(ConversionDispatch, request.GET.get("dispatch"))
    if d:
        initial.update(unit=d.unit_id, dispatch=d.pk, yarn_item=d.intended_item_id, count=d.intended_count_id,
                       received_kg=d.net_kg, bales_received=d.bale_count)
    return initial, lines


def conversion_links(obj, user):
    out = []
    if obj.status == DocStatus.POSTED:
        if not obj.acks.filter(status=DocStatus.POSTED).exists():
            out.append(link("conversion_ack", "Record party acknowledgement", dispatch=obj.pk))
        if obj.balance()["pending"] > 0:
            out.append(link("conversion_return", "Record yarn return / wastage", dispatch=obj.pk))
            out.append(("Record WIP statement", reverse("rec_create", args=["cnvstatement"]) + f"?dispatch={obj.pk}"))
    return out


# --------------------------------------------------------------- transfers
def transfer_receipt(request, initial, lines):
    from transfers.models import StockTransfer
    t = _get(StockTransfer, request.GET.get("transfer"))
    if t:
        initial.update(unit=t.to_unit_id, transfer=t.pk)
        lines = [dict(item=l.item_id, count=l.count_id, lot=l.lot, qty=l.qty, packages=l.packages)
                 for l in t.lines.all()]
    return initial, lines


def transfer_resolution(request, initial, lines):
    from transfers.models import StockTransfer
    t = _get(StockTransfer, request.GET.get("transfer"))
    if t:
        initial.update(unit=t.to_unit_id, transfer=t.pk)
    return initial, lines


def transfer_links(obj, user):
    if obj.transfer_state == "IN_TRANSIT":
        return [link("transfer_receipt", "Acknowledge receipt at destination", transfer=obj.pk)]
    if obj.transfer_state == "DIFFERENCE":
        return [link("transfer_resolution", "Resolve shortage / excess", transfer=obj.pk)]
    return []


# --------------------------------------------------------------- quality
def qstatus(request, initial, lines):
    g = request.GET
    if g.get("item"):
        initial.update(action=g.get("action", "HOLD"), unit=g.get("unit"), reason=g.get("reason", ""))
        lines = [dict(item=g.get("item"), count=g.get("count") or None, lot=g.get("lot", ""), qty=g.get("qty") or None)]
    return initial, lines


# --------------------------------------------------------------- purchase / sales
def grn_from_po(request, initial, lines):
    from trade.models import PurchaseOrder
    po = _get(PurchaseOrder, request.GET.get("po"))
    if po:
        initial.update(unit=po.unit_id, party=po.party_id, po=po.pk)
        lines = []
        for l in po.lines.all():
            pending = l.qty - l.received_qty()
            if pending > 0:
                lines.append(dict(item=l.item_id, count=l.count_id, qty=pending, rate=l.rate, gst_pct=l.gst_pct))
    return initial, lines


def po_links(obj, user):
    if obj.status == DocStatus.POSTED and not obj.closed_at:
        return [link("grn", "Receive goods against this PO", po=obj.pk)]
    return []
