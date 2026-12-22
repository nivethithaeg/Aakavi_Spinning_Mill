from django.urls import reverse
from django.utils.text import slugify

from . import roles
from .menu import HEADING, MENU, TOP
from .models import full_control, get_profile, has_perm


def _asset_version():
    """Changes whenever one of these files changes, so browsers fetch the new files instead of a cached copy."""
    from pathlib import Path
    from django.conf import settings
    base = Path(settings.BASE_DIR) / "static"
    try:
        return str(int(max((base / f).stat().st_mtime for f in ("css/erp.css", "css/popup.css", "js/erp.js", "js/popup.js"))))
    except OSError:
        return "1"


def _url(user, label, name):
    if name == HEADING:
        return None
    if name and (user.is_staff or not name.startswith("admin:")):
        return reverse(name)
    return reverse("page", args=[slugify(label)])


def menu_link(user, group, label):
    """Where a menu entry leads: its page, or "not set up yet" until it is built. None without access."""
    for text, module, name, *_ in dict(MENU)[group]:
        if text == label and has_perm(user, module):
            return _url(user, label, name)
    return None


def erp(request):
    ctx = {"asset_version": _asset_version()}
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return ctx
    profile = get_profile(user)
    groups = None if user.is_superuser else roles.MENU_GROUPS.get(profile.role)
    menu = [(group, [(label, _url(user, label, name), bool(depth)) for label, module, name, *depth in entries
                     if has_perm(user, module)])
            for group, entries in MENU if groups is None or group in groups]
    return {**ctx, "profile": profile, "can_delete_option": full_control(user), "menu": [m for m in menu if m[1]],
            "top_menu": [(label, _url(user, label, name), icon) for label, module, name, icon in TOP
                         if has_perm(user, module)]}
