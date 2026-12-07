import csv
import decimal
from functools import wraps
import json
from django.http import JsonResponse
from django.contrib import messages
from django.contrib.auth import get_user_model, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.views import LoginView
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.generic import FormView
from django.utils.safestring import mark_safe

from .forms import (
    ConsentApplicationForm,
    DocumentUploadForm,
    StaffReviewActionForm,
    StudentRegistrationForm,
    StudentLoginForm,
    StaffLoginForm,
)
from .models import (
    AllowanceApplication,
    ApplicationDocument,
    ApplicationStatus,
    DocumentType,
    SemesterConfig,
    UserRole,
    UserProfile,
    WorkflowActionLog,
)
from .services import transition_application

User = get_user_model()


def role_required(*allowed_roles):
    def decorator(view_func):
        @wraps(view_func)
        @login_required
        def _wrapped(request, *args, **kwargs):
            if request.user.check_password("password123"):
                if request.path != reverse_lazy("force_password_change"):
                    messages.warning(request, "You must update your password before accessing the system.")
                    return redirect("force_password_change")

            role = getattr(getattr(request.user, "profile", None), "role", None)
            if role not in allowed_roles:
                raise PermissionDenied(
                    "You do not have permission to access this dashboard."
                )
            return view_func(request, *args, **kwargs)
        return _wrapped
    return decorator


def _get_active_semester():
    return SemesterConfig.objects.filter(is_active=True).first()


def _is_deadline_passed(semester):
    return bool(
        semester
        and semester.application_deadline
        and timezone.now() > semester.application_deadline
    )


def portal_landing(request):
    if request.user.is_authenticated:
        return redirect("portal_home")
    return render(request, "ecams/landing.html")


class StudentLoginView(LoginView):
    template_name = "registration/student_login.html"
    authentication_form = StudentLoginForm
    redirect_authenticated_user = True

    def form_valid(self, form):
        response = super().form_valid(form)
        if self.request.user.check_password("password123"):
            messages.warning(self.request, "For security reasons, you must create a new password before proceeding.")
            return redirect("signup")
        return response


class StaffLoginView(LoginView):
    template_name = "registration/staff_login.html"
    authentication_form = StaffLoginForm
    redirect_authenticated_user = True

    def form_valid(self, form):
        response = super().form_valid(form)
        if self.request.user.check_password("password123"):
            messages.warning(self.request, "For security reasons, you must change your default password before proceeding.")
            return redirect("force_password_change")
        return response


@login_required
def force_password_change(request):
    if not request.user.check_password("password123"):
        return redirect("portal_home")

    if request.method == "POST":
        form = PasswordChangeForm(request.user, request.POST)
        if form.is_valid():
            user = form.save()
            update_session_auth_hash(request, user)
            messages.success(request, "Your password has been successfully updated. Welcome to ECAMS!")
            return redirect("portal_home")
        else:
            messages.error(request, "Please correct the errors below.")
    else:
        form = PasswordChangeForm(request.user)

    return render(request, "registration/force_password_change.html", {"form": form})


class StudentSignUpView(FormView):
    template_name = "ecams/signup.html"
    form_class = StudentRegistrationForm
    success_url = reverse_lazy("student_dashboard")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        if self.request.user.is_authenticated:
            kwargs['initial'] = {'reg_number': self.request.user.profile.reg_number}
        return kwargs

    def form_valid(self, form):
        reg_number = form.cleaned_data["reg_number"]
        new_password = form.cleaned_data["new_password"]
        
        try:
            profile = UserProfile.objects.get(reg_number__iexact=reg_number)
        except UserProfile.DoesNotExist:
            form.add_error(None, "We couldn't find an eligible account for that registration number.")
            return self.form_invalid(form)

        profile.user.set_password(new_password)
        profile.user.save()
        
        update_session_auth_hash(self.request, profile.user)
        
        messages.success(self.request, "Your password has been successfully created. Welcome to ECAMS!")
        return super().form_valid(form)


