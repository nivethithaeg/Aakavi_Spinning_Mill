"""Cash: where it was paid or received, at HO (head office) or at the Mill. Asked whenever the mode is Cash."""
from django.core.exceptions import ValidationError
from django.db import models

HO, MILL = "HO", "Mill"
CHOICES = [(HO, HO), (MILL, MILL)]


def cash_at_field():
    return models.CharField("Cash at", max_length=4, blank=True, choices=CHOICES,
                            help_text="Cash only: paid / received at HO or at the Mill")


def check(obj, mode_field):
    """Cash needs HO or Mill; any other mode keeps none."""
    if str(getattr(obj, mode_field) or "").lower() == "cash":
        if not obj.cash_at:
            raise ValidationError({"cash_at": "Cash: choose HO or Mill."})
    else:
        obj.cash_at = ""


def label(mode, cash_at):
    """'Cash (HO)', or the mode alone."""
    return f"{mode} ({cash_at})" if mode and cash_at else (mode or "")
