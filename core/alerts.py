"""Bell icon and Alerts page. Alerts are worked out live, so they go away once the entry is corrected. The number on the bell
is of the alerts the user has not looked at yet."""
from hashlib import md5

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone

from conversion.norms import CONVERSION_NORM
from doubling.norms import DOUBLING_NORM
from doubling.views import unit_no
from spinning.norms import excesses as production_excesses

from .cached import cached
from .exports import export
from .inventory import PER_BAG, stock_now
from .models import SeenAlerts, Unit, has_perm, user_unit_ids
from .stock import BALE, KINDS, shortages

NORMS = [("doubling", "Doubling Wastage", DOUBLING_NORM), ("conversion", "Conversion Wastage", CONVERSION_NORM)]


def alerts_for(user):
    """The alerts of the user, kept until an entry changes (core.cached): the bell asks for them on every page."""
    return cached("alerts", user.pk, lambda: _alerts(user))


def _alerts(user):
    """[(severity, area, message, link)]"""
    found = [("serious", area, e.message, e.url) for module, area, norm in NORMS if has_perm(user, module)
            for e in norm.excesses().values()]
    if has_perm(user, "production"):
        found += [("serious", "Production wastage", e.message, e.url) for e in production_excesses(user_unit_ids(user)).values()]
    if has_perm(user, "inventory"):
        codes = Unit.objects.filter(pk__in=user_unit_ids(user), active=True).values_list("code", flat=True)
        for unit, kind, count, kgs, bags in shortages(codes):
            short = [f"{kgs.normalize():,f} kgs"] if kgs < 0 else []
            short += [f"{bags:,} {'bales' if kind == BALE else 'bags'}"] if bags < 0 else []
            found.append(("serious", "Stock below zero", f"Unit {unit_no(unit)}, {KINDS[kind].lower()} {count}".rstrip()
                          + f": {' and '.join(short)}. An entry that brought it in is missing, or a unit or count is wrong.",
                          reverse("inventory")))
        for unit, s in stock_now(user_unit_ids(user), timezone.localdate()):
            found += [("serious", "Stock below zero", f"Unit {unit_no(unit)}, {m.lower()}: {s[m].value.normalize():,f}. A purchase or a "
                       "transfer is missing.", reverse("inventory")) for m in PER_BAG if s[m].value < 0]
    return found


def alert_key(alert):
    """Stock below zero is the same alert while its kgs change; a wastage alert with other kgs is a new one."""
    _, area, message, _ = alert
    text = message.split(": ")[0] if area == "Stock below zero" else message
    return md5(f"{area}|{text}".encode()).hexdigest()[:12]


@login_required
def alerts_menu(request):
    """The list under the bell. A POST with the keys of the alerts on the screen marks them as seen."""
    alerts = alerts_for(request.user)
    now = {alert_key(a) for a in alerts}
    row = SeenAlerts.objects.filter(user=request.user).first()
    old = set(row.keys) if row else set()
    seen = old & now            # a corrected alert that comes back counts again
    if request.method == "POST":
        seen |= now & set(request.POST.get("keys", "").split(","))
    if seen != old:
        SeenAlerts.objects.update_or_create(user=request.user, defaults={"keys": sorted(seen)})
    if request.method == "POST":
        return HttpResponse(status=204)
    return render(request, "reports/_alerts_menu.html", {"alerts": alerts, "keys": ",".join(sorted(now)), "unseen": len(now - seen)})


@login_required
def alerts_page(request):
    alerts = alerts_for(request.user)
    if request.GET.get("export"):
        return export(request.GET["export"], "Alerts", ["Area", "Detail"], [[area, message] for _, area, message, _ in alerts])
    return render(request, "reports/alerts.html", {"alerts": alerts})