@login_required
def portal_home(request):
    if request.user.check_password("password123"):
        return redirect("force_password_change")

    role = getattr(getattr(request.user, "profile", None), "role", None)
    
    routes = {
        UserRole.STUDENT: "student_dashboard",
        UserRole.REGISTRAR: "registrar_dashboard",
        UserRole.ACCOUNTS: "accounts_dashboard",
        UserRole.DEPUTY_PRINCIPAL: "deputy_principal_dashboard",
        UserRole.ADMIN: "admin_portal_dashboard",
    }
    
    target = routes.get(role)
    if target:
        return redirect(target)
        
    messages.error(request, "Your account has no assigned ECAMS role. Contact the administrator.")
    return render(request, "ecams/no_role.html")


@role_required(UserRole.STUDENT)
def student_dashboard(request):
    semester = _get_active_semester()
    application = None
    if semester:
        application = (
            AllowanceApplication.objects.filter(student=request.user, semester=semester)
            .prefetch_related("documents", "audit_logs")
            .first()
        )
    return render(request, "ecams/student_dashboard.html", {"semester": semester, "application": application})


@role_required(UserRole.STUDENT)
def edit_application(request):
    semester = _get_active_semester()
    if not semester:
        messages.error(request, "No active allowance application window is open right now.")
        return redirect("student_dashboard")

    profile = getattr(request.user, "profile", None)
    application, _ = AllowanceApplication.objects.get_or_create(
        student=request.user,
        semester=semester,
        defaults={
            "full_name_on_form": request.user.get_full_name() or request.user.username,
            "reg_number_on_form": getattr(profile, "reg_number", "") or "",
            "year_of_study": 1,
            "semester_number": 1,
            "payment_method": "MOBILE_MONEY",
            "account_holder_name": request.user.get_full_name() or request.user.username,
            "account_or_phone": "",
        },
    )

    editable = {ApplicationStatus.DRAFT, ApplicationStatus.RETURNED}
    if application.status not in editable:
        messages.info(request, "Your application is locked while under review or approved.")
        return redirect("student_dashboard")

    is_ajax = request.headers.get('x-requested-with') == 'XMLHttpRequest'

    # --- AJAX AUTO-SAVE LOGIC ---
    if request.method == "POST" and is_ajax:
        submit_type = request.POST.get("submit_type")
        if submit_type not in {"next_step", "prev_step", "SUBMIT", "RESUBMIT"}:
            application.refresh_from_db()
            form = ConsentApplicationForm(request.POST, instance=application)
            for field in form.fields:
                form.fields[field].required = False
                
            if form.is_valid():
                app = form.save(commit=False)
                app.full_name_on_form = application.full_name_on_form
                app.reg_number_on_form = application.reg_number_on_form
                app.save()
                return JsonResponse({"status": "success"})
            return JsonResponse({"status": "error", "errors": form.errors}, status=400)

    # --- STANDARD FORM HANDLING ---
    form = ConsentApplicationForm(request.POST or None, instance=application)
    doc_form = DocumentUploadForm(request.POST or None, request.FILES or None, semester=semester)

    if request.method == "POST":
        submit_type = request.POST.get("submit_type", "save_draft")
        current_step = application.current_step

        # =========================================================
        # STEP-SPECIFIC VALIDATION
        # =========================================================
        is_valid = True
        error_message = ""

        if submit_type in {"next_step", "save_draft"}:
            if current_step == 1:
                if not request.POST.get("full_name_on_form"):
                    is_valid = False
                    error_message = "Full Name is required."
                if not request.POST.get("reg_number_on_form"):
                    is_valid = False
                    error_message = "Registration Number is required."
            elif current_step == 3:
                if not request.POST.get("payment_method"):
                    is_valid = False
                    error_message = "Payment Method is required."
                if not request.POST.get("account_or_phone"):
                    is_valid = False
                    error_message = "Account/Mobile Number is required."
                if not request.POST.get("account_holder_name"):
                    is_valid = False
                    error_message = "Account Owner Name is required."
                if not request.POST.get("bank_name", "").strip():
                    is_valid = False
                    error_message = "Provider/Bank Name is required (e.g., MTN, Airtel, Stanbic)."
            elif current_step == 4:
                if not request.POST.get("functional_fee_paid"):
                    is_valid = False
                    error_message = "Functional Fee Paid is required."

        if not is_valid:
            if is_ajax:
                return JsonResponse({"status": "error", "message": error_message}, status=400)
            else:
                messages.error(request, error_message)
                return redirect("edit_application")

        # =========================================================
        # PROCESSING LOGIC
        # =========================================================
        if submit_type == "upload_doc":
            if doc_form.is_valid():
                files_uploaded = False
                for doc_type, uploaded_file in doc_form.cleaned_data.items():
                    if uploaded_file:
                        ApplicationDocument.objects.update_or_create(
                            application=application,
                            doc_type=doc_type,
                            defaults={"file": uploaded_file, "is_verified": False, "staff_note": ""},
                        )
                        files_uploaded = True
                if files_uploaded:
                    messages.success(request, "Documents uploaded successfully.")
                return redirect("edit_application")
            messages.error(request, "Please check your file formats.")

        elif is_valid:
            if current_step == 1:
                application.full_name_on_form = request.POST.get("full_name_on_form")
                application.reg_number_on_form = request.POST.get("reg_number_on_form")
                application.year_of_study = int(request.POST.get("year_of_study") or 1)
                application.semester_number = int(request.POST.get("semester_number") or 1)
                
            elif current_step == 3:
                application.payment_method = request.POST.get("payment_method")
                application.account_or_phone = request.POST.get("account_or_phone")
                application.account_holder_name = request.POST.get("account_holder_name")
                application.bank_name = request.POST.get("bank_name", "").strip()
                    
            elif current_step == 4:
                try:
                    fee_paid = decimal.Decimal(request.POST.get("functional_fee_paid") or 0)
                except (ValueError, TypeError):
                    fee_paid = decimal.Decimal(0)
                    
                application.functional_fee_paid = fee_paid
                
                full_fee = semester.current_functional_fee
                max_allowance = semester.max_allowance
                outstanding = max(full_fee - fee_paid, 0)
                calculated_allowance = max_allowance - outstanding
                application.allowance_amount = max(0, min(calculated_allowance, max_allowance))

            if submit_type == "next_step":
                if application.current_step < 6:
                    application.current_step += 1
                application.save()
                
                if is_ajax:
                    application.refresh_from_db()
                    response_data = {
                        "status": "success", 
                        "next_step": application.current_step,
                        "verified_name": application.full_name_on_form,
                        "verified_reg": application.reg_number_on_form
                    }
                    print("DEBUG: SENDING TO BROWSER:", response_data)
                    
                    # FAILSAFE: If data is empty but we are past step 1, fetch it from the user profile
                    if not response_data["verified_name"]:
                         response_data["verified_name"] = request.user.get_full_name() or request.user.username
                    if not response_data["verified_reg"]:
                         response_data["verified_reg"] = request.user.profile.reg_number
                         
                    return JsonResponse(response_data)
                return redirect("edit_application")
            
            elif submit_type == "prev_step":
                if application.current_step > 1:
                    application.current_step -= 1
                application.save()
                return redirect("edit_application")
            
            elif submit_type in {"SUBMIT", "RESUBMIT"}:
                application.current_step = 6
                application.save()
                try:
                    transition_application(
                        application_id=application.id,
                        actor=request.user,
                        action=submit_type,
                    )
                    messages.success(request, "Application submitted successfully.")
                    return redirect("student_dashboard")
                except ValidationError as exc:
                    for m in exc.messages:
                        messages.error(request, m)

    # --- FORCE RELOAD ---
    application.refresh_from_db()

    # --- BUILD DOCUMENT LIST FOR THE TEMPLATE ---
    existing_docs = {doc.doc_type: doc for doc in application.documents.all()}
    document_ui_list = []

    for field in doc_form:
        doc_type_val = field.name
        existing_doc = existing_docs.get(doc_type_val)
        document_ui_list.append({
            "field": field,
            "doc_type": doc_type_val,
            "is_uploaded": existing_doc is not None,
            "existing_doc": existing_doc,
        })

    return render(
        request,
        "ecams/edit_application.html",
        {
            "semester": semester,
            "application": application,
            "form": form,
            "doc_form": doc_form,
            "document_ui_list": document_ui_list,
            "deadline_passed": _is_deadline_passed(semester),
        },
    )


