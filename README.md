# UICT ECAMS (E-Consent & Allowance Management System)

A comprehensive, secure, and AI-assisted web application designed for the Uganda Institute of Information and Communications Technology (UICT) to digitize the student Living-Out Allowance workflow.

The system replaces the manual, paper-based process with a 6-step digital wizard, multi-office verification, automated email notifications, and an integrated AI assistant (Dev-iQ).

---

## Table of Contents
1. [How the System Works (The Journey)](#how-the-system-works-the-journey)
2. [Key Features](#key-features)
3. [Tech Stack](#tech-stack)
4. [Setup Instructions](#setup-instructions-run-locally)
5. [Important URLs](#important-urls)
6. [Security Measures](#security-measures)
7. [Project Structure](#project-structure)
8. [Running Tests](#running-tests)
9. [Author](#author)

---

## How the System Works (The Journey)

The ECAMS workflow involves five distinct user roles. Here is the step-by-step journey of an application:

1. **The Admin (Setup):** Logs in to create a new SemesterConfig, set application deadlines, and add students (manually or via CSV).
2. **The Student (Application):** Logs in and completes a 6-step e-consent form. This includes entering personal details, calculating fee deductions, uploading required documents (ID, Passport Photo, Fee Ledger, etc.), and digitally signing a declaration. Once submitted, the application moves to the Registrar.
3. **The Academic Registrar (Verification):** Reviews the student's identity and previous results. They can mark specific documents as "Verified" or "Not Verified". If everything is correct, they approve it, and it moves to Accounts.
4. **The Accounts Office (Financial Check):** Verifies the functional fee ledger. They compare the fee the student claims to have paid against the university's records. If accurate, they approve it, and it moves to the Deputy Principal.
5. **The Deputy Principal (Final Approval):** Reviews the entire application. If satisfied, they give final approval. The system automatically generates a unique Verification Slip Code (e.g., `ECAMS-2026-0003-F847D5`).
6. **The Payout:** The student logs in, downloads or prints their Verification Slip, and takes it to the Deputy Principal's office for physical ID verification and fund disbursement.

---

## Key Features

- **Multi-Step Student Wizard:** A 6-step form that prevents data loss and user fatigue.
- **Auto-Save and State Tracking:** The system remembers exactly which step the student is on. If they lose internet, they can resume exactly where they left off.
- **Automated Email Notifications:** HTML emails are sent to students at every stage of the workflow using Brevo.
- **AI Assistant (Dev-iQ):** Integrated Google Gemini AI that answers student FAQs and can securely check live application statuses.
- **Document Verification:** Staff can preview and mark specific documents as "Verified" or "Not Verified".
- **Payment Disbursement:** The Accounts office can mark approved students as "Paid" and record the Mobile Money or Bank transaction ID.
- **Secure Document Handling:** Uploaded documents are streamed securely through Django views, not served from a public folder.
- **Role-Based Access Control:** Students cannot access staff dashboards, and staff cannot view other students' data.
- **Custom Admin Portal:** A built-in administrative dashboard (`/manage/`) for bulk student imports (CSV), manual student creation, semester management, and global application tracking.

---

## Tech Stack

- **Backend:** Python 3.12, Django 6.1
- **Database:** PostgreSQL 19 (Production)
- **Frontend:** HTML5, CSS3 (Vanilla), JavaScript (Vanilla)
- **Email:** Brevo (SMTP)
- **AI:** Google Gemini (`google-genai` SDK)
- **Static Files:** WhiteNoise

---

## Setup Instructions (Run Locally)

You do not need to be a database expert to run this. Follow these steps:

### 1. Prerequisites
- Install Python (3.10+)
- Install PostgreSQL (Make sure you remember the password you set for the `postgres` user during installation).

### 2. Create the Database
1. Open pgAdmin 4 (installed with PostgreSQL).
2. Right-click on **Databases** -> **Create** -> **Database...**
3. Name it `ecams_db` and click **Save**.

### 3. Clone and Install
```bash
git clone https://github.com/Jordan544/final_year_project.git
cd final_year_project
python -m venv .venv

# Activate the environment
# Windows:
.venv\Scripts\activate
# Mac/Linux:
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt