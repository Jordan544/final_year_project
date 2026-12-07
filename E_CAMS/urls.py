from django.urls import path
from django.contrib.auth import views as auth_views
from . import views

urlpatterns = [
    path("", views.portal_landing, name="landing"),
    path("accounts/student-login/", views.StudentLoginView.as_view(), name="student_login"),
    path("accounts/staff-login/", views.StaffLoginView.as_view(), name="staff_login"),
    path("accounts/force-password-change/", views.force_password_change, name="force_password_change"),
    path("accounts/signup/", views.StudentSignUpView.as_view(), name="signup"),
    path("accounts/logout/", auth_views.LogoutView.as_view(next_page="landing"), name="logout"),

    path("dashboard/", views.portal_home, name="portal_home"),
    path("student/", views.student_dashboard, name="student_dashboard"),
    path("student/apply/", views.edit_application, name="edit_application"),

    path("registrar/", views.registrar_dashboard, name="registrar_dashboard"),
    path("accounts/", views.accounts_dashboard, name="accounts_dashboard"),
    path("accounts/payout/", views.accounts_payout_queue, name="accounts_payout_queue"),
    path("deputy-principal/", views.deputy_principal_dashboard, name="deputy_principal_dashboard"),

    # Custom Admin Portal
    path("manage/", views.admin_portal_dashboard, name="admin_portal_dashboard"),
    path("manage/students/", views.admin_student_roster, name="admin_student_roster"),
    path("manage/students/search/api/", views.admin_student_search_api, name="admin_student_search_api"),
    path("manage/students/import/", views.admin_bulk_upload, name="admin_bulk_upload"),
    path("manage/staff/", views.admin_staff_management, name="admin_staff_management"),

    # Staff Review API & Actions
    path("staff/search/api/", views.staff_search_api, name="staff_search_api"),
    path("application/<int:application_id>/review/", views.review_application_detail, name="review_application_detail"),
    path("application/<int:application_id>/action/", views.review_application, name="review_application_action"),
    path("document/<int:doc_id>/verify/", views.toggle_document_verification, name="toggle_document_verification"),

    # Document & Slip Access
    path("application/<int:application_id>/slip/", views.download_verification_slip, name="download_verification_slip"),
    path("document/<int:doc_id>/", views.protected_document_view, name="protected_document_view"),

    #these are for editing student records and stuff
    path("manage/students/", views.admin_student_roster, name="admin_student_roster"),
    path("manage/students/<int:student_id>/edit/", views.admin_edit_student, name="admin_edit_student"),

    path("application/<int:application_id>/reset/", views.admin_reset_application, name="admin_reset_application"),
    
    path("manage/semesters/", views.admin_semester_management, name="admin_semester_management"),
    path("manage/semesters/<int:semester_id>/toggle/", views.admin_toggle_semester, name="admin_toggle_semester"),
    path("manage/applications/", views.admin_global_applications, name="admin_global_applications"),

    path("manage/students/add/", views.admin_add_single_student, name="admin_add_single_student"),
]