def _staff_queue_view(request, target_status, office_title):
    query = (request.GET.get("q") or "").strip()
    pending_qs = (
        AllowanceApplication.objects.filter(status=target_status)
        .select_related("semester", "student", "student__profile")
        .order_by("-submitted_at")
    )
    
    if target_status == ApplicationStatus.REGISTRAR_REVIEW:
        processed_qs = AllowanceApplication.objects.filter(status__in=[ApplicationStatus.ACCOUNTS_REVIEW, ApplicationStatus.DEPUTY_PRINCIPAL_REVIEW, ApplicationStatus.APPROVED, ApplicationStatus.PAID])
    elif target_status == ApplicationStatus.ACCOUNTS_REVIEW:
        processed_qs = AllowanceApplication.objects.filter(status__in=[ApplicationStatus.DEPUTY_PRINCIPAL_REVIEW, ApplicationStatus.APPROVED, ApplicationStatus.PAID])
    elif target_status == ApplicationStatus.DEPUTY_PRINCIPAL_REVIEW:
        processed_qs = AllowanceApplication.objects.filter(status__in=[ApplicationStatus.APPROVED, ApplicationStatus.PAID])
    else:
        processed_qs = AllowanceApplication.objects.none()

    processed_qs = processed_qs.select_related("semester", "student", "student__profile").order_by("-updated_at")

    if query:
        search_filter = (
            Q(reg_number_on_form__icontains=query) | Q(full_name_on_form__icontains=query) |
            Q(student__profile__course__icontains=query) | Q(unique_slip_code__icontains=query)
        )
        pending_qs = pending_qs.filter(search_filter)
        processed_qs = processed_qs.filter(search_filter)

    return render(request, "ecams/staff_dashboard.html", {
        "office_title": office_title, "pending_applications": pending_qs,
        "processed_applications": processed_qs, "query": query, "target_status": target_status,
    })

