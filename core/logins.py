"""Logins page (Administration): every user's username and role; the administrator changes another login's username
and password here. The owner sees the list but changes nothing (read-only). Passwords are never shown or written to the
Activity log; only the fact that one was changed."""
from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model, update_session_auth_hash
from django.contrib.auth.password_validation import password_validators_help_texts, validate_password
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from . import roles
from .exports import export
from .models import AuditLog, UserProfile, has_perm
from .views import need

User = get_user_model()


class LoginForm(forms.Form):
    username = forms.CharField(label="Username", max_length=150, validators=[UnicodeUsernameValidator()],
                               help_text="Letters, digits and @ . + - _ only.",
                               widget=forms.TextInput(attrs={"class": "form-control", "autocomplete": "off", "spellcheck": "false"}))
    password1 = forms.CharField(label="New password", required=False, strip=False,
                                widget=forms.PasswordInput(attrs={"class": "form-control", "autocomplete": "new-password"}))
    password2 = forms.CharField(label="Confirm new password", required=False, strip=False,
                                widget=forms.PasswordInput(attrs={"class": "form-control", "autocomplete": "new-password"}))

    def __init__(self, *args, user, **kwargs):
        self.user = user
        super().__init__(*args, initial={"username": user.username}, **kwargs)
        self.fields["password1"].help_text = "Leave both empty to keep the present password. " + " ".join(
            password_validators_help_texts())

    def clean_username(self):
        name = self.cleaned_data["username"].strip()
        if User.objects.filter(username__iexact=name).exclude(pk=self.user.pk).exists():
            raise forms.ValidationError("Another login already uses this username.")
        return name

    def clean(self):
        data = super().clean()
        p1, p2 = data.get("password1") or "", data.get("password2") or ""
        if p1 or p2:
            if p1 != p2:
                self.add_error("password2", "The two passwords do not match.")
            else:
                try:
                    validate_password(p1, self.user)
                except forms.ValidationError as e:
                    self.add_error("password1", e)
        return data


def _profile(user):
    """The user's ERP profile, or None; looking does not create one."""
    try:
        return user.profile
    except UserProfile.DoesNotExist:
        return None


def login_list(request):
    need(request, "admin")
    users = []
    for u in User.objects.order_by("username").select_related("profile").prefetch_related("profile__units"):
        profile = _profile(u)
        users.append({"user": u, "name": u.get_full_name(), "role": profile.get_role_display() if profile else "",
                      "units": "" if not profile else "All units" if profile.all_units or profile.role in (roles.OWNER, roles.ADMIN)
                      else ", ".join(un.code for un in profile.units.all())})
    if request.GET.get("export"):      # no passwords: only who has which login
        return export(request.GET["export"], "Logins", ["User", "Username", "Role", "Units", "Last log in", "Status"],
                      [[r["name"] or r["user"].username, r["user"].username, r["role"], r["units"], r["user"].last_login or "Never",
                        "Active" if r["user"].is_active else "Disabled"] for r in users])
    changed = request.GET.get("changed", "")
    return render(request, "core/logins.html", {"title": "Logins", "users": users, "changed": int(changed) if changed.isdigit() else None,
                                                "can_edit": has_perm(request.user, "admin", "edit")})


def login_change(request, pk):
    need(request, "admin", "edit")          # the administrator; the owner is read-only
    target = get_object_or_404(User, pk=pk)
    if target.is_superuser and not request.user.is_superuser:
        raise PermissionDenied("Only a superuser can change a superuser's login.")
    form = LoginForm(request.POST or None, user=target)
    if request.method == "POST" and form.is_valid():
        old_name, new_name, password = target.username, form.cleaned_data["username"], form.cleaned_data["password1"]
        if new_name == old_name and not password:
            messages.info(request, "Nothing was changed.")
            return redirect("login_list")
        with transaction.atomic():
            target.username = new_name      # the audit signal logs the username change
            if password:
                target.set_password(password)
            target.save()
            if password:                    # the password itself is never logged, only that it changed
                AuditLog.objects.create(user=request.user, action="UPDATE", model=User._meta.label, object_id=str(target.pk),
                                        object_repr=str(target)[:250], changes={"password": ["", "changed"]},
                                        note="Password changed from the Logins page")
        if target.pk == request.user.pk and password:
            update_session_auth_hash(request, target)       # stay signed in after changing one's own password
        done = [f"username {old_name} → {new_name}" if new_name != old_name else "", "password" if password else ""]
        messages.success(request, f"Login of {new_name} changed: {' and '.join(x for x in done if x)}.")
        return redirect(f"{reverse('login_list')}?changed={target.pk}")      # the list flashes that row
    profile = _profile(target)
    return render(request, "core/login_form.html", {"title": f"Change login · {target.username}", "form": form, "target": target,
                                                    "role": profile.get_role_display() if profile else ""})
