from urllib.parse import urlencode

from django.urls import reverse


def set_tester(request, obj):
    obj.tested_by = request.user


def links(obj, user):
    out = []
    params = dict(unit=obj.unit_id, item=obj.item_id, count=obj.count_id or "", lot=obj.lot,
                  reason=f"Quality test QT-{obj.pk}: {obj.get_result_display()}")
    if obj.result in ("HOLD", "REJECT"):
        out.append(("Block this lot (move stock to quality hold)",
                    reverse("doc_create", args=["qstatus"]) + "?" + urlencode(dict(params, action="HOLD"))))
    if obj.result == "PASS":
        out.append(("Release this lot from hold",
                    reverse("doc_create", args=["qstatus"]) + "?" + urlencode(dict(params, action="RELEASE"))))
    out.append(("Stock of this lot", reverse("stock_ledger") + "?" + urlencode({"item": obj.item_id, "lot": obj.lot})))
    return out