@role_required(UserRole.REGISTRAR, UserRole.ACCOUNTS, UserRole.DEPUTY_PRINCIPAL)
def staff_search_api(request):
    query = (request.GET.get("q") or "").strip()
    status_param = request.GET.get("status")
    view_type = request.GET.get("view", "pending")
    target_status = status_param if status_param else ApplicationStatus.REGISTRAR_REVIEW
    
    if view_type == "pending":
        qs = AllowanceApplication.objects.filter(status=target_status)
    else:
        if target_status == ApplicationStatus.REGISTRAR_REVIEW:
            qs = AllowanceApplication.objects.filter(status__in=[ApplicationStatus.ACCOUNTS_REVIEW, ApplicationStatus.DEPUTY_PRINCIPAL_REVIEW, ApplicationStatus.APPROVED, ApplicationStatus.PAID])
        elif target_status == ApplicationStatus.ACCOUNTS_REVIEW:
            qs = AllowanceApplication.objects.filter(status__in=[ApplicationStatus.DEPUTY_PRINCIPAL_REVIEW, ApplicationStatus.APPROVED, ApplicationStatus.PAID])
        elif target_status == ApplicationStatus.DEPUTY_PRINCIPAL_REVIEW:
            qs = AllowanceApplication.objects.filter(status__in=[ApplicationStatus.APPROVED, ApplicationStatus.PAID])
        else:
            qs = AllowanceApplication.objects.none()
            
    qs = qs.select_related("semester", "student", "student__profile").order_by("-updated_at")
    if query:
        qs = qs.filter(
            Q(reg_number_on_form__icontains=query) | Q(full_name_on_form__icontains=query) |
            Q(student__profile__course__icontains=query) | Q(unique_slip_code__icontains=query)
        )

    template = "ecams/_staff_table_rows.html" if view_type == "pending" else "ecams/_staff_table_rows_processed.html"
    html = render_to_string(template, {"applications": qs})
    
    return JsonResponse({"html": html, "count": qs.count()})

@role_required(UserRole.REGISTRAR)
def registrar_dashboard(request):
    return _staff_queue_view(request, ApplicationStatus.REGISTRAR_REVIEW, "Academic Registrar Dashboard")

@role_required(UserRole.ACCOUNTS)
def accounts_dashboard(request):
    return _staff_queue_view(request, ApplicationStatus.ACCOUNTS_REVIEW, "Accounts Office Dashboard")

