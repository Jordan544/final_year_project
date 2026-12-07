from datetime import timedelta
from decimal import Decimal
import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from E_CAMS.models import (
    AllowanceApplication,
    ApplicationDocument,
    ApplicationStatus,
    DocumentType,
    PaymentMethod,
    SemesterConfig,
    UserProfile,
    UserRole,
    WorkflowActionLog,
)
from E_CAMS.services import transition_application

User = get_user_model()


def _make_user(username: str, role: str, reg_number: str | None = None):
    user = User.objects.create_user(
        username=username,
        password="StrongPassword123!",
        first_name=username.capitalize(),
        last_name="UICT",
    )
    UserProfile.objects.create(
        user=user,
        role=role,
        reg_number=reg_number,
        course="Diploma in Software Engineering",
        cohort_year=2025,
    )
    return user


@pytest.fixture
def semester():
    return SemesterConfig.objects.create(
        name="2026/2027 Sem 1",
        current_functional_fee=Decimal("544500.00"),
        previous_functional_fee=Decimal("374500.00"),
        extra_doc_1_label="Printed Answered Student Survey",
        extra_doc_2_label="",
        is_active=True,
        application_deadline=timezone.now() + timedelta(days=14),
    )


@pytest.fixture
def users():
    return {
        "student": _make_user("jordan_student", UserRole.STUDENT, "2025/DSWE/DAY/1646/G"),
        "other_student": _make_user("other_student", UserRole.STUDENT, "2025/DSWE/DAY/1647/G"),
        "registrar": _make_user("registrar_staff", UserRole.REGISTRAR),
        "accounts": _make_user("accounts_staff", UserRole.ACCOUNTS),
        "deputy": _make_user("deputy_principal", UserRole.DEPUTY_PRINCIPAL),
    }


@pytest.fixture
def draft_app(semester, users):
    return AllowanceApplication.objects.create(
        student=users["student"],
        semester=semester,
        status=ApplicationStatus.DRAFT,
        full_name_on_form="Sentongo Jordan",
        reg_number_on_form="2025/DSWE/DAY/1646/G",
        year_of_study=2,
        semester_number=1,
        payment_method=PaymentMethod.MOBILE_MONEY,
        bank_name="",
        account_or_phone="256700000000",
        account_holder_name="Sentongo Jordan",
    )


def _attach_required_docs(app: AllowanceApplication):
    required = [
        DocumentType.PREVIOUS_RESULTS,
        DocumentType.FEE_LEDGER,
        DocumentType.PASSPORT_PHOTO,
        DocumentType.ID_DOCUMENT,
        DocumentType.EXTRA_DOC_1,
    ]
    for doc_type in required:
        dummy = SimpleUploadedFile(f"{doc_type.lower()}.pdf", b"%PDF-1.4 sample content", content_type="application/pdf")
        ApplicationDocument.objects.create(application=app, doc_type=doc_type, file=dummy)


@pytest.mark.django_db
def test_submit_blocks_when_required_documents_missing(draft_app, users):
    with pytest.raises(ValidationError):
        transition_application(
            application_id=draft_app.id,
            actor=users["student"],
            action="SUBMIT",
        )


@pytest.mark.django_db
def test_full_approval_workflow_generates_unique_slip_code(draft_app, users):
    _attach_required_docs(draft_app)

    # 1. Student submits -> Academic Registrar
    app = transition_application(application_id=draft_app.id, actor=users["student"], action="SUBMIT")
    assert app.status == ApplicationStatus.REGISTRAR_REVIEW
    assert app.submitted_at is not None

    # 2. Registrar approves -> Accounts
    app = transition_application(application_id=app.id, actor=users["registrar"], action="APPROVE")
    assert app.status == ApplicationStatus.ACCOUNTS_REVIEW

    # 3. Accounts approves -> Deputy Principal
    app = transition_application(application_id=app.id, actor=users["accounts"], action="APPROVE")
    assert app.status == ApplicationStatus.DEPUTY_PRINCIPAL_REVIEW

    # 4. Deputy Principal approves -> Approved + Unique Slip Code
    app = transition_application(application_id=app.id, actor=users["deputy"], action="APPROVE")
    assert app.status == ApplicationStatus.APPROVED
    assert app.approved_at is not None
    assert app.unique_slip_code is not None
    assert app.unique_slip_code.startswith("ECAMS-")

    # Verify audit trail captured all 4 steps
    logs = WorkflowActionLog.objects.filter(application=app)
    assert logs.count() == 4


@pytest.mark.django_db
def test_rebounce_with_comment_and_resubmit_resumes_at_returning_office(draft_app, users):
    _attach_required_docs(draft_app)

    app = transition_application(application_id=draft_app.id, actor=users["student"], action="SUBMIT")
    app = transition_application(application_id=app.id, actor=users["registrar"], action="APPROVE")

    # Accounts rebounces application with a comment
    app = transition_application(
        application_id=app.id,
        actor=users["accounts"],
        action="RETURN",
        comment="Functional fee ledger shows 300,000 UGX instead of 544,500 UGX.",
    )
    assert app.status == ApplicationStatus.RETURNED
    assert app.returned_from_status == ApplicationStatus.ACCOUNTS_REVIEW

    # Student resubmits -> resumes directly at Accounts review
    app = transition_application(
        application_id=app.id,
        actor=users["student"],
        action="RESUBMIT",
        resume_at_returning_office=True,
    )
    assert app.status == ApplicationStatus.ACCOUNTS_REVIEW
    assert app.returned_from_status is None


@pytest.mark.django_db
def test_return_or_reject_requires_comment(draft_app, users):
    _attach_required_docs(draft_app)
    app = transition_application(application_id=draft_app.id, actor=users["student"], action="SUBMIT")

    with pytest.raises(ValidationError):
        transition_application(
            application_id=app.id,
            actor=users["registrar"],
            action="RETURN",
            comment="   ",
        )


@pytest.mark.django_db
def test_role_and_ownership_guards_enforce_security(draft_app, users):
    _attach_required_docs(draft_app)

    # Another student cannot submit Jordan's draft
    with pytest.raises(PermissionDenied):
        transition_application(
            application_id=draft_app.id,
            actor=users["other_student"],
            action="SUBMIT",
        )

    app = transition_application(application_id=draft_app.id, actor=users["student"], action="SUBMIT")

    # Accounts cannot approve an application still in Registrar review
    with pytest.raises(PermissionDenied):
        transition_application(
            application_id=app.id,
            actor=users["accounts"],
            action="APPROVE",
        )