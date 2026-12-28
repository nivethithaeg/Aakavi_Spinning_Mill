"""Fewer trips to the database server while a page is opened. Each trip takes about 0.1 s and a page needs 10 to 25.

On a GET the rows of a SELECT are kept in memory and used again for the same SELECT, on any page, until one of its tables
changes. A table's version is made of
- its AuditLog rows (core.signals writes one for every create, edit and delete): one query a page, sees every computer;
- the writes this server made itself, which also covers QuerySet.update(), where no AuditLog row is written.
REPORT_CACHE_SECONDS is the longest rows are kept, for a change made in the database by hand. 0 switches all of this off.

Never kept: logins and passwords (auth), sessions, the AuditLog itself, and tables without an audit trail. A POST never
uses kept rows, so the checks before saving always see the real stock.
"""
import re
import threading
import time
from collections import Counter
from contextlib import contextmanager
from functools import lru_cache
from hashlib import sha256

from django.apps import apps
from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import EmptyResultSet
from django.db import connection, transaction
from django.db.models import Count, Max
from django.db.models.sql.compiler import SQLCompiler
from django.db.models.sql.constants import MULTI, SINGLE

_now = threading.local()        # .page: the _Page of the GET this thread is answering
_writes, _lock = Counter(), threading.Lock()        # table -> how many requests of this server wrote to it


@lru_cache(maxsize=None)
def _tables():
    """{table: model label}, None for the tables that are never kept."""
    from .signals import _audited
    return {m._meta.db_table: m._meta.label if _audited(m) and not m._meta.auto_created and m._meta.app_label != "auth" else None
            for m in apps.get_models(include_auto_created=True)}


def _named(sql):
    """The tables of a statement. Names are always quoted; a column of the same name only means one more table to watch."""
    return {name for name in re.findall(r'"([^"]+)"', sql) if name in _tables()}


def _audit_versions():
    from .models import AuditLog
    rows = AuditLog.objects.exclude(action__in=("LOGIN", "LOGOUT", "LOGIN_FAILED")).order_by()
    return {label: (last, n) for label, last, n in rows.values_list("model").annotate(Max("pk"), Count("pk"))}


class _Page:
    """The versions as they were when the page started: rows read later are never kept under a newer version."""

    def __init__(self):
        with _lock:
            self.writes = dict(_writes)
        self.wrote = False
        self._audit = None

    @property
    def audit(self):
        if self._audit is None:
            self._audit = _audit_versions()
        return self._audit


def data_version():
    """Changes with every create, edit and delete of any entry."""
    page = getattr(_now, "page", None) or _Page()
    return sorted(page.audit.items()), sorted(page.writes.items())


_execute_sql = SQLCompiler.execute_sql


def _kept_execute_sql(self, result_type=MULTI, *args, **kwargs):
    page = getattr(_now, "page", None)
    if page is None or page.wrote or result_type not in (MULTI, SINGLE) or self.query.select_for_update:
        return _execute_sql(self, result_type, *args, **kwargs)
    try:
        sql, params = self.as_sql()
    except EmptyResultSet:
        return _execute_sql(self, result_type, *args, **kwargs)
    names = sorted(_named(sql))
    if not names or any(_tables()[name] is None for name in names):
        return _execute_sql(self, result_type, *args, **kwargs)
    version = [(name, page.audit.get(_tables()[name]), page.writes.get(name, 0)) for name in names]
    key = "sql:" + sha256(repr((sql, params, result_type, version)).encode()).hexdigest()
    found = cache.get(key)
    if found is None:
        rows = _execute_sql(self, result_type, *args, **kwargs)
        if result_type == MULTI:
            rows = [list(chunk) for chunk in rows or []]
        found = (rows,)
        if not page.wrote:
            cache.set(key, found, settings.REPORT_CACHE_SECONDS)
    return found[0]


SQLCompiler.execute_sql = _kept_execute_sql


@contextmanager
def kept_rows():
    """Keeps and uses rows as during a GET, for work outside a request (core.warm)."""
    _now.page = _Page()
    try:
        yield
    finally:
        _now.page = None


class QueryCacheMiddleware:
    """Keeps rows during a GET, and notes the tables every request writes to."""

    IDLE = 60       # seconds; a connection used more recently is not tested again before use, which is a trip of its own

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if connection.connection is not None and time.monotonic() - getattr(_now, "used", -self.IDLE) < self.IDLE:
            connection.health_check_done = True
        if not settings.REPORT_CACHE_SECONDS:
            return self._finish(request)
        page = _Page()
        written = set()

        def note(execute, sql, params, many, context):
            if sql.lstrip()[:6].upper() in ("INSERT", "UPDATE", "DELETE"):
                names = _named(sql) - {"Seen Alerts"}       # no figure depends on it
                written.update(names)
                page.wrote = page.wrote or any(_tables()[n] for n in names)
            return execute(sql, params, many, context)

        _now.page = page if request.method in ("GET", "HEAD") else None
        try:
            with connection.execute_wrapper(note):
                return self._finish(request)
        finally:
            _now.page = None
            if written:         # after the commit
                with _lock:
                    _writes.update(written)

    def _finish(self, request):
        try:
            return self.get_response(request)
        finally:
            _now.used = time.monotonic()


class AtomicPostMiddleware:
    """A request that saves is one transaction: all of it is saved or nothing. Last of the middleware. This is what
    ATOMIC_REQUESTS does, except that opening a page is left out: BEGIN and COMMIT are two trips."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view, args, kwargs):
        if request.method in ("GET", "HEAD", "OPTIONS", "TRACE"):
            return None
        return transaction.atomic(view)(request, *args, **kwargs)
