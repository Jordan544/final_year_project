import os
from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm
from django.core.exceptions import ValidationError

from .models import (
    AllowanceApplication,
    ApplicationDocument,
    PaymentMethod,
    DocumentType,
    UserProfile,
    UserRole,
)

ALLOWED_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png"}
MAX_UPLOAD_BYTES = 5 * 1024 * 1024

# Generic error for students to prevent account enumeration
GENERIC_AUTH_ERROR = (
    "We couldn't sign you in. Please check your credentials and "
    "password, then try again. If the problem continues, contact the ICT Helpdesk."
)
GENERIC_REG_ERROR = (
    "We couldn't find an eligible account for that registration number. "
    "Please confirm your number or contact the ICT Helpdesk."
)


def validate_uploaded_file(uploaded_file):
    ext = os.path.splitext(uploaded_file.name)[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValidationError("Unsupported file type. Upload a PDF, JPG, JPEG, or PNG.")
    if uploaded_file.size > MAX_UPLOAD_BYTES:
        raise ValidationError("File size must not exceed 5 MB.")


class ConsentApplicationForm(forms.ModelForm):
    class Meta:
        model = AllowanceApplication
        fields = [
            "full_name_on_form", "reg_number_on_form", "year_of_study",
            "semester_number", "payment_method", "bank_name",
            "account_or_phone", "account_holder_name", "functional_fee_paid",
        ]
        widgets = {
            "full_name_on_form": forms.TextInput(attrs={"placeholder": "Full name as on ID"}),
            "reg_number_on_form": forms.TextInput(attrs={"placeholder": "e.g., 2025/DSWE/DAY/1646/G"}),
            "bank_name": forms.TextInput(attrs={"placeholder": "Required if paying via Bank"}),
            "account_or_phone": forms.TextInput(attrs={"placeholder": "Account number or mobile money number"}),
            "account_holder_name": forms.TextInput(attrs={"placeholder": "Exact name registered on account/SIM"}),
            "functional_fee_paid": forms.NumberInput(attrs={"placeholder": "e.g., 544500", "min": "0", "step": "100"}),
        }

    def clean(self):
        cleaned = super().clean()
        method = cleaned.get("payment_method")
        bank_name = (cleaned.get("bank_name") or "").strip()

        if method == PaymentMethod.BANK and not bank_name:
            self.add_error("bank_name", "Please specify the bank name for bank transfers.")
        if method == PaymentMethod.MOBILE_MONEY:
            cleaned["bank_name"] = ""
        return cleaned


class DocumentUploadForm(forms.Form):
    def __init__(self, *args, semester=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.semester = semester
        if semester:
            self.fields[DocumentType.PREVIOUS_RESULTS] = forms.FileField(label=DocumentType.PREVIOUS_RESULTS.label, required=False)
            self.fields[DocumentType.FEE_LEDGER] = forms.FileField(label=DocumentType.FEE_LEDGER.label, required=False)
            self.fields[DocumentType.PASSPORT_PHOTO] = forms.FileField(label=DocumentType.PASSPORT_PHOTO.label, required=False)
            self.fields[DocumentType.ID_DOCUMENT] = forms.FileField(label=DocumentType.ID_DOCUMENT.label, required=False)
            if semester.extra_doc_1_label.strip():
                self.fields[DocumentType.EXTRA_DOC_1] = forms.FileField(label=semester.extra_doc_1_label, required=False)
            if semester.extra_doc_2_label.strip():
                self.fields[DocumentType.EXTRA_DOC_2] = forms.FileField(label=semester.extra_doc_2_label, required=False)

    def clean(self):
        cleaned_data = super().clean()
        for field_name, uploaded_file in cleaned_data.items():
            if uploaded_file:
                validate_uploaded_file(uploaded_file)
        return cleaned_data


class StaffReviewActionForm(forms.Form):
    ACTION_CHOICES = [("APPROVE", "Approve & Advance"), ("RETURN", "Rebounce / Return"), ("REJECT", "Reject Application")]
    action = forms.ChoiceField(choices=ACTION_CHOICES)
    comment = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 3, "placeholder": "Required when returning or rejecting..."}))

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("action") in {"RETURN", "REJECT"} and not (cleaned.get("comment") or "").strip():
            self.add_error("comment", "Provide a clear reason when returning or rejecting.")
        return cleaned


class StudentRegistrationForm(forms.Form):
    reg_number = forms.CharField(max_length=35, widget=forms.TextInput(attrs={"placeholder": "e.g., 2025/DSWE/DAY/1646/G"}))
    new_password = forms.CharField(widget=forms.PasswordInput(attrs={"placeholder": "Create a secure password", "id": "id_new_password"}), min_length=8)
    confirm_password = forms.CharField(widget=forms.PasswordInput(attrs={"placeholder": "Confirm your password", "id": "id_confirm_password"}), min_length=8)

    def clean_reg_number(self):
        reg_number = (self.cleaned_data.get("reg_number") or "").strip()
        if not reg_number:
            raise ValidationError(GENERIC_REG_ERROR)
        try:
            profile = UserProfile.objects.get(reg_number__iexact=reg_number)
        except UserProfile.DoesNotExist:
            raise ValidationError(GENERIC_REG_ERROR)
        if not reg_number.upper().endswith("/G"):
            raise ValidationError(GENERIC_REG_ERROR)
        return reg_number

    def clean(self):
        cleaned_data = super().clean()
        p1, p2 = cleaned_data.get("new_password"), cleaned_data.get("confirm_password")
        if p1 and p2 and p1 != p2:
            self.add_error("confirm_password", "Passwords do not match.")
        return cleaned_data


# --- SEPARATE LOGIN FORMS ---

class StudentLoginForm(AuthenticationForm):
    username = forms.CharField(
        label="Registration Number",
        widget=forms.TextInput(attrs={"placeholder": "e.g., 2025/DSWE/DAY/1646/G", "autofocus": True}),
    )

    def clean_username(self):
        reg_number = (self.cleaned_data.get("username") or "").strip()
        try:
            profile = UserProfile.objects.get(reg_number__iexact=reg_number)
            if profile.role != UserRole.STUDENT:
                raise ValidationError(GENERIC_AUTH_ERROR)
            return profile.user.username
        except UserProfile.DoesNotExist:
            raise ValidationError(GENERIC_AUTH_ERROR)

    def clean(self):
        cleaned = super().clean()
        if self.errors.get("username") or self.errors.get("password"):
            self.add_error(None, GENERIC_AUTH_ERROR)
        elif not self.errors and getattr(self, "user_cache", None) is None:
            self.add_error(None, GENERIC_AUTH_ERROR)
        return cleaned


class StaffLoginForm(AuthenticationForm):
    username = forms.CharField(
        label="Username",
        widget=forms.TextInput(attrs={"placeholder": "Enter your staff username", "autofocus": True}),
    )

    def clean_username(self):
        identifier = (self.cleaned_data.get("username") or "").strip()
        User = get_user_model()
        try:
            user = User.objects.get(username__iexact=identifier)
            if user.profile.role == UserRole.STUDENT:
                raise ValidationError("Invalid credentials.") # Force staff error
            return user.username
        except User.DoesNotExist:
            raise ValidationError("Invalid credentials.")

    def clean(self):
        cleaned = super().clean()
        if self.errors.get("username") or self.errors.get("password"):
            self.add_error(None, "Invalid staff username or password.")
        elif not self.errors and getattr(self, "user_cache", None) is None:
            self.add_error(None, "Invalid staff username or password.")
        return cleaned