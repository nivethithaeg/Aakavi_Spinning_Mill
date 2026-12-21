"""One list of yarn counts for every page. New counts are added only in Production entries and Doubling (with
"+ Add"); Sales, Conversion and the other pages choose from that list.

Pages other than Production store the count as text, so the list is offered there through a plain dropdown. The
count an old entry already has stays in its dropdown, even when it is not in the list.
"""
from django import forms

from .models import YarnCount


def count_names():
    from core.models import HiddenOption
    hidden = HiddenOption.values(YarnCount)
    return [n for n in YarnCount.objects.values_list("name", flat=True) if n not in hidden]


def count_dropdown(form, *names):
    """Turns the text fields `names` of a model form into dropdowns of the count list."""
    for name in names:
        old = form.fields[name]
        current = (getattr(form.instance, name, "") or "").strip() if form.instance.pk else ""
        choices = count_names()
        if current and current not in choices:
            choices.append(current)
        form.fields[name] = forms.ChoiceField(
            label=old.label, required=old.required, help_text=old.help_text,
            choices=[("", "---------")] + [(c, c) for c in choices],
            widget=forms.Select(attrs={"class": "form-select form-select-sm"}))
    return form
