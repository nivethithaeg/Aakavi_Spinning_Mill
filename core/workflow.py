"""Document workflow: submit, approve, post, cancel, reverse, close, clone.

Posting writes stock and party ledger rows atomically. Posted documents are
never deleted; reversal writes opposite rows and keeps the original visible.
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.db.models import ProtectedError
from django.utils import timezone

from .models import Attachment, DocStatus, audit, full_control, has_perm, user_unit_ids


def _check_unit(doc, user):
    if user.is_superuser:
        return
    allowed = set(user_unit_ids(user))
    if not allowed.intersection(doc.related_unit_ids()):
        raise PermissionDenied("You do not have access to this unit.")


def can(user, doc, level):
    return has_perm(user, doc.MODULE, level)


def require(user, doc, level):
    if not can(user, doc, level):
        raise PermissionDenied(f"You need '{level}' permission on {doc.MODULE}.")
    _check_unit(doc, user)


def can_edit(user, doc):
    """Drafts: anyone with edit rights. After submission: owner / admin, when the type has no ledger rows."""
    if not can(user, doc, "edit"):
        return False
    if doc.is_editable:
        return True
    return doc.CORRECTABLE and full_control(user) and doc.status not in (DocStatus.CANCELLED, DocStatus.REVERSED)


def can_delete(user, doc):
    return full_control(user) and can(user, doc, "approve") and doc.is_deletable


def delete_object(obj):
    """Delete a document or record with its attachments, unless other entries use it. The audit log keeps a copy."""
    ct, pk = ContentType.objects.get_for_model(type(obj)), obj.pk
    try:
        with transaction.atomic():
            obj.delete()
            Attachment.objects.filter(content_type=ct, object_id=pk).delete()
    except ProtectedError as e:
        used = sorted({str(o._meta.verbose_name) for o in e.protected_objects})
        raise ValidationError(f"{obj} cannot be deleted because it is used in: {', '.join(used)}.")


def delete(doc, user):
    require(user, doc, "approve")
    if not full_control(user):
        raise PermissionDenied("Only the owner or administrator can delete.")
    delete_object(doc)


def _validate_lines(doc):
    if hasattr(doc, "lines"):
        lines = list(doc.lines.all())
        if not lines and getattr(doc, "LINES_REQUIRED", True):
            raise ValidationError("Add at least one line before submitting.")
        for l in lines:
            rule = getattr(l, "QTY_RULE", "positive")
            q = getattr(l, "qty", None)
            if q is not None:
                bad = (rule == "positive" and q <= 0) or (rule == "nonzero" and q == 0) or \
                      (rule == "nonnegative" and q < 0)
                if bad:
                    raise ValidationError(f"Line quantity is not valid for {l} ({rule}).")
            l.full_clean(exclude=["doc"])
    doc.full_clean()


def submit(doc, user):
    require(user, doc, "edit")
    if doc.status != DocStatus.DRAFT:
        raise ValidationError("Only drafts can be submitted.")
    _validate_lines(doc)
    doc.validate_for_post()
    doc.status = DocStatus.SUBMITTED
    doc.submitted_by, doc.submitted_at = user, timezone.now()
    doc.save()
    audit(user, "SUBMIT", doc)
    if not doc.requires_approval():
        _approve(doc, user, auto=True)
        post(doc, user, auto=True)


def _approve(doc, user, auto=False):
    doc.status = DocStatus.APPROVED
    doc.approved_by, doc.approved_at = user, timezone.now()
    doc.save()
    audit(user, "AUTO_APPROVE" if auto else "APPROVE", doc)


def approve(doc, user):
    require(user, doc, "approve")
    if doc.status != DocStatus.SUBMITTED:
        raise ValidationError("Only submitted documents can be approved.")
    _approve(doc, user)
    post(doc, user, auto=True)


def return_to_draft(doc, user, reason=""):
    require(user, doc, "approve")
    if doc.status not in (DocStatus.SUBMITTED, DocStatus.APPROVED):
        raise ValidationError("Only submitted/approved (unposted) documents can be returned.")
    doc.status = DocStatus.DRAFT
    doc.save()
    audit(user, "RETURN_TO_DRAFT", doc, note=reason)


def post(doc, user, auto=False):
    if not auto:
        require(user, doc, "approve")
    if doc.status != DocStatus.APPROVED:
        raise ValidationError("Only approved documents can be posted.")

    with transaction.atomic():
        doc.validate_for_post()
        moves, ledger = doc.stock_specs(), doc.ledger_specs()
        if moves:
            from inventory.services import post_moves
            post_moves(doc, moves, user)
        if ledger:
            from trade.services import post_ledger
            post_ledger(doc, ledger, user)
        doc.status = DocStatus.POSTED
        doc.posted_by, doc.posted_at = user, timezone.now()
        doc.save()
        doc.after_post(user)
        audit(user, "POST", doc)


def cancel(doc, user, reason):
    if doc.status == DocStatus.DRAFT and doc.created_by_id == user.pk:
        require(user, doc, "edit")
    else:
        require(user, doc, "approve")
    if doc.status not in (DocStatus.DRAFT, DocStatus.SUBMITTED, DocStatus.APPROVED):
        raise ValidationError("Posted documents must be reversed, not cancelled.")
    if not reason:
        raise ValidationError("A reason is required.")
    doc.status = DocStatus.CANCELLED
    doc.close_reason = reason
    doc.closed_by, doc.closed_at = user, timezone.now()
    doc.save()
    audit(user, "CANCEL", doc, note=reason)


def reverse(doc, user, reason):
    require(user, doc, "approve")
    if doc.status != DocStatus.POSTED:
        raise ValidationError("Only posted documents can be reversed.")
    if not reason:
        raise ValidationError("A reason is required for reversal.")

    with transaction.atomic():
        doc.before_reverse()
        today = timezone.localdate()
        if not doc.CORRECTABLE:   # these types write no stock or ledger rows
            from inventory.services import reverse_moves
            from trade.services import reverse_ledger
            reverse_moves(doc, user, date=today)
            reverse_ledger(doc, user, date=today)
        doc.status = DocStatus.REVERSED
        doc.close_reason = reason
        doc.closed_by, doc.closed_at = user, timezone.now()
        doc.save()
        doc.after_reverse(user)
        audit(user, "REVERSE", doc, note=reason)


def clone_as_draft(doc, user):
    """Copy a (usually reversed) document into a new draft for correction."""
    require(user, doc, "edit")
    model = type(doc)
    skip = {"id", "doc_no", "status", "created_by", "created_at", "modified_by", "modified_at", "submitted_by",
            "submitted_at", "approved_by", "approved_at", "posted_by", "posted_at", "closed_by", "closed_at",
            "close_reason", "correction_of"}
    data = {f.attname: getattr(doc, f.attname) for f in model._meta.concrete_fields if f.name not in skip}
    with transaction.atomic():
        new = model(**data)
        new.status = DocStatus.DRAFT
        new.created_by = new.modified_by = user
        new.correction_of = doc.doc_no
        new.save()
        if hasattr(doc, "lines"):
            for l in doc.lines.all():
                lmodel = type(l)
                ldata = {f.attname: getattr(l, f.attname) for f in lmodel._meta.concrete_fields
                         if f.name not in ("id", "doc")}
                lmodel.objects.create(doc=new, **ldata)
        audit(user, "CLONE", new, note=f"Correction copy of {doc.doc_no}")
    return new
