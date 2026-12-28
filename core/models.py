from decimal import Decimal

from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils import timezone

from . import roles


# ---------------------------------------------------------------- organisation
class Unit(models.Model):
    code = models.CharField(max_length=10, unique=True, help_text="Short code used in document numbers, e.g. U1")
    name = models.CharField(max_length=120)
    legal_entity = models.CharField(max_length=200, blank=True)
    gstin = models.CharField("GSTIN", max_length=20, blank=True)
    address = models.TextField(blank=True)
    phone = models.CharField(max_length=40, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return self.name


class Store(models.Model):
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="stores")
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=120)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["unit", "code"]
        unique_together = [("unit", "code")]

    def __str__(self):
        return f"{self.unit.code} / {self.name}"


class Department(models.Model):
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=100)
    is_production = models.BooleanField(default=False, help_text="A production stage that records output/wastage")
    stage_order = models.PositiveIntegerField(default=0, help_text="Order of the production stage in the process")
    wastage_threshold_pct = models.DecimalField(
        max_digits=6, decimal_places=2, null=True, blank=True,
        help_text="Alert when department wastage % (on the configured basis) exceeds this",
    )
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["stage_order", "name"]

    def __str__(self):
        return self.name


# ---------------------------------------------------------------- users
class UserProfile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    role = models.CharField(max_length=20, choices=roles.ROLE_CHOICES, default=roles.STORES)
    all_units = models.BooleanField(default=False, help_text="Access to every unit (owner / head office)")
    units = models.ManyToManyField(Unit, blank=True, help_text="Units this user may see and post to")
    allow_negative_stock = models.BooleanField(
        default=False, help_text="Explicit authority to post transactions that drive stock negative (audited)"
    )
    extra_permissions = models.JSONField(
        default=dict, blank=True,
        help_text='Per-user overrides, e.g. {"sales": "view", "expenses": "approve"}',
    )
    phone = models.CharField(max_length=20, blank=True)

    def __str__(self):
        return f"{self.user.get_username()} ({self.get_role_display()})"

    def level(self, module):
        base = roles.role_level(self.role, module)
        extra = roles.LEVELS.get((self.extra_permissions or {}).get(module, ""), 0)
        return max(base, extra)

    def unit_ids(self):
        if self.all_units or self.role in (roles.OWNER, roles.ADMIN):
            return list(Unit.objects.values_list("id", flat=True))
        return list(self.units.values_list("id", flat=True))


def get_profile(user):
    if not user or not user.is_authenticated:
        return None
    profile = getattr(user, "_erp_profile", None)
    if profile is None:
        profile, _ = UserProfile.objects.get_or_create(
            user=user, defaults={"role": roles.OWNER if user.is_superuser else roles.STORES,
                                 "all_units": user.is_superuser}
        )
        user._erp_profile = profile
    return profile


def has_perm(user, module, level="view"):
    if user is None or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    return get_profile(user).level(module) >= roles.LEVELS[level]


def full_control(user):
    """Owner / ERP administrator: may delete entries and correct posted documents (see TxnDocument.CORRECTABLE)."""
    if user is None or not user.is_authenticated:
        return False
    return user.is_superuser or get_profile(user).role in roles.FULL_CONTROL_ROLES


def user_unit_ids(user):
    ids = getattr(user, "_erp_units", None)     # request.user is new on every request
    if ids is None:
        ids = user._erp_units = list(Unit.objects.values_list("id", flat=True)) if user.is_superuser else get_profile(user).unit_ids()
    return list(ids)


# ---------------------------------------------------------------- configuration
class Config(models.Model):
    """Key/value business settings editable by the administrator."""

    DEFAULTS = {
        "expense_approval_limit": ("5000", "Expenses above this amount (Rs) need approval"),
        "transfer_ack_hours": ("48", "Alert if an inter-unit transfer is not acknowledged within these hours"),
        "doubling_tolerance_pct": ("1.0", "Allowed unexplained loss % on doubling dispatches"),
        "doubling_unreconciled_days": ("30", "Alert when a doubling dispatch is unreconciled this many days after expected return"),
        "conversion_tolerance_pct": ("2.0", "Allowed unexplained loss % on conversion dispatches"),
        "wastage_basis": ("FIBRE_INPUT", "Denominator for wastage %: FIBRE_INPUT (fibre consumed kg) or PRODUCTION (yarn produced kg)"),
        "production_deviation_pct": ("15", "Alert when machine production is below target by more than this %"),
        "late_grace_minutes": ("10", "Grace minutes before an arrival is counted late"),
        "owner_report_emails": ("", "Comma separated e-mails for the daily owner report"),
        "company_name": ("AAKAVI Spinning Mills", "Company name printed on documents"),
    }

    key = models.CharField(max_length=60, unique=True)
    value = models.CharField(max_length=500, blank=True)
    description = models.CharField(max_length=250, blank=True)

    class Meta:
        ordering = ["key"]

    def __str__(self):
        return f"{self.key} = {self.value}"

    @classmethod
    def get(cls, key, default=None):
        obj = cls.objects.filter(key=key).first()
        if obj is not None:
            return obj.value
        if key in cls.DEFAULTS:
            return cls.DEFAULTS[key][0]
        return default

    @classmethod
    def get_decimal(cls, key):
        try:
            return Decimal(str(cls.get(key) or "0"))
        except Exception:
            return Decimal("0")

    @classmethod
    def ensure_defaults(cls):
        for k, (v, d) in cls.DEFAULTS.items():
            cls.objects.get_or_create(key=k, defaults={"value": v, "description": d})


