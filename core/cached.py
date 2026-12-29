"""Keeps the worked-out figures of the slow pages (dashboard, alerts, inventory) until an entry changes, see
core/querycache.py. REPORT_CACHE_SECONDS is the longest they are kept; 0 (on a laptop and in the tests) keeps nothing.
"""
from hashlib import sha256

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from .querycache import data_version


def cached(name, key, make, fresh=False):
    """make(), or what it gave before for the same key on the same day with the same data. `fresh`: work it out again."""
    if not settings.REPORT_CACHE_SECONDS:
        return make()
    # the version as it was before make(): an entry saved meanwhile never leaves old figures under the new version
    whole = repr((key, data_version(), timezone.localdate()))
    where = f"{name}:{sha256(whole.encode()).hexdigest()}"
    found = None if fresh else cache.get(where)
    if found is None:
        found = make()
        cache.set(where, found, settings.REPORT_CACHE_SECONDS)
    return found
