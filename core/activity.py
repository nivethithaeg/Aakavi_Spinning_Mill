"""Activity log: who did what and when (log in / out, new entries, edits, deletes, approvals ...).

Only users with the Audit Log module (Owner and Admin) open it. The rows come from AuditLog, which the model signals
(core.signals) and the workflow actions write; nothing is typed in here and no row can be changed.
"""
import datetime

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import render
from django.utils import timezone

from .exports import export
from .models import AuditLog
from .views import need

# action code -> (label, Bootstrap colour)
ACTIONS = {
    "LOGIN": ("Logged in", "success"),
    "LOGOUT": ("Logged out", "secondary"),
    "LOGIN_FAILED": ("Failed log in", "danger"),
    "CREATE": ("Added", "primary"),
    "UPDATE": ("Edited", "warning"),
    "DELETE": ("Deleted", "danger"),
}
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
    group = g.get("action", "")
    if group in GROUPS:
        qs = qs.filter(action__in=GROUPS[group])
    elif group == "other":
        qs = qs.exclude(action__in=[a for codes in GROUPS.values() for a in codes])
    if g.get("q"):
        q = g["q"].strip()
        qs = qs.filter(Q(object_repr__icontains=q) | Q(note__icontains=q) | Q(model__icontains=q)
                       | Q(user__username__icontains=q) | Q(user__first_name__icontains=q))

    def row(e):
        what, fields = _model_info(e.model)
        label, colour = ACTIONS.get(e.action, (e.action.replace("_", " ").capitalize(), "info"))
        user = e.user.get_full_name() or e.user.get_username() if e.user else ("-" if e.action == "LOGIN_FAILED" else "System")
        role = getattr(getattr(e.user, "profile", None), "get_role_display", lambda: "")() if e.user else ""
        is_login = e.action in GROUPS["login"]
        return {"time": timezone.localtime(e.timestamp), "user": user, "role": role, "action": label, "colour": colour,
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
    users = get_user_model().objects.filter(pk__in=AuditLog.objects.exclude(user=None).values("user")).order_by("username")
    return render(request, "core/activity_log.html", {
        "title": "Activity log", "page": page, "query": params.urlencode(), "period": period,
        "date_from": date_from.isoformat(), "date_to": date_to.isoformat(), "users": users, "groups": GROUP_LABELS})
