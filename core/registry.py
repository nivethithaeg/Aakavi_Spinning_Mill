"""Declarative registry of every screen in the ERP.

DocType   - workflow documents (TxnDocument subclasses): draft/submit/approve/post/reverse.
RecordType - masters and simple records (CRUD without ledger posting; owner / admin may delete if unused).
"""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from . import models as core_models


def attr(obj, path):
    for part in path.split("."):
        if obj is None:
            return None
        obj = getattr(obj, part, None)
        if callable(obj) and not hasattr(obj, "all"):
            obj = obj()
    return obj


class DocType:
    def __init__(self, model, title, menu, fields, columns, line_fields=None, search=("doc_no", "remarks"),
                 filters=(), prefill=None, line_extra=3, links=None, plural=None, line_title="Lines",
                 detail_fields=None, show_in_menu=True, related=(), fields_template=None, group_by=None):
        self.model = model
        self.key = model.DOC_KEY
        self.module = model.MODULE
        self.title = title
        self.plural = plural or title + "s"
        self.menu = menu
        self.fields = fields
        self.columns = columns
        self.line_fields = line_fields
        self.search = search
        self.filters = filters
        self.prefill = prefill
        self.line_extra = line_extra
        self.links = links or (lambda obj, user: [])
        self.line_title = line_title
        self.detail_fields = detail_fields
        self.show_in_menu = show_in_menu
        self.related = related                  # foreign keys shown in the list, fetched in one query
        self.fields_template = fields_template  # custom layout for the form fields
        self.group_by = group_by                # (column label, field): the list is grouped by this name
        self.is_doc = True

    @property
    def line_model(self):
        if not self.line_fields:
            return None
        return self.model.lines.rel.related_model


class RecordType:
    def __init__(self, model, key, title, menu, module, fields, columns, search=(), filters=(), unit_field=None,
                 date_field=None, actions=(), plural=None, sensitive=None, on_create=None, editable=None,
                 creatable=True, inlines=None, order=None, show_in_menu=True, links=None, deletable=True):
        self.model = model
        self.key = key
        self.title = title
        self.plural = plural or title + "s"
        self.menu = menu
        self.module = module
        self.fields = fields
        self.columns = columns
        self.search = search
        self.filters = filters
        self.unit_field = unit_field
        self.date_field = date_field
        self.actions = actions
        self.sensitive = sensitive or {}
        self.on_create = on_create
        self.editable = editable or (lambda obj: True)
        self.creatable = creatable
        self.deletable = deletable   # owner / admin only, and only while editable
        self.inlines = inlines
        self.order = order
        self.show_in_menu = show_in_menu
        self.links = links or (lambda obj, user: [])
        self.is_doc = False


class Action:
    def __init__(self, code, label, level, func, condition=lambda o: True, style="primary", confirm=None, needs_reason=False):
        self.code, self.label, self.level, self.func = code, label, level, func
        self.condition, self.style, self.confirm, self.needs_reason = condition, style, confirm, needs_reason


DOCS = {}
RECORDS = {}


def _d(doc):
    DOCS[doc.key] = doc


def _r(rec):
    RECORDS[rec.key] = rec


def build():
    if DOCS:
        return
    from expenses.models import Expense, ExpenseCategory

    _d(DocType(Expense, "Expense", "Accounts", plural="Daily expenses",
               fields=["unit", "date", "department", "category", "description", "amount", "payment_mode",
                       "payment_status", "payment_ref", "payee", "bill_no", "bill", "remarks"],
               columns=[("Doc No.", "doc_no"), ("Date", "date"), ("Party name", "payee"), ("Unit", "unit.code"), ("Category", "category"),
                        ("Description", "description"), ("Mode", "get_payment_mode_display"),
                        ("Amount", "amount"), ("Bill", lambda o: bool(o.bill)), ("Approval", "get_status_display"),
                        ("Status", "get_payment_status_display")],
               search=("doc_no", "description", "payee", "bill_no"), related=("category",), group_by=("Party name", "payee"),
               filters=("category", "department", "payment_mode", "payment_status")))
    _r(RecordType(ExpenseCategory, "expcat", "Expense category", "Masters", "masters", ["group", "name", "active"],
                  [("Group", "get_group_display"), ("Name", "name"), ("Active", "active")], plural="Expense categories",
                  filters=("group",)))