@role_required(UserRole.DEPUTY_PRINCIPAL)
def deputy_principal_dashboard(request):
    return _staff_queue_view(request, ApplicationStatus.DEPUTY_PRINCIPAL_REVIEW, "Deputy Principal Dashboard")


@role_required(UserRole.ACCOUNTS)
def accounts_payout_queue(request):
    apps = AllowanceApplication.objects.filter(status=ApplicationStatus.APPROVED).select_related("student", "student__profile").order_by("updated_at")
    return render(request, "ecams/accounts_payout.html", {"applications": apps})

@role_required(UserRole.REGISTRAR, UserRole.ACCOUNTS, UserRole.DEPUTY_PRINCIPAL)
def review_application_detail(request, application_id):
    application = get_object_or_404(AllowanceApplication.objects.select_related("semester", "student").prefetch_related("documents", "audit_logs"), pk=application_id)
    role = getattr(getattr(request.user, "profile", None), "role", None)
    
    expected_status = {
        UserRole.REGISTRAR: ApplicationStatus.REGISTRAR_REVIEW,
        UserRole.ACCOUNTS: ApplicationStatus.ACCOUNTS_REVIEW,
        UserRole.DEPUTY_PRINCIPAL: ApplicationStatus.DEPUTY_PRINCIPAL_REVIEW,
    }.get(role)

    if application.status != expected_status:
        messages.error(request, "This application is not currently at your review stage.")
        return redirect("portal_home")

    hidden_docs = []
    if role == UserRole.ACCOUNTS:
        hidden_docs = ["ID_DOCUMENT", "PASSPORT_PHOTO", "PREVIOUS_RESULTS", "EXTRA_DOC_1", "EXTRA_DOC_2"]

    return render(request, "ecams/review_application.html", {"application": application, "hidden_docs": hidden_docs})

@role_required(UserRole.REGISTRAR, UserRole.ACCOUNTS, UserRole.DEPUTY_PRINCIPAL)
def review_application(request, application_id):
    if request.method != "POST":
        return redirect("portal_home")

    form = StaffReviewActionForm(request.POST)
    if not form.is_valid():
        for field_errors in form.errors.values():
            for err in field_errors:
                messages.error(request, err)
        return redirect("review_application_detail", application_id=application_id)

    try:
        updated = transition_application(
            application_id=application_id, actor=request.user,
            action=form.cleaned_data["action"], comment=form.cleaned_data["comment"],
        )
        messages.success(request, f"Application for {updated.reg_number_on_form} updated to {updated.get_status_display()}.")
    except (PermissionDenied, ValidationError) as exc:
        msg = exc.messages[0] if hasattr(exc, "messages") else str(exc)
        messages.error(request, msg)

    return redirect("portal_home")

@role_required(UserRole.REGISTRAR, UserRole.ACCOUNTS, UserRole.DEPUTY_PRINCIPAL)
def toggle_document_verification(request, doc_id):
    if request.method != "POST":
        return redirect("portal_home")

    doc = get_object_or_404(ApplicationDocument.objects.select_related("application"), pk=doc_id)
    new_note = (request.POST.get("staff_note") or "").strip()
    
    doc.staff_note = new_note
    doc.is_verified = not doc.is_verified
    doc.save(update_fields=["is_verified", "staff_note"])

    status_word = "verified" if doc.is_verified else "unverified"
    messages.success(request, f"Document '{doc.get_doc_type_display()}' marked as {status_word}.")
    
    return redirect("review_application_detail", application_id=doc.application.id)


@role_required(UserRole.ADMIN)
def admin_portal_dashboard(request):
    students_count = UserProfile.objects.filter(role=UserRole.STUDENT).count()
    pending_reg = AllowanceApplication.objects.filter(status=ApplicationStatus.REGISTRAR_REVIEW).count()
    pending_acc = AllowanceApplication.objects.filter(status=ApplicationStatus.ACCOUNTS_REVIEW).count()
    pending_dp = AllowanceApplication.objects.filter(status=ApplicationStatus.DEPUTY_PRINCIPAL_REVIEW).count()
    return render(request, "ecams/admin_dashboard.html", {
        "students_count": students_count, "pending_reg": pending_reg,
        "pending_acc": pending_acc, "pending_dp": pending_dp,
    })

