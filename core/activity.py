"""Activity log: who did what and when (log in / out, new entries, edits, deletes, approvals ...).

Only users with the Audit Log module (Owner and Admin) open it. The rows come from AuditLog, which the model signals
(core.signals) and the workflow actions write; nothing is typed in here and no row can be changed.
"""
import datetime

from django.apps import apps
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.db import DatabaseError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .exports import export
from .models import AuditLog, audit, full_control
from .views import need

# action code -> (label, Bootstrap colour)
ACTIONS = {
    "LOGIN": ("Logged in", "success"),
    "LOGOUT": ("Logged out", "secondary"),
    "LOGIN_FAILED": ("Failed log in", "danger"),
    "CREATE": ("Added", "primary"),
    "UPDATE": ("Edited", "warning"),
    "DELETE": ("Deleted", "danger"),
    "RESTORE": ("Restored", "success"),
    "OVERRIDE": ("Saved with a reason", "warning"),
}
# deleted entries of these apps can be brought back; the lines of an entry come back with it
RESTORABLE_APPS = {"sales", "purchase", "spinning", "stock_transfer", "doubling", "conversion", "expenses", "daily_quality",
                   "machine_maintenance", "electricity", "daily_attendance"}
LINES = {"machine_maintenance.MaintenanceEntry": ("machine_maintenance.MaintenanceLine", "entry")}
GROUPS = {  # filter choice -> action codes
    "login": ("LOGIN", "LOGOUT", "LOGIN_FAILED"),
    "CREATE": ("CREATE",), "UPDATE": ("UPDATE",), "DELETE": ("DELETE",),
}
GROUP_LABELS = [("login", "Log in / out"), ("CREATE", "Added"), ("UPDATE", "Edited"), ("DELETE", "Deleted"),
                ("other", "Approvals & other actions")]


def _model_info(label, cache={}):
    """(display name, {field name: field label}) of a model label such as "sales.SalesRecord"."""
    if label not in cache:
        try:
            meta = apps.get_model(label)._meta
            cache[label] = (str(meta.verbose_name).capitalize(),
                            {f.name: str(f.verbose_name).capitalize() for f in meta.concrete_fields})
        except (LookupError, ValueError):
            cache[label] = (label.split(".")[-1], {})
    return cache[label]


def _short(v, size=60):
    text = "-" if v in (None, "") else str(v)
    return text if len(text) <= size else text[:size - 1] + "…"


def _details(entry, fields):
    """The changed fields as text lines: "Rate: 200 → 210" for edits, "Rate: 200" for added / deleted entries."""
    changes = entry.changes or {}
    lines = []
    for name, value in changes.items():
        if name in ("id", "created_at", "created_by"):
            continue
        label = fields.get(name, name.replace("_", " ").capitalize())
        if entry.action == "UPDATE" and isinstance(value, list) and len(value) == 2:
            lines.append(f"{label}: {_short(value[0])} → {_short(value[1])}")
        else:
            lines.append(f"{label}: {_short(value[1] if isinstance(value, list) and len(value) == 2 else value)}")
    return lines


def _date(text):
    try:
        return datetime.date.fromisoformat(text)
    except (TypeError, ValueError):
        return None


def _restorable(entry):
    """A deleted entry whose number is free: not restored already."""
    if entry.action != "DELETE" or entry.model.split(".")[0] not in RESTORABLE_APPS or entry.model in [m for m, _ in LINES.values()]:
        return False
    try:
        return not apps.get_model(entry.model)._base_manager.filter(pk=entry.object_id).exists()
    except (LookupError, ValueError):
        return False


def _bring_back(entry):
    """Saves the deleted entry again exactly as it was, under its old number (raw: nothing is calculated again)."""
    model = apps.get_model(entry.model)
    values = {}
    for f in model._meta.concrete_fields:
        if f.name in entry.changes:
            values[f.attname] = f.to_python(entry.changes[f.name]) if not f.is_relation else entry.changes[f.name]
        elif getattr(f, "auto_now", False):
            values[f.attname] = timezone.now()
    obj = model(**values)
    obj.save_base(raw=True, force_insert=True)
    return obj


