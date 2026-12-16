"""Bell icon and Alerts page. Alerts are worked out live, so they go away once the entry is corrected."""
from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from conversion.norms import CONVERSION_NORM
from doubling.norms import DOUBLING_NORM
from spinning.norms import excesses as production_excesses

from .exports import export
from .models import has_perm, user_unit_ids

NORMS = [("doubling", "Doubling Wastage", DOUBLING_NORM), ("conversion", "Conversion Wastage", CONVERSION_NORM)]


def alerts_for(user):
    """[(severity, area, message, link)]"""
    found = [("serious", area, e.message, e.url) for module, area, norm in NORMS if has_perm(user, module)
            for e in norm.excesses().values()]
    if has_perm(user, "production"):
        found += [("serious", "Production wastage", e.message, e.url) for e in production_excesses(user_unit_ids(user)).values()]
    return found


@login_required
def alerts_menu(request):
    return render(request, "reports/_alerts_menu.html", {"alerts": alerts_for(request.user)})


@login_required
def alerts_page(request):
    alerts = alerts_for(request.user)
    if request.GET.get("export"):
        return export(request.GET["export"], "Alerts", ["Area", "Detail"], [[area, message] for _, area, message, _ in alerts])
    return render(request, "reports/alerts.html", {"alerts": alerts})
