"""Field-level audit trail for every ERP model (create / update / delete)."""
import datetime
from decimal import Decimal

from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver

from .middleware import get_current_user

AUDITED_APPS = {
    "core", "sales", "purchase", "spinning", "stock_transfer", "doubling", "masters", "inventory", "expenses", "production", "jobwork", "conversion",
    "transfers", "hr", "trade", "quality", "maintenance", "auth",
}
SKIP_MODELS = {"AuditLog", "StockMove", "LedgerEntry", "DocSequence", "Session"}
SKIP_FIELDS = {"modified_at", "last_login", "password"}


def _val(v):
    if isinstance(v, (datetime.date, datetime.datetime, datetime.time, Decimal)):
        return str(v)
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, (list, dict)):
        return v
    return str(v)


def _snapshot(instance):
    data = {}
    for f in instance._meta.concrete_fields:
        if f.name in SKIP_FIELDS:
            continue
        try:
            data[f.name] = _val(getattr(instance, f.attname))
        except Exception:
            pass
    return data


def _audited(sender):
    return sender._meta.app_label in AUDITED_APPS and sender.__name__ not in SKIP_MODELS


@receiver(pre_save)
def _pre_save(sender, instance, raw=False, **kwargs):
    if raw or not _audited(sender) or not instance.pk:
        return
    try:
        old = sender._default_manager.get(pk=instance.pk)
        instance._audit_before = _snapshot(old)
    except sender.DoesNotExist:
        pass


@receiver(post_save)
def _post_save(sender, instance, created, raw=False, **kwargs):
    if raw or not _audited(sender):
        return
    from .models import AuditLog

    after = _snapshot(instance)
    if created:
        changes = {k: [None, v] for k, v in after.items() if v not in (None, "")}
        action = "CREATE"
    else:
        before = getattr(instance, "_audit_before", {})
        changes = {k: [before.get(k), v] for k, v in after.items() if before.get(k) != v}
        if not changes:
            return
        action = "UPDATE"
    user = get_current_user()
    AuditLog.objects.create(
        user=user if (user and user.is_authenticated) else None,
        action=action, model=sender._meta.label, object_id=str(instance.pk),
        object_repr=str(instance)[:250], changes=changes,
    )


@receiver(post_delete)
def _post_delete(sender, instance, **kwargs):
    if not _audited(sender):
        return
    from .models import AuditLog

    user = get_current_user()
    AuditLog.objects.create(
        user=user if (user and user.is_authenticated) else None,
        action="DELETE", model=sender._meta.label, object_id=str(instance.pk),
        object_repr=str(instance)[:250], changes=_snapshot(instance),
    )