@role_required(UserRole.ADMIN)
def admin_student_roster(request):
    query = (request.GET.get("q") or "").strip()
    students = UserProfile.objects.filter(role=UserRole.STUDENT).select_related("user")
    
    if query:
        students = students.filter(
            Q(reg_number__icontains=query) | 
            Q(user__first_name__icontains=query) | 
            Q(course__icontains=query)
        )

    if request.GET.get('export') == 'csv':
        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="uict_student_roster.csv"'
        
        writer = csv.writer(response)
        writer.writerow(['Reg Number', 'Full Name', 'Course', 'Email', 'Phone Number'])
        
        for student in students:
            writer.writerow([
                student.reg_number,
                student.user.get_full_name() or student.user.username,
                student.course or "",
                student.user.email or "",
                student.phone_number or ""
            ])
            
        return response

    return render(request, "ecams/admin_student_roster.html", {"students": students, "query": query})

@role_required(UserRole.ADMIN)
def admin_student_search_api(request):
    query = (request.GET.get("q") or "").strip()
    students = UserProfile.objects.filter(role=UserRole.STUDENT).select_related("user")
    
    if query:
        students = students.filter(
            Q(reg_number__icontains=query) | 
            Q(user__first_name__icontains=query) | 
            Q(user__last_name__icontains=query) |
            Q(course__icontains=query) |
            Q(user__email__icontains=query)
        )
        
    html = render_to_string("ecams/_admin_student_rows.html", {"students": students})
    return JsonResponse({"html": html, "count": students.count()})

@role_required(UserRole.ADMIN)
def admin_staff_management(request):
    if request.method == "POST":
        first_name = request.POST.get("first_name")
        last_name = request.POST.get("last_name")
        username = request.POST.get("username")
        role = request.POST.get("role")
        
        if User.objects.filter(username=username).exists():
            messages.error(request, "Username already exists.")
        else:
            user = User.objects.create_user(username=username, password="password123", first_name=first_name, last_name=last_name)
            user.profile.role = role
            user.profile.save()
            messages.success(request, f"Staff account {username} created with default password 'password123'.")
            return redirect("admin_staff_management")
            
    staff_members = UserProfile.objects.exclude(role=UserRole.STUDENT).select_related("user")
    return render(request, "ecams/admin_staff.html", {"staff_members": staff_members})

@role_required(UserRole.ADMIN)
def admin_bulk_upload(request):
    if request.method == "POST" and request.FILES.get("csv_file"):
        csv_file = request.FILES["csv_file"]
        if not csv_file.name.endswith('.csv'):
            messages.error(request, "Please upload a valid .csv file.")
            return redirect("admin_bulk_upload")
            
        file_data = csv_file.read().decode("utf-8")
        lines = file_data.splitlines()
        
        success_count, error_count = 0, 0
        errors = []
        
        with transaction.atomic():
            for line in lines:
                if not line.strip(): 
                    continue
                try:
                    fields = line.split(",")
                    if len(fields) < 4:
                        error_count += 1
                        errors.append(f"Row error: Missing columns in line: {line}")
                        continue
                        
                    reg_number = fields[0].strip()
                    full_name = fields[1].strip()
                    course = fields[2].strip()
                    email = fields[3].strip()
                    phone_number = fields[4].strip() if len(fields) > 4 else ""
                    
                    existing_profile = UserProfile.objects.filter(reg_number__iexact=reg_number).first()
                    if existing_profile:
                        error_count += 1
                        existing_name = existing_profile.user.get_full_name() or existing_profile.user.username
                        existing_email = existing_profile.user.email or "No email"
                        errors.append(f"SKIPPED: {reg_number} already exists. (Name: {existing_name}, Email: {existing_email})")
                        continue
                        
                    user = User.objects.create_user(username=reg_number, email=email, password="password123")
                    user.first_name = full_name
                    user.save()
                    
                    user.profile.role = UserRole.STUDENT
                    user.profile.reg_number = reg_number
                    user.profile.course = course
                    user.profile.phone_number = phone_number
                    user.profile.save()
                    success_count += 1
                except Exception as e:
                    error_count += 1
                    errors.append(f"Error on {reg_number}: {str(e)}")
                    
        if success_count > 0:
            messages.success(request, f"Upload complete: {success_count} students created successfully.")
        
        if error_count > 0:
            display_errors = errors[:3]
            remaining = error_count - len(display_errors)
            
            summary = f"<strong>{error_count} rows were skipped.</strong> Here are a few reasons:<br>"
            summary += "<ul style='margin-top: 5px; margin-bottom: 0; padding-left: 20px;'>"
            for err in display_errors:
                summary += f"<li>{err}</li>"
            if remaining > 0:
                summary += f"<li>...and {remaining} more similar errors.</li>"
            summary += "</ul>"
            
            messages.error(request, mark_safe(summary))
                
        return redirect("admin_bulk_upload")
        
    return render(request, "ecams/admin_bulk_upload.html")


