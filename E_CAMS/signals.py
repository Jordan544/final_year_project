"""Signal handlers: auto-create UserProfile + send workflow notifications."""
from django.contrib.auth import get_user_model
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.utils.html import strip_tags
from django.conf import settings
import logging
from .models import UserProfile, UserRole, WorkflowActionLog 


from .models import UserProfile, WorkflowActionLog

User = get_user_model()
logger = logging.getLogger(__name__)



@receiver(post_save, sender=User)
def ensure_user_profile(sender, instance, created, **kwargs):
    """Every Django user gets exactly one ECAMS profile."""
    if created:
        profile = UserProfile.objects.create(user=instance)
        if instance.is_superuser:
            profile.role = UserRole.ADMIN
            profile.save()


@receiver(post_save, sender=WorkflowActionLog)
def notify_student_on_workflow_action(sender, instance, created, **kwargs):
    """Notify the student by email whenever a staff member acts on their application."""
    if not created:
        return
    if instance.action not in {"APPROVE", "RETURN", "REJECT"}:
        return

    app = instance.application
    student = app.student
    
    if not student.email:
        return

    # --- Determine the Subject based on the action ---
    if instance.action == "APPROVE":
        if app.status == "APPROVED":
            subject = f"[ECAMS] APPROVED: Your Living-Out Allowance (Ref: {app.unique_slip_code})"
        else:
            subject = f"[ECAMS] Update: Your application moved to {app.get_status_display()}"
    elif instance.action == "RETURN":
        subject = f"[ECAMS] ACTION REQUIRED: Your application was returned"
    else:
        subject = f"[ECAMS] Update: Your application status"


    # --- Build the HTML Email Context ---
    # Note: We removed "status_color" because the HTML template now handles colors via CSS classes.
    context = {
        "student_name": student.get_full_name() or student.username,
        "semester_name": app.semester.name,
        "actor_role": instance.actor_role.replace('_', ' ').title(),
        "status": app.get_status_display(),
        "reg_number": app.reg_number_on_form,
        "comment": instance.comment,
        "is_approved": app.status == "APPROVED",
        "slip_code": app.unique_slip_code,
    }

    # --- Render the HTML Template ---
    html_message = render_to_string("emails/workflow_notification.html", context)
    # Create a plain-text fallback for email clients that don't support HTML
    plain_message = strip_tags(html_message)

    # --- Send the Email ---
    try:
        msg = EmailMultiAlternatives(
            subject=subject,
            body=plain_message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[student.email]
        )
        msg.attach_alternative(html_message, "text/html")
        msg.send(fail_silently=False)
    except Exception as e:
        # Log the error so the system doesn't crash if the email server fails
        logger.error(f"Failed to send email to {student.email}: {str(e)}")