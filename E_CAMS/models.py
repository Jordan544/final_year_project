import os
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction


class UserRole(models.TextChoices):
    STUDENT = "STUDENT", "Student"
    REGISTRAR = "REGISTRAR", "Academic Registrar"
    ACCOUNTS = "ACCOUNTS", "Accounts Office"
    DEPUTY_PRINCIPAL = "DEPUTY_PRINCIPAL", "Deputy Principal"
    ADMIN = "ADMIN", "System Administrator"


class ApplicationStatus(models.TextChoices):
    DRAFT = "DRAFT", "Draft"
    REGISTRAR_REVIEW = "REGISTRAR_REVIEW", "Pending Academic Registrar"
    ACCOUNTS_REVIEW = "ACCOUNTS_REVIEW", "Pending Accounts Office"
    DEPUTY_PRINCIPAL_REVIEW = "DEPUTY_PRINCIPAL_REVIEW", "Pending Deputy Principal"
    APPROVED = "APPROVED", "Approved & Ready for Slip"
    PAID = "PAID", "Funds Disbursed (Paid)"
    RETURNED = "RETURNED", "Returned for Corrections"
    REJECTED = "REJECTED", "Rejected"


class PaymentMethod(models.TextChoices):
    BANK = "BANK", "Bank Account"
    MOBILE_MONEY = "MOBILE_MONEY", "Mobile Money"


class DocumentType(models.TextChoices):
    PREVIOUS_RESULTS = "PREVIOUS_RESULTS", "Previous Semester Results"
    FEE_LEDGER = "FEE_LEDGER", "Accounts Functional Fee Ledger"
    PASSPORT_PHOTO = "PASSPORT_PHOTO", "Current Passport Photo"
    ID_DOCUMENT = "ID_DOCUMENT", "Student ID / National ID / Passport"
    EXTRA_DOC_1 = "EXTRA_DOC_1", "Semester Requirement 1"
    EXTRA_DOC_2 = "EXTRA_DOC_2", "Semester Requirement 2"


def application_upload_path(instance, filename):
    ext = os.path.splitext(filename)[1].lower()
    return (
        f"ecams_private/sem_{instance.application.semester_id}/"
        f"app_{instance.application_id}/"
        f"{instance.doc_type}_{uuid.uuid4().hex[:10]}{ext}"
    )


class UserProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile"
    )
    role = models.CharField(
        max_length=25, choices=UserRole.choices, default=UserRole.STUDENT
    )
    reg_number = models.CharField(
        max_length=35,
        unique=True,
        null=True,
        blank=True,
        help_text="e.g., 2025/SCS/DAY/1560/G",
    )
    phone_number = models.CharField(max_length=20, blank=True)
    course = models.CharField(max_length=120, blank=True)
    cohort_year = models.PositiveSmallIntegerField(null=True, blank=True)

    def clean(self):
        if self.reg_number is not None:
            cleaned = self.reg_number.strip()
            self.reg_number = cleaned or None
            
            if self.role == UserRole.STUDENT and self.reg_number:
                if not self.reg_number.upper().endswith("/G"):
                    raise ValidationError({
                        "reg_number": "Only Government students (ending in /G) are eligible for ECAMS. Private students (/P) are excluded."
                    })

    def __str__(self):
        name = self.user.get_full_name() or self.user.username
        return f"{name} ({self.get_role_display()})"


class SemesterConfig(models.Model):
    name = models.CharField(max_length=60, unique=True, help_text="e.g., 2026/2027 Sem 1")
    current_functional_fee = models.DecimalField(max_digits=12, decimal_places=2)
    previous_functional_fee = models.DecimalField(max_digits=12, decimal_places=2)
    max_allowance = models.DecimalField(
        max_digits=12, decimal_places=2, default=1050000.00, 
        help_text="Maximum allowance a government student can receive (e.g., 1,050,000 UGX)."
    )
    extra_doc_1_label = models.CharField(
        max_length=150, help_text="e.g., Printed Answered Student Survey"
    )
    extra_doc_2_label = models.CharField(
        max_length=150, blank=True, help_text="Optional second semester-specific document"
    )
    is_active = models.BooleanField(default=False)
    application_deadline = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        with transaction.atomic():
            super().save(*args, **kwargs)
            if self.is_active:
                (
                    SemesterConfig.objects.exclude(pk=self.pk)
                    .filter(is_active=True)
                    .update(is_active=False)
                )

    def __str__(self):
        state = "Active" if self.is_active else "Inactive"
        return f"{self.name} ({state})"


