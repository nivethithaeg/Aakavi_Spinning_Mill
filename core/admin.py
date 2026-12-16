from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.admin.options import IncorrectLookupParameters
from django.contrib.admin.utils import label_for_field, lookup_field
from django.contrib.auth.models import Group, User

from .exports import export
from .models import ApprovalRule, AuditLog, Config, Department, Store, Unit, UserProfile


class ExportMixin:
    """Excel / PDF / CSV of the list, with its search and filters (buttons: templates/admin/change_list.html)."""

    def changelist_view(self, request, extra_context=None):
        if "export" in request.GET:
            params = request.GET.copy()
            fmt = params.pop("export")[-1]
            request.GET = params
            if self.has_view_or_change_permission(request) and fmt in ("xlsx", "pdf", "csv"):
                try:
                    records = self.get_changelist_instance(request).get_queryset(request)[:20000]
                except IncorrectLookupParameters:
                    records = None
                if records is not None:
                    names = self.get_list_display(request)
                    return export(fmt, str(self.opts.verbose_name_plural).capitalize(),
                                  [str(label_for_field(n, self.model, self)).capitalize() for n in names],
                                  [[self._cell(n, obj) for n in names] for obj in records])
        return super().changelist_view(request, extra_context)

    def _cell(self, name, obj):
        value = lookup_field(name, obj, self)[2]
        return {True: "Yes", False: "No"}[value] if isinstance(value, bool) else value


class ProfileInline(admin.StackedInline):
    model = UserProfile
    can_delete = False
    filter_horizontal = ["units"]
    verbose_name = "ERP role & unit access"


class ERPUserAdmin(ExportMixin, UserAdmin):
    inlines = [ProfileInline]
    list_display = ["username", "first_name", "last_name", "email", "role", "unit_list", "is_active"]
    list_filter = ["is_active", "profile__role"]

    def role(self, obj):
        return obj.profile.get_role_display() if hasattr(obj, "profile") else "-"

    def unit_list(self, obj):
        if not hasattr(obj, "profile"):
            return "-"
        if obj.profile.all_units:
            return "All units"
        return ", ".join(u.code for u in obj.profile.units.all())

    def has_delete_permission(self, request, obj=None):
        return False   # deactivate users instead of deleting (keeps audit trail)


admin.site.unregister(User)
admin.site.unregister(Group)
admin.site.register(User, ERPUserAdmin)


@admin.register(Unit)
class UnitAdmin(ExportMixin, admin.ModelAdmin):
    list_display = ["code", "name", "legal_entity", "active"]


@admin.register(Store)
class StoreAdmin(ExportMixin, admin.ModelAdmin):
    list_display = ["unit", "code", "name", "active"]


@admin.register(Department)
class DepartmentAdmin(ExportMixin, admin.ModelAdmin):
    list_display = ["code", "name", "is_production", "stage_order", "wastage_threshold_pct"]


@admin.register(Config)
class ConfigAdmin(ExportMixin, admin.ModelAdmin):
    list_display = ["key", "value", "description"]
    list_editable = ["value"]


@admin.register(ApprovalRule)
class ApprovalRuleAdmin(ExportMixin, admin.ModelAdmin):
    list_display = ["doc_key", "requires_approval", "threshold"]
    list_editable = ["requires_approval", "threshold"]


@admin.register(AuditLog)
class AuditLogAdmin(ExportMixin, admin.ModelAdmin):
    list_display = ["timestamp", "user", "action", "model", "object_repr"]
    list_filter = ["action", "model"]
    search_fields = ["object_repr", "note"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
