"""Keeps the worked-out figures of the slow pages (dashboard, alerts, inventory) until an entry changes.

Every create, edit, delete and login writes a row in AuditLog (core.signals), so its last id and row count are the version
of the data: one small query shows whether the kept figures still hold. REPORT_CACHE_SECONDS is the longest they are kept,
for changes that write no AuditLog row; 0 (on a laptop and in the tests) keeps nothing.
"""
from hashlib import sha256

from django.conf import settings
from django.core.cache import cache
from django.db.models import Count, Max
from django.utils import timezone


def cached(name, key, make):
    """make(), or what it gave before for the same key on the same day with the same data."""
    if not settings.REPORT_CACHE_SECONDS:
        return make()
    from .models import AuditLog

    # read before make(): an entry saved meanwhile gives a new version, never old figures under the new one
    version = AuditLog.objects.order_by().aggregate(last=Max("pk"), rows=Count("pk"))
    whole = repr((key, version["last"], version["rows"], timezone.localdate()))
    where = f"{name}:{sha256(whole.encode()).hexdigest()}"
    found = cache.get(where)
    if found is None:
        found = make()
        cache.set(where, found, settings.REPORT_CACHE_SECONDS)
    return found
