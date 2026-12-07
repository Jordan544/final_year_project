"""Workflow state machine and business services for ECAMS."""
import secrets

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from .models import (
    AllowanceApplication,
    ApplicationStatus,
    DocumentType,
    UserRole,
    WorkflowActionLog,
)


# Maps (current_status, action) -> (allowed_role, next_status)
TRANSITION_RULES = {
    (ApplicationStatus.DRAFT, "SUBMIT"): (
        UserRole.STUDENT,
        ApplicationStatus.REGISTRAR_REVIEW,
    ),
    (ApplicationStatus.RETURNED, "RESUBMIT"): (
        UserRole.STUDENT,
        ApplicationStatus.REGISTRAR_REVIEW,
    ),
    (ApplicationStatus.REGISTRAR_REVIEW, "APPROVE"): (
        UserRole.REGISTRAR,
        ApplicationStatus.ACCOUNTS_REVIEW,
    ),
    (ApplicationStatus.REGISTRAR_REVIEW, "RETURN"): (
        UserRole.REGISTRAR,
        ApplicationStatus.RETURNED,
    ),
    (ApplicationStatus.REGISTRAR_REVIEW, "REJECT"): (
        UserRole.REGISTRAR,
        ApplicationStatus.REJECTED,
    ),
    (ApplicationStatus.ACCOUNTS_REVIEW, "APPROVE"): (
        UserRole.ACCOUNTS,
        ApplicationStatus.DEPUTY_PRINCIPAL_REVIEW,
    ),
    (ApplicationStatus.ACCOUNTS_REVIEW, "RETURN"): (
        UserRole.ACCOUNTS,
        ApplicationStatus.RETURNED,
    ),
    (ApplicationStatus.ACCOUNTS_REVIEW, "REJECT"): (
        UserRole.ACCOUNTS,
        ApplicationStatus.REJECTED,
    ),
    (ApplicationStatus.DEPUTY_PRINCIPAL_REVIEW, "APPROVE"): (
        UserRole.DEPUTY_PRINCIPAL,
        ApplicationStatus.APPROVED,
    ),
    (ApplicationStatus.DEPUTY_PRINCIPAL_REVIEW, "RETURN"): (
        UserRole.DEPUTY_PRINCIPAL,
        ApplicationStatus.RETURNED,
    ),
    (ApplicationStatus.DEPUTY_PRINCIPAL_REVIEW, "REJECT"): (
        UserRole.DEPUTY_PRINCIPAL,
        ApplicationStatus.REJECTED,
    ),
    # --- NEW: Accounts marks as PAID ---
    (ApplicationStatus.APPROVED, "MARK_PAID"): (
        UserRole.ACCOUNTS,
        ApplicationStatus.PAID,
    ),
}


def _generate_unique_slip_code(application: AllowanceApplication) -> str:
    year = timezone.now().year
    token = secrets.token_hex(3).upper()
    return f"ECAMS-{year}-{application.id:04d}-{token}"


def _validate_completeness_before_submit(application: AllowanceApplication) -> None:
    required_docs = {
        DocumentType.PREVIOUS_RESULTS,
        DocumentType.FEE_LEDGER,
        DocumentType.PASSPORT_PHOTO,
        DocumentType.ID_DOCUMENT,
        DocumentType.EXTRA_DOC_1,
    }
    if application.semester.extra_doc_2_label.strip():
        required_docs.add(DocumentType.EXTRA_DOC_2)

    uploaded = set(
        application.documents.exclude(file="").values_list("doc_type", flat=True)
    )
    missing = required_docs - uploaded
    if missing:
        labels = [DocumentType(code).label for code in missing]
        raise ValidationError(f"Missing required documents: {', '.join(labels)}")


@transaction.atomic
def transition_application(
    *,
    application_id: int,
    actor,
    action: str,
    comment: str = "",
    resume_at_returning_office: bool = True,
) -> AllowanceApplication:
    """Execute a validated, atomic state transition on an AllowanceApplication."""
    app = (
        AllowanceApplication.objects.select_for_update()
        .select_related("semester", "student")
        .get(pk=application_id)
    )

    actor_role = getattr(getattr(actor, "profile", None), "role", None)
    if not actor_role:
        raise PermissionDenied("User does not have an assigned ECAMS role.")

    rule_key = (app.status, action)
    if rule_key not in TRANSITION_RULES:
        raise ValidationError(
            f"Action '{action}' is not allowed while application is in "
            f"'{app.get_status_display()}'."
        )

    required_role, next_status = TRANSITION_RULES[rule_key]

    if actor_role != required_role:
        raise PermissionDenied(
            f"Only {required_role} can perform '{action}' at this stage."
        )

    if actor_role == UserRole.STUDENT and app.student_id != actor.id:
        raise PermissionDenied("Students can only submit their own applications.")

    clean_comment = (comment or "").strip()
    if action in {"RETURN", "REJECT"} and not clean_comment:
        raise ValidationError(
            "A clear comment explaining the issue is required when returning or rejecting."
        )
        
    # --- NEW: Require a Payment Reference for MARK_PAID ---
    if action == "MARK_PAID" and not clean_comment:
        raise ValidationError("A Payment Reference (Transaction ID) is required when marking as Paid.")

    if action in {"SUBMIT", "RESUBMIT"}:
        app.full_clean()
        _validate_completeness_before_submit(app)

        deadline = app.semester.application_deadline
        if deadline and timezone.now() > deadline:
            raise ValidationError(
                "The application deadline for this semester has passed."
            )

    previous_status = app.status

    if action == "SUBMIT":
        app.submitted_at = timezone.now()
        app.returned_from_status = None
    elif action == "RESUBMIT":
        if resume_at_returning_office and app.returned_from_status:
            next_status = app.returned_from_status
        app.returned_from_status = None
    elif action == "RETURN":
        app.returned_from_status = previous_status
    elif action == "APPROVE" and next_status == ApplicationStatus.APPROVED:
        app.approved_at = timezone.now()
        if not app.unique_slip_code:
            app.unique_slip_code = _generate_unique_slip_code(app)
    elif action == "MARK_PAID":
        app.payment_reference = clean_comment

    app.status = next_status
    
   
    app.save(
        update_fields=[
            "status",
            "returned_from_status",
            "unique_slip_code",
            "submitted_at",
            "approved_at",
            "payment_reference", # Added
            "updated_at",
        ]
    )

    WorkflowActionLog.objects.create(
        application=app,
        actor=actor,
        actor_role=actor_role,
        action=action,
        from_status=previous_status,
        to_status=next_status,
        comment=clean_comment,
    )

    return app