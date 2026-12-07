# UICT ECAMS (E-Consent & Allowance Management System)

A comprehensive, secure, and AI-assisted web application designed for the Uganda Institute of Information and Communications Technology (UICT) to digitize the student Living-Out Allowance workflow.

## 🚀 Key Features

- **Multi-Step Student Portal:** A 6-step wizard for students to apply for allowances, calculate fee deductions, upload required documents, and track their application status in real-time.
- **Role-Based Workflow Engine:** A sequential verification process involving the Academic Registrar, Accounts Office, and the Deputy Principal.
- **Custom Admin Portal:** Built-in administrative dashboard for bulk student import (CSV), manual student creation, semester management, and global application tracking.
- **Automated Notifications:** HTML email notifications sent automatically via Brevo whenever staff take action on a student's application.
- **AI Assistant (Dev-iQ):** An integrated Gemini-powered AI that answers student FAQs and checks live application statuses securely.
- **Document Verification:** Staff can preview and mark specific documents as "Verified" or "Not Verified".
- **Payment Disbursement:** Accounts office can mark approved students as "Paid" and record the Mobile Money/Bank transaction ID.

## 🛠️ Tech Stack

- **Backend:** Python 3.12, Django 6.1
- **Database:** PostgreSQL 19
- **Frontend:** HTML5, CSS3 (Vanilla), JavaScript (Vanilla)
- **Email:** Brevo (SMTP)
- **AI:** Google Gemini (google-genai SDK)

## 💻 Setup Instructions (Local Development)

1. **Clone the repository:**
   ```bash
   git clone https://github.com/Jordan544/final_year_project.git
   cd E-CAMS