@login_required
def download_verification_slip(request, application_id):
    application = get_object_or_404(AllowanceApplication, pk=application_id)
    role = getattr(getattr(request.user, "profile", None), "role", None)
    is_owner = application.student_id == request.user.id
    is_staff = role in {UserRole.REGISTRAR, UserRole.ACCOUNTS, UserRole.DEPUTY_PRINCIPAL, UserRole.ADMIN}
    
    if not (is_owner or is_staff):
        raise PermissionDenied("You cannot access this verification slip.")
    if application.status not in [ApplicationStatus.APPROVED, ApplicationStatus.PAID] or not application.unique_slip_code:
        raise Http404("Verification slip is only available after final approval.")

    return render(request, "ecams/verification_slip.html", {"application": application})

@login_required
def protected_document_view(request, doc_id):
    doc = get_object_or_404(ApplicationDocument.objects.select_related("application"), pk=doc_id)
    role = getattr(getattr(request.user, "profile", None), "role", None)
    is_owner = doc.application.student_id == request.user.id
    is_staff = role in {UserRole.REGISTRAR, UserRole.ACCOUNTS, UserRole.DEPUTY_PRINCIPAL, UserRole.ADMIN}
    
    if not (is_owner or is_staff):
        raise PermissionDenied("You do not have permission to view this document.")

    try:
        return FileResponse(doc.file.open("rb"), as_attachment=False)
    except FileNotFoundError:
        raise Http404("File not found on server.")

@role_required(UserRole.ADMIN)
def admin_edit_student(request, student_id):
    profile = get_object_or_404(UserProfile, id=student_id, role=UserRole.STUDENT)
    user = profile.user

    latest_application = user.allowance_applications.order_by('-created_at').first()

    if request.method == "POST":
        full_name = request.POST.get("full_name", "").strip()
        reg_number = request.POST.get("reg_number", "").strip().upper()
        course = request.POST.get("course", "").strip()
        email = request.POST.get("email", "").strip()
        phone = request.POST.get("phone", "").strip()

        if reg_number != profile.reg_number and UserProfile.objects.filter(reg_number=reg_number).exists():
            messages.error(request, f"Registration Number '{reg_number}' is already in use by another student.")
            return render(request, "ecams/admin_edit_student.html", {"student": profile})

        user.email = email
        name_parts = full_name.split(" ", 1)
        user.first_name = name_parts[0]
        user.last_name = name_parts[1] if len(name_parts) > 1 else ""
        
        profile.reg_number = reg_number
        profile.course = course
        profile.phone_number = phone

        try:
            user.save()
            profile.save()
            messages.success(request, f"Record for {full_name} updated successfully.")
            return redirect("admin_student_roster")
        except Exception as e:
            messages.error(request, f"Error updating record: {str(e)}")

    return render(request, "ecams/admin_edit_student.html", {"student": profile, "application": latest_application})

