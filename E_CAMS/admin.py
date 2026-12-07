from django import forms
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import (
    AllowanceApplication,
    ApplicationDocument,
    SemesterConfig,
    UserProfile,
    UserRole, 
    WorkflowActionLog,
)


class UserProfileInlineForm(forms.ModelForm):
    class Meta:
        model = UserProfile
        fields = "__all__"

    def clean(self):
        cleaned_data = super().clean()
        role = cleaned_data.get("role")
        reg_number = cleaned_data.get("reg_number")

        # Only require reg_number if the role is strictly STUDENT
        if role == UserRole.STUDENT:
            if not reg_number:
                self.add_error("reg_number", "Registration number is required for students.")
            elif not reg_number.upper().endswith("/G"):
                self.add_error("reg_number", "Only Government students (ending in /G) are eligible.")
        
        return cleaned_data


class UserProfileInline(admin.StackedInline):
    model = UserProfile
    form = UserProfileInlineForm
    can_delete = False
    fk_name = "user"
    verbose_name_plural = "ECAMS Profile"

    def has_add_permission(self, request, obj):
        if obj is None:
            return False 
        return super().has_add_permission(request, obj)


class CustomUserAdmin(BaseUserAdmin):
    inlines = (UserProfileInline,)
    list_display = (
        "username",
        "email",
        "first_name",
        "last_name",
        "get_role",
        "get_reg_number",
        "is_staff",
    )
    list_filter = ("profile__role", "is_staff", "is_active")
    search_fields = (
        "username",
        "first_name",
        "last_name",
        "email",
        "profile__reg_number",
    )

    @admin.display(description="ECAMS Role")
    def get_role(self, obj):
        return getattr(getattr(obj, "profile", None), "role", "—")

    @admin.display(description="Reg Number")
    def get_reg_number(self, obj):
        return getattr(getattr(obj, "profile", None), "reg_number", "—")

    def save_formset(self, request, form, formset, change):
        instances = formset.save(commit=False)
        for instance in instances:
            instance.save()
        formset.save_m2m()


@admin.register(SemesterConfig)
class SemesterConfigAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "current_functional_fee",
        "previous_functional_fee",
        "extra_doc_1_label",
        "extra_doc_2_label",
        "is_active",
        "application_deadline",
    )
    list_filter = ("is_active",)
    search_fields = ("name", "extra_doc_1_label", "extra_doc_2_label")


class ApplicationDocumentInline(admin.TabularInline):
    model = ApplicationDocument
    extra = 0
    readonly_fields = ("uploaded_at",)


class WorkflowActionLogInline(admin.TabularInline):
    model = WorkflowActionLog
    extra = 0
    can_delete = False
    readonly_fields = (
        "actor",
        "actor_role",
        "action",
        "from_status",
        "to_status",
        "comment",
        "created_at",
    )


@admin.register(AllowanceApplication)
class AllowanceApplicationAdmin(admin.ModelAdmin):
    list_display = (
        "reg_number_on_form",
        "full_name_on_form",
        "semester",
        "status",
        "payment_method",
        "unique_slip_code",
        "updated_at",
    )
    list_filter = ("status", "semester", "payment_method")
    search_fields = (
        "reg_number_on_form",
        "full_name_on_form",
        "account_holder_name",
        "unique_slip_code",
    )
    inlines = [ApplicationDocumentInline, WorkflowActionLogInline]


User = get_user_model()
admin.site.unregister(User)
admin.site.register(User, CustomUserAdmin)