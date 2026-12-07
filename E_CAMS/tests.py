from django.test import TestCase
"""Smoke tests for the ECAMS workflow engine."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.utils import timezone

from E_CAMS.models import (
    AllowanceApplication,
    ApplicationDocument,
    ApplicationStatus,
    DocumentType,
    SemesterConfig,
    UserRole,
)
from E_CAMS.services import transition_application

User = get_user_model()


class WorkflowTests(TestCase):
    def setUp(self):
        self.sem = SemesterConfig.objects.create(
            name="2026/2027 Sem 1",
            current_functional_fee=544500,
            previous_functional_fee=374500,
            extra_doc_1_label="Printed Answered Survey",
            application_deadline=timezone.now() + timedelta(days=30),
            is_active=True,
        )
        self.student = User.objects.create_user(
            "student1", password="x", email="s@example.com"
        )
        self.student.profile.role = UserRole.STUDENT
        self.student.profile.reg_number = "2025/DSWE/DAY/1646/G"
        self.student.profile.save()

        self.registrar = User.objects.create_user("reg", password="x")
        self.registrar.profile.role = UserRole.REGISTRAR
        self.registrar.profile.save()

        self.accounts = User.objects.create_user("acc", password="x")
        self.accounts.profile.role = UserRole.ACCOUNTS
        self.accounts.profile.save()

        self.dp = User.objects.create_user("dp", password="x")
        self.dp.profile.role = UserRole.DEPUTY_PRINCIPAL
        self.dp.profile.save()

        self.app = AllowanceApplication.objects.create(
            student=self.student,
            semester=self.sem,
            full_name_on_form="Test Student",
            reg_number_on_form="2025/DSWE/DAY/1646/G",
            year_of_study=1,
            semester_number=1,
            payment_method="MOBILE_MONEY",
            account_or_phone="0700000000",
            account_holder_name="Test Student",
        )

    def _attach_all_required_docs(self):
        for dt in (
            DocumentType.PREVIOUS_RESULTS,
            DocumentType.FEE_LEDGER,
            DocumentType.PASSPORT_PHOTO,
            DocumentType.ID_DOCUMENT,
            DocumentType.EXTRA_DOC_1,
        ):
            ApplicationDocument.objects.create(
                application=self.app,
                doc_type=dt,
                file=f"dummy/{dt}.pdf",
            )

    def test_submit_requires_documents(self):
        with self.assertRaises(ValidationError):
            transition_application(
                application_id=self.app.id,
                actor=self.student,
                action="SUBMIT",
            )

    def test_full_happy_path(self):
        self._attach_all_required_docs()
        transition_application(
            application_id=self.app.id, actor=self.student, action="SUBMIT"
        )
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.REGISTRAR_REVIEW)

        transition_application(
            application_id=self.app.id, actor=self.registrar, action="APPROVE"
        )
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.ACCOUNTS_REVIEW)

        transition_application(
            application_id=self.app.id, actor=self.accounts, action="APPROVE"
        )
        self.app.refresh_from_db()
        self.assertEqual(
            self.app.status, ApplicationStatus.DEPUTY_PRINCIPAL_REVIEW
        )

        transition_application(
            application_id=self.app.id, actor=self.dp, action="APPROVE"
        )
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.APPROVED)
        self.assertTrue(self.app.unique_slip_code)
        self.assertIsNotNone(self.app.approved_at)

    def test_wrong_role_cannot_approve(self):
        self._attach_all_required_docs()
        transition_application(
            application_id=self.app.id, actor=self.student, action="SUBMIT"
        )
        with self.assertRaises(PermissionDenied):
            transition_application(
                application_id=self.app.id, actor=self.accounts, action="APPROVE"
            )

    def test_return_requires_comment(self):
        self._attach_all_required_docs()
        transition_application(
            application_id=self.app.id, actor=self.student, action="SUBMIT"
        )
        with self.assertRaises(ValidationError):
            transition_application(
                application_id=self.app.id,
                actor=self.registrar,
                action="RETURN",
                comment="",
            )

    def test_resubmit_resumes_at_returning_office(self):
        self._attach_all_required_docs()
        transition_application(
            application_id=self.app.id, actor=self.student, action="SUBMIT"
        )
        transition_application(
            application_id=self.app.id, actor=self.registrar, action="APPROVE"
        )
        transition_application(
            application_id=self.app.id,
            actor=self.accounts,
            action="RETURN",
            comment="Ledger missing",
        )
        self.app.refresh_from_db()
        self.assertEqual(self.app.returned_from_status, ApplicationStatus.ACCOUNTS_REVIEW)

        transition_application(
            application_id=self.app.id, actor=self.student, action="RESUBMIT"
        )
        self.app.refresh_from_db()
        # Should resume at accounts, not redo registrar.
        self.assertEqual(self.app.status, ApplicationStatus.ACCOUNTS_REVIEW)

    def test_submit_after_deadline_rejected(self):
        self._attach_all_required_docs()
        self.sem.application_deadline = timezone.now() - timedelta(days=1)
        self.sem.save()
        with self.assertRaises(ValidationError):
            transition_application(
                application_id=self.app.id, actor=self.student, action="SUBMIT"
            )