class ApprovalRule(models.Model):
    """Which document types need an approver before posting, and above what value."""

    doc_key = models.CharField(max_length=40, unique=True)
    requires_approval = models.BooleanField(default=True)
    threshold = models.DecimalField(
        max_digits=14, decimal_places=2, null=True, blank=True,
        help_text="If set, approval is needed only when the document value/quantity exceeds this",
    )

    def __str__(self):
        return self.doc_key


class DocSequence(models.Model):
    prefix = models.CharField(max_length=20)
    unit_code = models.CharField(max_length=10)
    fy = models.CharField(max_length=4)
    last = models.PositiveIntegerField(default=0)

    class Meta:
        unique_together = [("prefix", "unit_code", "fy")]

    @staticmethod
    def fy_code(d):
        start = d.year if d.month >= 4 else d.year - 1
        return f"{start % 100:02d}{(start + 1) % 100:02d}"

    @classmethod
    def next_number(cls, prefix, unit_code, d):
        fy = cls.fy_code(d)
        with transaction.atomic():
            seq, _ = cls.objects.select_for_update().get_or_create(prefix=prefix, unit_code=unit_code, fy=fy)
            seq.last += 1
            seq.save(update_fields=["last"])
            return f"{prefix}/{unit_code}/{fy}/{seq.last:05d}"


# ---------------------------------------------------------------- audit
class AuditLog(models.Model):
    timestamp = models.DateTimeField(default=timezone.now, db_index=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    action = models.CharField(max_length=30, db_index=True)
    model = models.CharField(max_length=80, db_index=True)
    object_id = models.CharField(max_length=40, db_index=True)
    object_repr = models.CharField(max_length=250)
    changes = models.JSONField(default=dict, blank=True)
    note = models.TextField(blank=True)

    class Meta:
        ordering = ["-timestamp"]

    def __str__(self):
        return f"{self.timestamp:%Y-%m-%d %H:%M} {self.user} {self.action} {self.model} {self.object_repr}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Audit log entries are immutable")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Audit log entries cannot be deleted")


def audit(user, action, obj, note="", changes=None):
    AuditLog.objects.create(
        user=user if (user and user.is_authenticated) else None,
        action=action,
        model=obj._meta.label,
        object_id=str(obj.pk),
        object_repr=str(obj)[:250],
        changes=changes or {},
        note=note,
    )


