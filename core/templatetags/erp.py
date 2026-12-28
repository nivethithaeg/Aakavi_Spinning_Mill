import datetime
from decimal import Decimal

from django import template
from django.utils import timezone
from django.utils.html import format_html

register = template.Library()

STATUS_CLASS = {"DRAFT": "secondary", "SUBMITTED": "warning text-dark", "APPROVED": "info text-dark", "POSTED": "success",
                "CANCELLED": "dark", "REVERSED": "danger"}


@register.filter
def num(v, places=None):
    """Thousand separators, no trailing zeros."""
    if v is None or v == "":
        return ""
    if isinstance(v, bool):
        return "Yes" if v else "No"
    if isinstance(v, (int, float, Decimal)):
        d = Decimal(str(v))
        if places is not None:
            d = d.quantize(Decimal(1).scaleb(-int(places)))
            return f"{d:,.{int(places)}f}"
        s = f"{d:,.3f}".rstrip("0").rstrip(".")
        return "0" if s in ("-0", "") else s
    if isinstance(v, datetime.datetime):
        v = timezone.localtime(v) if timezone.is_aware(v) else v
        return v.strftime("%d-%m-%Y %H:%M")
    if isinstance(v, datetime.date):
        return v.strftime("%d-%m-%Y")
    return v


@register.filter
def inr(v, places=0):
    """Rupees and kgs the Indian way: 5,58,28,593; below zero with a minus; None as a dash."""
    if v is None or v == "":
        return "–"
    text = f"{abs(Decimal(str(v))):.{int(places)}f}"
    whole, _, part = text.partition(".")
    head, tail = whole[:-3], whole[-3:]
    while head:
        head, tail = head[:-2], f"{head[-2:]},{tail}"
    minus = "−" if v < 0 and text.strip("0.") else ""
    return minus + tail + (f".{part}" if part else "")


@register.filter
def rs(v, places=0):
    """inr() with the rupee sign: ₹5,58,28,593, −₹500; None as a dash."""
    text = inr(v, places)
    return text if text == "–" else f"−₹{text[1:]}" if text.startswith("−") else f"₹{text}"


@register.filter
def isnum(v):
    return isinstance(v, (int, float, Decimal)) and not isinstance(v, bool)


@register.filter
def status_badge(obj):
    s = getattr(obj, "status", "")
    label = obj.get_status_display() if hasattr(obj, "get_status_display") else s
    return format_html('<span class="badge bg-{}">{}</span>', STATUS_CLASS.get(s, "secondary"), label)


PAY_BADGE = {"PAID": ("pay-paid", "bi-check-circle-fill"), "UNPAID": ("pay-unpaid", "bi-x-circle-fill"),
             "CHEQUE": ("pay-cheque", "bi-hourglass-split")}


@register.filter
def list_status(obj):
    """Status cell in list pages. Expenses show their payment status (Paid / Unpaid / Cheque)."""
    ps = getattr(obj, "payment_status", None)
    if ps not in PAY_BADGE:
        return status_badge(obj)
    cls, icon = PAY_BADGE[ps]
    return format_html('<span class="sev {}"><i class="bi {}"></i> {}</span>', cls, icon,
                       obj.get_payment_status_display())


@register.filter
def get(d, k):
    try:
        return d.get(k)
    except AttributeError:
        return None


@register.filter
def neg(v):
    try:
        return v < 0
    except TypeError:
        return False


@register.filter
def startswith(s, prefix):
    return str(s).startswith(prefix)


@register.simple_tag
def drop_hidden(field):
    """Leaves out of a dropdown the values deleted while entries still use them (core.HiddenOption).
    The value already chosen stays, so editing an old entry still shows it."""
    from core.models import HiddenOption
    qs = getattr(field.field, "queryset", None)
    if qs is None:
        return ""
    model = qs.model
    hidden = HiddenOption.values(model)
    if not hidden:
        return ""
    current = field.value()
    key = field.field.to_field_name or "pk"
    keep = {str(current)} if current not in (None, "") else set()
    gone = [h for h in hidden if h not in keep]
    field.field.queryset = qs.exclude(**{f"{key}__in": gone})
    return ""


GROUP_ICONS = {"Accounts": "bi-wallet2", "Inventory": "bi-box-seam", "Transfers": "bi-arrow-left-right",
               "Production": "bi-gear-wide-connected", "Doubling job-work": "bi-intersect", "Conversion units": "bi-arrow-repeat",
               "Purchase": "bi-cart3", "Sales": "bi-receipt", "Quality": "bi-shield-check", "Maintenance": "bi-tools", "Electricity": "bi-lightning-charge",
               "HR & Attendance": "bi-people", "Masters": "bi-database", "Administration": "bi-sliders"}


GROUP_COLORS = {"Accounts": "green", "Inventory": "orange", "Transfers": "cyan", "Production": "blue",
                "Doubling job-work": "violet", "Conversion units": "pink", "Purchase": "amber", "Sales": "indigo",
                "Quality": "teal", "Maintenance": "coral", "Electricity": "amber", "HR & Attendance": "pink", "Masters": "violet",
                "Administration": "slate"}


@register.filter
def group_color(group):
    """Sidebar colour for a menu group (display only)."""
    return "var(--c-%s)" % GROUP_COLORS.get(group, "blue")


@register.filter
def group_icon(group):
    """Sidebar icon for a menu group (display only)."""
    return GROUP_ICONS.get(group, "bi-folder2")
