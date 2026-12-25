"""One list of names for every page. A name added with "+ Add" on any page, or used in an entry of any page, is offered
in the Name dropdown of all of them: Sales, Purchase (supplier), Doubling, Conversion, their wastage, Packaging
materials, Payment / Receipt and Daily expenses (party name).

Names added with "+ Add" are kept in PartyName (the list Payment / Receipt started). A name is the same whatever the
capitals and spacing. Delete beside a dropdown hides a name that entries still use (core.HiddenOption).
"""
from django import forms
from django.core.exceptions import PermissionDenied
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from .grouping import name_key
from .models import has_perm

# modules whose forms have a Name dropdown: an edit user of any of them may add a name
MODULES = ("sales", "purchase", "doubling", "conversion", "accounts", "expenses")


def _clean(name):
    return " ".join(str(name or "").split())


def used_names():
    """Every name in the entries of the pages, and the suppliers of Purchase."""
    from conversion.models import ConversionRecord, ConversionWastage, PackagingMaterial
    from doubling.models import DoublingRecord, DoublingWastage
    from expenses.models import Expense, PaymentReceipt
    from purchase.models import Supplier
    from sales.models import PendingOrder, SalesRecord
    sources = [(SalesRecord, "name"), (PendingOrder, "name"), (DoublingRecord, "name"), (ConversionRecord, "name"), (DoublingWastage, "name"),
               (ConversionWastage, "name"), (PackagingMaterial, "conversion_name"), (PaymentReceipt, "name"),
               (Expense, "payee"), (Supplier, "name")]
    for model, field in sources:
        yield from model.objects.order_by().values_list(field, flat=True).distinct()


def all_names(keep=""):
    """{name_key: name} of the list, sorted, without the hidden ones (but with `keep`, the value of the entry edited)."""
    from expenses.models import PartyName
    from .models import HiddenOption
    out = {}
    for n in [*PartyName.objects.values_list("name", flat=True), *used_names()]:
        if _clean(n):
            out.setdefault(name_key(n), _clean(n))
    hidden = {name_key(h) for h in HiddenOption.values(PartyName)}
    out = {k: v for k, v in out.items() if k not in hidden}
    if _clean(keep):
        out.setdefault(name_key(keep), _clean(keep))
    return dict(sorted(out.items(), key=lambda kv: kv[1].casefold()))


class NameChoice(forms.ChoiceField):
    """A name from the list. With `model` (Purchase: Supplier), the saved value is that model's row of the name."""

    def __init__(self, *args, model=None, **kwargs):
        self.model = model
        super().__init__(*args, **kwargs)

    def valid_value(self, value):
        return True         # a name not in the list yet (typed in another tab, say) joins the list when saved

    def clean(self, value):
        value = _clean(super().clean(value))
        if value:           # the spelling the list already has for this name
            value = all_names(keep=value).get(name_key(value), value)
        if self.model and value:
            return self.model.objects.filter(name__iexact=value).first() or self.model.objects.create(name=value)
        return value


def name_dropdown(form, field, model=None):
    """Turns the name field of a model form into the dropdown of the one name list."""
    old = form.fields[field]
    current = form.initial.get(field) or (getattr(form.instance, f"{field}_id", None) if model else getattr(form.instance, field, ""))
    names = all_names(keep=current if form.instance.pk else "")
    form.fields[field] = NameChoice(
        label=old.label, required=old.required, help_text=old.help_text, model=model,
        choices=[("", "---------")] + [(n, n) for n in names.values()],
        widget=forms.Select(attrs={"class": "form-select form-select-sm"}))
    if current and form.instance.pk:
        form.initial[field] = names.get(name_key(current), current)
    return form


@require_POST
def name_add(request):
    """"+ Add" beside a Name dropdown, on every page. Delete (owner / admin, with a reason) hides the name."""
    from expenses.models import PartyName
    from .models import HiddenOption
    from .views import _option_check, add_option
    if not any(has_perm(request.user, m, "edit") for m in MODULES):
        raise PermissionDenied("You cannot add names.")
    if request.POST.get("delete"):
        error = _option_check(request)
        if error:
            return error
        name = _clean(request.POST.get("value"))
        if not name:
            return JsonResponse({"error": "Choose the name first."}, status=400)
        PartyName.objects.filter(name__iexact=name).delete()
        used = name_key(name) in {name_key(n) for n in used_names()}     # still in an entry: only leaves the dropdown
        if used:
            HiddenOption.objects.update_or_create(model=PartyName._meta.label, value=name, defaults={
                "reason": request.POST["change_reason"].strip(), "hidden_by": request.user})
        return JsonResponse({"deleted": request.POST.get("value"), "hidden": used, "name": name})
    key = name_key(request.POST.get("name", ""))
    HiddenOption.objects.filter(model=PartyName._meta.label).filter(value__iexact=_clean(request.POST.get("name"))).delete()
    found = next((n for k, n in all_names().items() if k == key), None)
    if found:
        return JsonResponse({"id": found, "name": found, "existing": True})
    return add_option(request, PartyName)