class AllowanceApplication(models.Model):
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="allowance_applications",
    )
    semester = models.ForeignKey(
        SemesterConfig, on_delete=models.PROTECT, related_name="applications"
    )
    status = models.CharField(
        max_length=30,
        choices=ApplicationStatus.choices,
        default=ApplicationStatus.DRAFT,
        db_index=True,
    )

    current_step = models.PositiveSmallIntegerField(
        default=1, 
        help_text="Tracks the current step the student is on (1-6)."
    )

    returned_from_status = models.CharField(
        max_length=30,
        choices=ApplicationStatus.choices,
        null=True,
        blank=True,
        help_text="Tracks which stage rebounced the application so it can resume cleanly.",
    )
    

    # Consent form & payout fields
    full_name_on_form = models.CharField(max_length=150)
    reg_number_on_form = models.CharField(max_length=35)
    year_of_study = models.PositiveSmallIntegerField(default=1)
    semester_number = models.PositiveSmallIntegerField(default=1)

    payment_method = models.CharField(max_length=20, choices=PaymentMethod.choices)
    bank_name = models.CharField(max_length=100, blank=True)
    account_or_phone = models.CharField(max_length=50)
    account_holder_name = models.CharField(max_length=150)

    # Fee Calculation Fields
    functional_fee_paid = models.DecimalField(
        max_digits=12, decimal_places=2, default=0.00, 
        help_text="Amount the student paid for functional fees."
    )
    allowance_amount = models.DecimalField(
        max_digits=12, decimal_places=2, default=0.00, 
        help_text="Automatically calculated amount the student will receive."
    )
    payment_reference = models.CharField(
        max_length=100, blank=True, 
        help_text="Transaction ID from Bank/Mobile Money (Accounts Office only)."
    )

    # Issued only on final Deputy Principal approval
    unique_slip_code = models.CharField(
        max_length=40, unique=True, null=True, blank=True
    )
    submitted_at = models.DateTimeField(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["student", "semester"],
                name="unique_student_application_per_semester",
            )
        ]
        ordering = ["-updated_at"]

    def clean(self):
        if self.payment_method == PaymentMethod.BANK and not (self.bank_name or "").strip():
            raise ValidationError(
                {"bank_name": "Bank name is required when payment method is Bank."}
            )

    def __str__(self):
        return f"{self.reg_number_on_form} - {self.semester.name} [{self.status}]"


class ApplicationDocument(models.Model):
    application = models.ForeignKey(
        AllowanceApplication, on_delete=models.CASCADE, related_name="documents"
    )
    doc_type = models.CharField(max_length=25, choices=DocumentType.choices)
    file = models.FileField(upload_to=application_upload_path)
    is_verified = models.BooleanField(default=False)
    staff_note = models.CharField(max_length=255, blank=True)
    uploaded_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["application", "doc_type"],
                name="unique_doc_type_per_application",
            )
        ]

    def __str__(self):
        return f"App #{self.application_id} - {self.get_doc_type_display()}"


class WorkflowActionLog(models.Model):
    application = models.ForeignKey(
        AllowanceApplication, on_delete=models.CASCADE, related_name="audit_logs"
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="workflow_actions",
    )
    actor_role = models.CharField(max_length=25, choices=UserRole.choices)
    action = models.CharField(max_length=30)
    from_status = models.CharField(max_length=30, choices=ApplicationStatus.choices)
    to_status = models.CharField(max_length=30, choices=ApplicationStatus.choices)
    comment = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return (
            f"App #{self.application_id}: "
            f"{self.from_status} -> {self.to_status} ({self.action})"
        )