class SeenAlerts(models.Model):
    """The alerts a user has looked at: the bell counts only the others."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    keys = models.JSONField(default=list)

    class Meta:
        db_table = "Seen Alerts"


class HiddenOption(models.Model):
    """A dropdown value deleted while saved entries still use it: it leaves the dropdown, the old entries keep it."""

    model = models.CharField(max_length=80)          # e.g. "sales.SalesCategory"
    value = models.CharField(max_length=80)
    reason = models.TextField(blank=True)
    hidden_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    hidden_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "Hidden Dropdown Value"
        unique_together = [("model", "value")]

    def __str__(self):
        return f"{self.model}: {self.value}"

    @classmethod
    def values(cls, model):
        return set(cls.objects.filter(model=model._meta.label).values_list("value", flat=True))


# ---------------------------------------------------------------- attachments (document management)
def attachment_path(instance, filename):
    return f"attachments/{timezone.now():%Y/%m}/{filename}"


class Attachment(models.Model):
    KIND_CHOICES = [
        ("BILL", "Bill / Invoice"), ("CHALLAN", "Challan"), ("WEIGHMENT", "Weighment slip"),
        ("TEST", "Test report"), ("PHOTO", "Photo"), ("OTHER", "Other"),
    ]
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveBigIntegerField()
    target = GenericForeignKey("content_type", "object_id")
    kind = models.CharField(max_length=20, choices=KIND_CHOICES, default="OTHER")
    file = models.FileField(upload_to=attachment_path)
    description = models.CharField(max_length=200, blank=True)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-uploaded_at"]
        indexes = [models.Index(fields=["content_type", "object_id"])]

    def __str__(self):
        return self.description or self.file.name


# ---------------------------------------------------------------- transaction document base
class DocStatus(models.TextChoices):
    DRAFT = "DRAFT", "Draft"
    SUBMITTED = "SUBMITTED", "Submitted"
    APPROVED = "APPROVED", "Approved"
    POSTED = "POSTED", "Posted"
    CANCELLED = "CANCELLED", "Cancelled"
    REVERSED = "REVERSED", "Reversed"


class TxnDocument(models.Model):
    """Abstract base for every business transaction.

    Workflow: DRAFT -> SUBMITTED -> APPROVED -> POSTED; drafts/submitted can be
    CANCELLED; posted documents are never deleted, only REVERSED (which writes
    opposite ledger entries).
    Subclasses describe their effect through stock_specs() and ledger_specs();
    the workflow engine (core.workflow) turns those into ledger rows.
    """

    DOC_PREFIX = "DOC"
    DOC_KEY = ""          # registry key, used for URLs and approval rules
    MODULE = ""           # roles module code
    CORRECTABLE = False   # True only if posting writes no stock / party ledger rows: owner and admin may then
                          # edit or delete the document even after posting

    doc_no = models.CharField("Doc No.", max_length=40, unique=True, blank=True, editable=False)
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="+")
    date = models.DateField(default=timezone.localdate, db_index=True)
    status = models.CharField(max_length=12, choices=DocStatus.choices, default=DocStatus.DRAFT, db_index=True, editable=False)
    remarks = models.TextField(blank=True)

    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+", editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    modified_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+", editable=False)
    modified_at = models.DateTimeField(auto_now=True)
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+", editable=False)
    submitted_at = models.DateTimeField(null=True, blank=True, editable=False)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+", editable=False)
    approved_at = models.DateTimeField(null=True, blank=True, editable=False)
    posted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+", editable=False)
    posted_at = models.DateTimeField(null=True, blank=True, editable=False)
    closed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+", editable=False)
    closed_at = models.DateTimeField(null=True, blank=True, editable=False)
    close_reason = models.TextField(blank=True, editable=False)
    correction_of = models.CharField(max_length=40, blank=True, editable=False, help_text="Doc No. this draft corrects")

    class Meta:
        abstract = True
        ordering = ["-date", "-id"]

    def __str__(self):
        return self.doc_no or f"{self.DOC_PREFIX} (new)"

    # --- numbering
    def save(self, *args, **kwargs):
        if not self.doc_no:
            self.doc_no = DocSequence.next_number(self.DOC_PREFIX, self.unit.code, self.date)
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if not self.is_deletable:
            raise ValidationError("Posted documents cannot be deleted. Reverse it instead.")
        return super().delete(*args, **kwargs)

    # --- hooks for subclasses
    @property
    def is_editable(self):
        return self.status == DocStatus.DRAFT

    @property
    def is_deletable(self):
        return self.CORRECTABLE or self.status not in (DocStatus.POSTED, DocStatus.REVERSED)

    def before_correct(self):
        """Raise ValidationError if dependants prevent editing after submission."""

    def approval_value(self):
        """Value compared with ApprovalRule.threshold (amount or quantity)."""
        return None

    def requires_approval(self):
        rule = ApprovalRule.objects.filter(doc_key=self.DOC_KEY).first()
        if rule is None:
            return True
        if not rule.requires_approval:
            return False
        if rule.threshold is not None:
            v = self.approval_value()
            return v is None or Decimal(v) > rule.threshold
        return True

    def validate_for_post(self):
        """Raise ValidationError if the document cannot be posted."""

    def stock_specs(self):
        """List of stock movement dicts (see inventory.services.post_moves)."""
        return []

    def ledger_specs(self):
        """List of party ledger dicts (see trade.services)."""
        return []

    def after_post(self, user):
        pass

    def before_reverse(self):
        """Raise ValidationError if dependants prevent reversal."""

    def after_reverse(self, user):
        pass

    def related_unit_ids(self):
        """Units whose users may see this document (e.g. transfer destination)."""
        return [self.unit_id]

    @classmethod
    def unit_scope_q(cls, ids):
        return models.Q(unit_id__in=ids)

    def detail_panels(self):
        """Extra summary panels on the detail page: list of (title, [(label, value), ...])."""
        return []

    def get_absolute_url(self):
        from django.urls import reverse
        return reverse("doc_detail", args=[self.DOC_KEY, self.pk])