@require_POST
def restore_entry(request, pk):
    """Brings a deleted entry back from the Activity log. Administrator only."""
    need(request, "audit")
    if not full_control(request.user):
        raise PermissionDenied("Only the administrator can restore.")
    entry = get_object_or_404(AuditLog, pk=pk)
    back = request.META.get("HTTP_REFERER") or "/activity-log/"
    if not _restorable(entry):
        messages.error(request, "This entry cannot be restored: it is already back, or its number is used again.")
        return redirect(back)
    from . import stock
    try:
        with transaction.atomic():
            obj = _bring_back(entry)
            if entry.model == "sales.SalesRecord" and stock.duplicates(obj):
                raise ValidationError("invoice")
            line_model, parent = LINES.get(entry.model, (None, None))
            if line_model:      # deleted together with the entry, in the same request
                around = datetime.timedelta(seconds=30)
                for line in AuditLog.objects.filter(action="DELETE", model=line_model, timestamp__gte=entry.timestamp - around,
                                                    timestamp__lte=entry.timestamp + around).order_by("pk"):
                    if str(line.changes.get(parent)) == entry.object_id:
                        _bring_back(line)
            audit(request.user, "RESTORE", obj, note=f"Deleted on {timezone.localtime(entry.timestamp):%d-%m-%Y %H:%M}")
    except (DatabaseError, ValidationError, TypeError):
        messages.error(request, f"{entry.object_repr} could not be restored: something it needs (a name, count or category) "
                                "was deleted too, or its number is used by another entry.")
        return redirect(back)
    messages.success(request, f"Restored and saved: {obj}.")
    for text in stock.duplicates(obj):
        messages.warning(request, text)
    return redirect(back)


def activity_log(request):
    need(request, "audit")
    g = request.GET
    today = timezone.localdate()
    date_from = _date(g.get("date_from")) or today - datetime.timedelta(days=6)
    date_to = _date(g.get("date_to")) or today
    qs = AuditLog.objects.filter(timestamp__date__gte=date_from, timestamp__date__lte=date_to).select_related(
        "user", "user__profile")
    if g.get("user"):
        qs = qs.filter(user_id=g["user"]) if g["user"].isdigit() else qs
    if g.get("q"):
        q = g["q"].strip()
        qs = qs.filter(Q(object_repr__icontains=q) | Q(note__icontains=q) | Q(model__icontains=q)
                       | Q(user__username__icontains=q) | Q(user__first_name__icontains=q))
    every = qs      # with every filter except the action, for the counts of the Quick view
    group = g.get("action", "")
    if group in GROUPS:
        qs = qs.filter(action__in=GROUPS[group])
    elif group == "other":
        qs = qs.exclude(action__in=[a for codes in GROUPS.values() for a in codes])

    can_restore = full_control(request.user)

    def row(e):
        what, fields = _model_info(e.model)
        label, colour = ACTIONS.get(e.action, (e.action.replace("_", " ").capitalize(), "info"))
        user = e.user.get_full_name() or e.user.get_username() if e.user else ("-" if e.action == "LOGIN_FAILED" else "System")
        role = getattr(getattr(e.user, "profile", None), "get_role_display", lambda: "")() if e.user else ""
        is_login = e.action in GROUPS["login"]
        return {"pk": e.pk, "can_restore": can_restore and _restorable(e), "time": timezone.localtime(e.timestamp), "user": user, "role": role, "action": label, "colour": colour,
                "what": "" if is_login else what,
                "item": f"User name typed: {e.object_repr}" if e.action == "LOGIN_FAILED" else ("" if is_login else e.object_repr),
                "details": [] if is_login else _details(e, fields), "note": e.note}

    period = f"{date_from:%d-%m-%Y} to {date_to:%d-%m-%Y}"
    if g.get("export"):
        rows = [row(e) for e in qs[:20000]]
        return export(g["export"], "Activity log", ["Date & time", "User", "Role", "Action", "Page / record", "Entry",
                                                    "Changes", "Reason / note"],
                      [[f"{r['time']:%d-%m-%Y %H:%M}", r["user"], r["role"], r["action"], r["what"], r["item"],
                        "; ".join(r["details"]), r["note"]] for r in rows], period)
    page = Paginator(qs, 50).get_page(g.get("page"))
    page.object_list = [row(e) for e in page.object_list]
    params = g.copy()
    params.pop("page", None)
    group_of = {code: name for name, codes in GROUPS.items() for code in codes}
    counts = dict.fromkeys([""] + [name for name, _ in GROUP_LABELS], 0)
    for action, n in every.order_by().values_list("action").annotate(Count("pk")):
        counts[""] += n
        counts[group_of.get(action, "other")] += n
    chosen = group if group in counts else ""
    quick = []
    for name, label in [("", "All events"), *GROUP_LABELS]:
        if counts[name] or name in ("", chosen):
            link = params.copy()
            link["action"] = name
            quick.append((label, counts[name], link.urlencode(), name == chosen))
    users = get_user_model().objects.filter(pk__in=AuditLog.objects.exclude(user=None).values("user")).order_by("username")
    return render(request, "core/activity_log.html", {
        "title": "Activity log", "page": page, "query": params.urlencode(), "period": period,
        "date_from": date_from.isoformat(), "date_to": date_to.isoformat(), "users": users, "groups": GROUP_LABELS, "quick": quick})