@role_required(UserRole.ADMIN)
def admin_reset_application(request, application_id):
    if request.method != "POST":
        return redirect("portal_home")

    app = get_object_or_404(AllowanceApplication, pk=application_id)
    
    if app.status == ApplicationStatus.DRAFT:
        messages.error(request, "This application is already in Draft mode.")
        return redirect("portal_home")

    app.status = ApplicationStatus.DRAFT
    app.current_step = 1
    app.returned_from_status = None
    app.submitted_at = None
    app.save()

    WorkflowActionLog.objects.create(
        application=app,
        actor=request.user,
        actor_role=UserRole.ADMIN,
        action="ADMIN_RESET",
        from_status=ApplicationStatus.REJECTED,
        to_status=ApplicationStatus.DRAFT,
        comment="Admin manually reset application to Draft for corrections."
    )

    messages.success(request, f"Application for {app.reg_number_on_form} has been reset to Draft. The student can now edit and resubmit.")
    return redirect("portal_home")

@role_required(UserRole.ADMIN)
def admin_semester_management(request):
    semesters = SemesterConfig.objects.all().order_by('-created_at')
    
    if request.method == "POST":
        name = request.POST.get("name")
        current_fee = request.POST.get("current_functional_fee")
        previous_fee = request.POST.get("previous_functional_fee")
        max_allowance = request.POST.get("max_allowance")
        doc1 = request.POST.get("extra_doc_1_label")
        doc2 = request.POST.get("extra_doc_2_label", "")
        deadline = request.POST.get("application_deadline")
        
        try:
            SemesterConfig.objects.create(
                name=name,
                current_functional_fee=current_fee,
                previous_functional_fee=previous_fee,
                max_allowance=max_allowance,
                extra_doc_1_label=doc1,
                extra_doc_2_label=doc2,
                application_deadline=deadline,
                is_active=False
            )
            messages.success(request, f"Semester '{name}' created successfully.")
            return redirect("admin_semester_management")
        except Exception as e:
            messages.error(request, f"Error creating semester: {str(e)}")

    return render(request, "ecams/admin_semesters.html", {"semesters": semesters})

@role_required(UserRole.ADMIN)
def admin_toggle_semester(request, semester_id):
    if request.method == "POST":
        semester = get_object_or_404(SemesterConfig, pk=semester_id)
        semester.is_active = not semester.is_active
        semester.save() # The model's save method will automatically deactivate others
        
        status = "activated" if semester.is_active else "deactivated"
        messages.success(request, f"Semester '{semester.name}' has been {status}.")
    return redirect("admin_semester_management")

@role_required(UserRole.ADMIN)
def admin_global_applications(request):
    query = (request.GET.get("q") or "").strip()
    # Fetch ALL applications, ordered by the most recently updated
    applications = AllowanceApplication.objects.all().select_related("student", "student__profile", "semester").order_by("-updated_at")
    
    if query:
        applications = applications.filter(
            Q(reg_number_on_form__icontains=query) |
            Q(full_name_on_form__icontains=query) |
            Q(student__profile__course__icontains=query)
        )
        
    return render(request, "ecams/admin_global_apps.html", {"applications": applications, "query": query})

@role_required(UserRole.ADMIN)
def admin_add_single_student(request):
    if request.method == "POST":
        full_name = request.POST.get("full_name", "").strip()
        reg_number = request.POST.get("reg_number", "").strip().upper()
        course = request.POST.get("course", "").strip()
        email = request.POST.get("email", "").strip()
        phone = request.POST.get("phone", "").strip()

        if not reg_number or not full_name:
            messages.error(request, "Full Name and Registration Number are required.")
            return render(request, "ecams/admin_add_student.html")

        # Check if student already exists
        if UserProfile.objects.filter(reg_number__iexact=reg_number).exists():
            messages.error(request, f"Student with Reg Number '{reg_number}' already exists.")
            return render(request, "ecams/admin_add_student.html")

        try:
            with transaction.atomic():
                # Create User
                user = User.objects.create_user(username=reg_number, email=email, password="password123")
                name_parts = full_name.split(" ", 1)
                user.first_name = name_parts[0]
                user.last_name = name_parts[1] if len(name_parts) > 1 else ""
                user.save()

                # Create Profile
                user.profile.role = UserRole.STUDENT
                user.profile.reg_number = reg_number
                user.profile.course = course
                user.profile.phone_number = phone
                user.profile.save()

            messages.success(request, f"Student '{full_name}' has been added to the system. They can now log in with their Registration Number to complete their profile.")
        except Exception as e:
            messages.error(request, f"Error creating student: {str(e)}")

    return render(request, "ecams/admin_add_student.html")