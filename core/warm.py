"""The sign-in page. The dashboard comes right after it and needs about 50 trips to the database; while the user types the
password they are made in the background, and core.querycache keeps the rows. Nothing is shown before the sign-in, and a
sign-in that comes sooner only finds fewer rows ready."""
import logging
import threading
import time

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.auth.views import LoginView
from django.db import connection

from . import roles
from .querycache import kept_rows

EVERY = 30      # seconds: the sign-in page is open to everyone, so it cannot be used to keep the database busy
_lock = threading.Lock()
_last = -EVERY


def warm_dashboard():
    """Reads what the dashboard of an administrator shows. The owner's and other roles' use the same rows."""
    from .dashboard import worked_out
    from .models import user_unit_ids
    with kept_rows():
        user = User.objects.filter(is_active=True, profile__role=roles.ADMIN).order_by("pk").first()
        if user:
            worked_out(user, user_unit_ids(user), {})


def _in_background():
    try:
        warm_dashboard()
    except Exception:       # the dashboard then reads the rows itself
        logging.getLogger(__name__).warning("The dashboard could not be read ahead", exc_info=True)
    finally:
        connection.close()      # this thread's own


def start():
    global _last
    with _lock:
        if not settings.REPORT_CACHE_SECONDS or time.monotonic() - _last < EVERY:
            return
        _last = time.monotonic()
    threading.Thread(target=_in_background, name="warm-dashboard", daemon=True).start()


class SignIn(LoginView):
    redirect_authenticated_user = True

    def get(self, request, *args, **kwargs):
        start()
        return super().get(request, *args, **kwargs)
