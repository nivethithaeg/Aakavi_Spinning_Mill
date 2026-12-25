import threading
import time

from django.conf import settings
from django.shortcuts import redirect

_local = threading.local()


def get_current_user():
    return getattr(_local, "user", None)


def get_current_reason():
    """The reason typed for an edit or delete (field "change_reason"), written into the audit log."""
    return getattr(_local, "reason", "")


class KeepSessionMiddleware:
    """Renews the login while it is used, at most once in 10 minutes: saving it on every page is an extra database write."""

    EVERY = 600

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated and time.time() - request.session.get("seen", 0) > self.EVERY:
            request.session["seen"] = int(time.time())
        return self.get_response(request)


class CurrentUserMiddleware:
    """Remembers the request user so model signals can write the audit log."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        _local.user = getattr(request, "user", None)
        _local.reason = request.POST.get("change_reason", "").strip() if request.method == "POST" else ""
        try:
            return self.get_response(request)
        finally:
            _local.user = None
            _local.reason = ""


def needs_reason(match):
    """Saving an edit or deleting an entry needs a reason. `match` is the resolved URL."""
    name, kw = match.url_name or "", match.kwargs
    if name.endswith("_edit") or name.endswith("_delete"):
        return "delete" if name.endswith("_delete") else "edit"
    if name in ("doc_action", "rec_action") and kw.get("action") == "delete":
        return "delete"
    return None


class ReasonRequiredMiddleware:
    """An edit is not saved and an entry is not deleted without a reason (asked in a pop-up by erp.js)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view, args, kwargs):
        if request.method != "POST" or not request.user.is_authenticated:
            return None
        kind = needs_reason(request.resolver_match)
        if kind and not request.POST.get("change_reason", "").strip():
            from django.contrib import messages
            messages.error(request, f"Enter the reason for this {'change' if kind == 'edit' else 'delete'}.")
            return redirect(request.path if kind == "edit" else request.META.get("HTTP_REFERER") or "/")
        return None


class LoginRequiredMiddleware:
    OPEN_PREFIXES = ("/accounts/login", "/static/", "/admin/login")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.user.is_authenticated and not request.path.startswith(self.OPEN_PREFIXES):
            return redirect(f"{settings.LOGIN_URL}?next={request.path}")
        return self.get_response(request)
