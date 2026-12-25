from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.utils import timezone
from django.db import models
from django.db.models import Q
from django.forms import BaseInlineFormSet, inlineformset_factory, modelform_factory
from django.utils.functional import cached_property

from .models import Store, Unit, user_unit_ids


class DateInput(forms.DateInput):
    input_type = "date"

    def __init__(self, **kw):
        super().__init__(format="%Y-%m-%d", **kw)


class TimeInput(forms.TimeInput):
    input_type = "time"


class DateTimeInput(forms.DateTimeInput):
    input_type = "datetime-local"

    def __init__(self, **kw):
        super().__init__(format="%Y-%m-%dT%H:%M", **kw)


WIDGETS = {
    models.DateField: DateInput,
    models.TimeField: TimeInput,
    models.DateTimeField: DateTimeInput,
}


# Dates that are meant to lie ahead (due, expected, notice end, planned leave): future allowed.
FUTURE_DATE_FIELDS = {"due_date", "expected_date", "expected_return_date", "last_working_day", "requested_date", "from_date", "to_date"}


def not_future(value):
    today = timezone.localdate()
    day = (timezone.localtime(value) if timezone.is_aware(value) else value).date() if hasattr(value, "date") else value
    if day and day > today:
        raise ValidationError("Future dates are not allowed.")


def formfield_callback(f, **kwargs):
    for mf, w in WIDGETS.items():
        if type(f) is mf:
            kwargs["widget"] = w()
    if isinstance(f, models.TextField):
        kwargs["widget"] = forms.Textarea(attrs={"rows": 2})
    field = f.formfield(**kwargs)
    lowest = [v.limit_value for v in f.validators if isinstance(v, MinValueValidator)] if field is not None else []
    if lowest and isinstance(field.widget, forms.NumberInput):     # e.g. "Kgs cannot be less than 0."
        least, name = max(lowest), str(field.label)
        text = f"{name} must be more than 0." if 0 < least < 1 else f"{name} cannot be less than {least}."
        field.validators = [v for v in field.validators if not isinstance(v, MinValueValidator)] + [MinValueValidator(least, text.replace("%", "%%"))]
        field.widget.attrs.update({"min": str(least), "data-min-text": text})
    if isinstance(f, (models.DateField, models.DateTimeField)) and field is not None:
        if f.name in FUTURE_DATE_FIELDS:
            field.widget.attrs["data-allow-future"] = ""
        else:
            field.validators.append(not_future)
    return field


def style(form):
    for name, field in form.fields.items():
        w = field.widget
        if isinstance(w, forms.CheckboxInput):
            w.attrs["class"] = "form-check-input"
        elif isinstance(w, (forms.Select, forms.SelectMultiple)):
            w.attrs["class"] = "form-select form-select-sm"
        else:
            w.attrs["class"] = "form-control form-control-sm"
        if isinstance(w, forms.NumberInput):
            w.attrs.setdefault("step", "any")
    return form


def scope(form, user):
    """Restrict foreign-key choices to the user's units and to active masters."""
    ids = user_unit_ids(user)
    for name, field in form.fields.items():
        if not isinstance(field, forms.ModelChoiceField):
            continue
        model = field.queryset.model
        current = form.initial.get(name) or (getattr(form.instance, f"{name}_id", None) if form.instance else None)
        if hasattr(current, "pk"):
            current = current.pk
        qs = field.queryset
        if model is Unit:
            if name in ("to_unit",):
                qs = qs.filter(active=True)
            else:
                qs = qs.filter(pk__in=ids)
        elif model is Store or any(f.name == "unit" and f.related_model is Unit for f in model._meta.fields):
            if name not in ("to_unit",) and model.__name__ in ("Store", "Machine", "Employee"):
                qs = qs.filter(unit_id__in=ids)
        if any(f.name == "active" for f in model._meta.fields):
            qs = qs.filter(Q(active=True) | Q(pk=current)) if current else qs.filter(active=True)
        field.queryset = qs
    return form


def model_form(model, fields, user, exclude_sensitive=()):
    fields = [f for f in fields if f not in exclude_sensitive]
    return modelform_factory(model, fields=fields, formfield_callback=formfield_callback)


class LineFormSet(BaseInlineFormSet):
    @cached_property
    def empty_form(self):
        """Kept: Django makes a new one each time, so its styling and unit choices were lost on rows added later."""
        return super().empty_form


def line_formset(parent, line_model, fields, extra=3):
    return inlineformset_factory(parent, line_model, formset=LineFormSet, fields=fields, extra=extra, can_delete=True,
                                 formfield_callback=formfield_callback)


def prepare(form, user):
    return scope(style(form), user)
