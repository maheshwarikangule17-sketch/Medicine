# Project Report: Smart Medicine Safety & Information System

**Project Title:** Smart Medicine Safety & Information System  
**Tagline:** Scan • Check • Stay Safe  
**Category:** Educational Healthcare Informatics Web Application  
**Technology Stack:** Python, Flask, SQLite, OpenCV, Tesseract OCR (`pytesseract`), Chart.js, HTML5, CSS3, JavaScript, Browser Speech Synthesis API  

---

## Abstract

Medication safety depends heavily on accurate label reading, awareness of expiry dates, understanding active ingredients and precautions, and avoiding dangerous drug-drug combinations. Patients and caregivers frequently misread small packaging print, lose track of expiry dates across household medicines, or lack convenient access to verified reference warnings.

The **Smart Medicine Safety & Information System** is an educational full-stack web application built with **Python Flask** and **SQLite** to help users organize personal medicine records, extract visible packaging text using **OpenCV** and **Tesseract OCR**, monitor expiry timelines against the live system date, check verified drug-drug interactions, manage doctor-prescribed medicine reminders, and listen to safety summaries through the browser **Speech Synthesis API**.

To ensure strict safety and integrity, the system does **not** diagnose diseases, recommend treatments, prescribe dosages, or fabricate medical data. Uncertain OCR fields are never guessed, missing reference entries prompt consultation with a qualified healthcare professional, and a separate, session-isolated **Administrator Portal** enables authorized administrators to maintain the verified reference datasets securely.

---

## 1. Introduction

### 1.1 Background
Household medicine cabinets often contain multiple over-the-counter (OTC) and prescription items whose labels fade, whose expiry dates are printed in tiny fonts, or whose brand names obscure underlying active ingredients (e.g., *Advil* containing *Ibuprofen*, or *Tylenol* containing *Paracetamol/Acetaminophen*). Errors in checking expiry dates or combining incompatible drugs can pose serious health risks.

### 1.2 Problem Statement
1. Printed batch numbers and expiry dates on blister packs and cartons are small and difficult to track manually.
2. Users often confuse brand names with generic ingredients when checking for potential drug interactions.
3. Unverified online sources or automated guesswork can mislead users if uncertainty is not explicitly communicated.
4. Personal medicine histories and reminders require user-isolated storage and secure authentication.

### 1.3 Objectives
- Build a responsive, healthcare-themed web application with a clean **User Portal** and a separate, restricted **Administrator Portal**.
- Implement secure user registration, login, session management, CSRF protection, and salted password hashing (`werkzeug.security`).
- Preprocess packaging images with **OpenCV** and extract printed text via **Tesseract OCR (`pytesseract`)** into editable fields for manual verification.
- Provide a verified local SQLite reference database for medicine details and drug-drug interactions, with explicit fallback messages when verified data is unavailable.
- Calculate medicine expiry status dynamically from the backend's current date (`Expired`, `Expiring Soon`, `Not Expired`, `Expiry Date Not Available`).
- Support user-entered medicine reminders with live in-app notifications while the browser application is open.
- Provide accessible audio playback of medicine details, warnings, expiry status, and interaction alerts using the Browser Speech Synthesis API.

### 1.4 Scope and Limitations
- **Educational Scope Only:** Designed as an educational college project and safety reference tool—not a medical diagnosis or clinical decision system.
- **No Prescribing or Disease Prediction:** The application never diagnoses conditions, checks symptoms, recommends medicines, or prescribes dosages.
- **OCR Accuracy:** Packaging curvature, glare, and print quality affect OCR accuracy; therefore, users must review and confirm extracted text against the physical package. Automatic OCR extraction requires the Tesseract OCR engine installed on the host operating system.
- **Browser Reminders:** In-app reminder alerts poll `/api/reminders/due` while the application is open in the browser; background push notifications when the browser is closed are not claimed.

---

## 2. System Requirements & Technology Stack

### 2.1 Software & Runtime Requirements
- **Operating System:** Windows 10/11, Linux, or macOS
- **Python Version:** Python 3.10+ (tested on Python 3.14.7)
- **External Engine (for OCR):** Tesseract OCR (`tesseract.exe` / `tesseract` binary)
- **Web Browser:** Modern browser supporting HTML5, CSS3, ES6 JavaScript, and Web Speech API (`speechSynthesis`)

### 2.2 Python Dependencies (`requirements.txt`)
| Package | Purpose | Verified Version |
| :--- | :--- | :--- |
| `Flask` | Web framework, routing, Jinja2 templates, sessions | `3.1.3` |
| `Werkzeug` | Password hashing (`scrypt`), secure filename utilities | `3.1.8` |
| `opencv-python` | Image resizing, grayscale, denoising, CLAHE, thresholding | `5.1.0.95` |
| `pytesseract` | Python wrapper for Tesseract OCR | `0.3.13` |
| `Pillow` | Image format verification (`Image.verify()`) | `12.3.0` |
| `numpy` | Matrix operations supporting OpenCV | `2.5.2` |

### 2.3 Frontend Technologies
- **HTML5 & CSS3** (`static/css/style.css`): Responsive healthcare layout (Navy Blue `#0f2942`, White `#ffffff`, Teal `#0d9488`), desktop sidebar navigation, mobile navigation drawer, accessible tables, and modal dialogs.
- **JavaScript** (`static/js/script.js`): Mobile drawer toggle, dismissible alerts, camera capture (`navigator.mediaDevices.getUserMedia`), live in-app reminder polling, and Web Speech Synthesis controls.
- **Chart.js (v4.4.3 CDN):** Doughnut visualization of expiry status distribution on User and Admin dashboards.

---

## 3. System Architecture & Security Design

### 3.1 Project Folder Structure
```text
Smart medicine safety&info sys/
├── app.py                     # Main Flask application, routes, auth & CSRF
├── database.py                # SQLite schema initialization & seed data
├── helpers.py                 # Expiry calculator, interaction resolver, validators
├── ocr_utils.py               # OpenCV preprocessing & Tesseract OCR parser
├── requirements.txt           # Python package requirements
├── README.md                  # Setup & execution instructions
├── PROJECT_REPORT.md          # Project documentation report
├── .gitignore                 # Excludes database/, uploads/, __pycache__/
├── database/
│   ├── medicine.db            # SQLite database
│   └── .secret_key            # Locally generated Flask session key
├── uploads/                   # Validated user-uploaded packaging images
├── templates/
│   ├── base.html              # User Portal shared shell
│   ├── login.html             # Default root (/) & /login user sign-in
│   ├── register.html          # User account registration
│   ├── dashboard.html         # User dashboard with live DB metrics & Chart.js
│   ├── scanner.html           # OpenCV + OCR scanner & camera capture
│   ├── medicine_info.html     # Verified medicine search & details
│   ├── expiry_checker.html    # Expiry tracking & status filtering
│   ├── interaction_checker.html # Drug-drug interaction lookup
│   ├── reminders.html         # User-entered reminders & due alerts
│   ├── voice_assistant.html   # Browser Speech Synthesis reader
│   ├── history.html           # Personal medicine history search
│   ├── history_detail.html    # Individual record view/edit/scan preview
│   ├── profile.html           # User profile & password management
│   ├── error.html             # Friendly 404/500 error view
│   └── admin/
│       ├── base.html          # Restricted Administrator Portal shell
│       ├── login.html         # Separate Admin Login (/admin/login)
│       ├── dashboard.html     # System administration overview
│       ├── medicines.html     # Verified medicine catalog CRUD
│       ├── interactions.html  # Verified drug interaction CRUD
│       ├── users.html         # Registered user overview
│       └── settings.html      # Admin profile & password rotation
└── static/
    ├── css/style.css
    ├── js/script.js
    └── images/logo.svg
```

### 3.2 Security & Privacy Architecture
1. **Password Hashing:** All user and administrator passwords are hashed with `werkzeug.security.generate_password_hash()` (salted `scrypt`) and verified via `check_password_hash()`. Plain-text passwords are never stored in the database or hardcoded in public source files.
2. **Session Isolation:** Normal user authentication uses `session["user_id"]`, while Administrator Portal authentication uses separate `session["admin_id"]` keys. Signing into one clears the other, and `@admin_required` verifies `admin_id` against the `admins` table on every request.
3. **CSRF Protection:** A per-session random CSRF token (`session["_csrf_token"]`) is validated using `secrets.compare_digest()` on every state-changing `POST` route.
4. **Parameterized SQL Queries:** All SQLite queries use `?` placeholders to prevent SQL injection, with `PRAGMA foreign_keys = ON`.
5. **Upload & Data Isolation:** Uploaded images are restricted to `.png`, `.jpg`, `.jpeg`, `.webp` up to `5 MB`, renamed with a UUID prefix via `secure_filename()`, verified with `PIL.Image.verify()`, and served through `/uploads/<filename>` only to the owning user. All personal scan and reminder queries filter by `AND user_id = ?`.
6. **Secret Management:** Flask's `SECRET_KEY` is loaded from `FLASK_SECRET_KEY` or generated locally in `database/.secret_key`. Initial admin password generation uses `ADMIN_INITIAL_PASSWORD` or `secrets.token_urlsafe(12)` and is never displayed on the website.

---

## 4. Database Design (SQLite)

The SQLite database (`database/medicine.db`) consists of six tables:

### 4.1 `users`
Stores normal user accounts.
- `id` (`INTEGER`, Primary Key, Autoincrement)
- `full_name` (`TEXT`, Not Null)
- `email` (`TEXT`, Unique, Not Null)
- `password_hash` (`TEXT`, Not Null)
- `phone` (`TEXT`)
- `emergency_contact` (`TEXT`)
- `created_at` (`TIMESTAMP`)

### 4.2 `admins`
Stores isolated administrator credentials.
- `id` (`INTEGER`, Primary Key, Autoincrement)
- `full_name` (`TEXT`, Not Null)
- `email` (`TEXT`, Unique, Not Null — seeded as `admin@smartmedicine.com`)
- `password_hash` (`TEXT`, Not Null)
- `created_at` (`TIMESTAMP`)
- `updated_at` (`TIMESTAMP`)

### 4.3 `medicines`
Verified educational medicine reference dataset (12 pre-seeded entries citing FDA DailyMed, MedlinePlus, and NHS Monographs, extensible by the administrator).
- `id` (`INTEGER`, Primary Key, Autoincrement)
- `brand_name` (`TEXT`, Not Null)
- `generic_name` (`TEXT`, Not Null)
- `active_ingredients` (`TEXT`, Not Null)
- `strength` (`TEXT`, Not Null)
- `dosage_form` (`TEXT`, Not Null)
- `manufacturer` (`TEXT`)
- `uses` (`TEXT`, Not Null)
- `warnings` (`TEXT`, Not Null)
- `storage_instructions` (`TEXT`, Not Null)
- `source_reference` (`TEXT`, Not Null)
- `is_sample` (`INTEGER`, Not Null)
- `created_at` (`TIMESTAMP`)

### 4.4 `medicine_scans`
Stores user-specific scanned and manually saved medicines.
- `id` (`INTEGER`, Primary Key, Autoincrement)
- `user_id` (`INTEGER`, Foreign Key → `users.id` `ON DELETE CASCADE`)
- `medicine_name` (`TEXT`, Not Null)
- `generic_name`, `manufacturer`, `batch_number` (`TEXT`)
- `manufacturing_date`, `expiry_date` (`TEXT`, normalized `YYYY-MM-DD` when available)
- `raw_ocr_text`, `ocr_confidence_note`, `image_filename`, `notes` (`TEXT`)
- `scan_date`, `updated_at` (`TIMESTAMP`)

### 4.5 `medicine_interactions`
Verified drug-drug interaction dataset (14 pre-seeded pairs with severity and source citations).
- `id` (`INTEGER`, Primary Key, Autoincrement)
- `medicine_a` (`TEXT`, Not Null)
- `medicine_b` (`TEXT`, Not Null)
- `severity` (`TEXT`, Not Null — `Major`, `Moderate`, or `Minor`)
- `explanation` (`TEXT`, Not Null)
- `source` (`TEXT`, Not Null)

### 4.6 `medicine_reminders`
Stores personal medication reminders entered by users from their doctor/pharmacist instructions.
- `id` (`INTEGER`, Primary Key, Autoincrement)
- `user_id` (`INTEGER`, Foreign Key → `users.id` `ON DELETE CASCADE`)
- `medicine_name` (`TEXT`, Not Null)
- `reminder_date` (`TEXT`, `YYYY-MM-DD`)
- `reminder_time` (`TEXT`, `HH:MM`)
- `frequency` (`TEXT`, Default `'Once'`)
- `instructions` (`TEXT`, Not Null)
- `status` (`TEXT`, `'Pending'` or `'Completed'`)
- `created_at`, `updated_at` (`TIMESTAMP`)

---

## 5. Module Implementation Details

### 5.1 User Authentication & Profile Management
- **Default Entry (`/` and `/login`):** Displays the User Sign In page directly on port `5000`.
- **Registration (`/register`):** Validates full name, email format, password length (≥ 6 characters), password confirmation, and duplicate-email prevention.
- **Profile (`/profile`):** Allows users to update contact details and rotate their password after verifying their current password.

### 5.2 Dynamic User Dashboard (`/dashboard`)
Queries SQLite live for the logged-in user to display:
- Total Medicines Saved, Total Medicine Scans, Expired Medicines, Expiring Soon (≤ 30 days), and Active Reminders.
- Chart.js doughnut chart of expiry categories.
- Seven quick-access cards linking to all core user modules, plus recent scans and upcoming reminders.

### 5.3 Medicine Scanner with OpenCV & Tesseract OCR (`/scanner`)
1. Accepts file upload or live camera capture (via HTML5 `getUserMedia` + canvas-to-`File` transfer).
2. `preprocess_image_opencv()` upscales small images below 1000 px width, converts to grayscale, applies bilateral denoising (`cv2.bilateralFilter`), enhances contrast via CLAHE (`cv2.createCLAHE`), and generates Otsu and adaptive threshold variants.
3. `extract_medicine_details()` locates Tesseract OCR and extracts raw text (`--oem 3 --psm 6`).
4. `parse_ocr_fields()` cautiously extracts `batch_number`, `manufacturing_date`, `expiry_date`, `manufacturer`, and known `medicine_name` matches without guessing missing fields.
5. Extracted values populate editable inputs so the user can review and correct mistakes before saving to `medicine_scans`.

### 5.4 Verified Medicine Information (`/medicine-info`)
Searches `medicines` across `brand_name`, `generic_name`, and `active_ingredients`. When no verified entry exists, it displays:  
*"Verified information is not available for this medicine. Please consult a qualified pharmacist or healthcare professional."*

### 5.5 Medicine Expiry Checker (`/expiry-checker`)
Computes exact day differences against `date.today()`:
- **Expired:** `expiry_date < today`
- **Expiring Soon:** `0 <= (expiry_date - today) <= 30`
- **Not Expired:** `(expiry_date - today) > 30`
- **Expiry Date Not Available:** empty or invalid date (never assumed safe).

### 5.6 Drug Interaction Checker (`/interaction-checker`)
Normalizes user inputs through `resolve_medicine_terms()` (mapping brand names such as *Advil* or *Tylenol* to generic/active terms and aliasing *Acetaminophen* / *Paracetamol*) and checks bidirectional pairs `(A, B)` and `(B, A)` in `medicine_interactions`. If no verified interaction is found, it displays:  
*"No verified interaction information was found in the available database. This does not guarantee that the combination is safe. Please consult a doctor or pharmacist."*

### 5.7 Medicine Reminders (`/reminders`)
Lets users create, edit, complete/reopen, and delete reminders strictly based on instructions provided by their healthcare professional. While the app is open, `script.js` polls `/api/reminders/due` every 30 seconds to show in-app reminder toast alerts.

### 5.8 Voice Assistant (`/voice-assistant`)
Uses `window.speechSynthesis` with Play, Pause/Resume, Stop, voice selector, and speed (`0.7x–1.4x`) controls to read medicine details, safety warnings, expiry statuses, and interaction alerts aloud.

### 5.9 Personal Medicine History (`/history`, `/history/<id>`)
Provides search across name, generic name, batch number, manufacturer, and notes, plus full detail inspection (scan image preview, OCR log, edit form, and delete with automatic orphan-image cleanup).

### 5.10 Separate Administrator Portal (`/admin/*`)
- Restricted login at `/admin/login` with completely isolated session authentication.
- **Admin Dashboard (`/admin/dashboard`):** Live counts of registered users, verified medicines, verified interactions, user scans, expired scans, and Chart.js safety overview.
- **Catalog & Interaction Management (`/admin/medicines`, `/admin/interactions`):** Full create, search, edit, and delete workflows for verified reference datasets.
- **User Oversight (`/admin/users`):** Searchable table of registered users and scan/reminder counts (no password hashes exposed).
- **Admin Security (`/admin/settings`):** Profile update and secure password rotation (minimum 8 characters, verifies current password, deletes temporary bootstrap file).

---

## 6. Implemented Route Summary

| Route | Methods | Access | Purpose |
| :--- | :--- | :--- | :--- |
| `/`, `/login` | `GET, POST` | Public | User sign-in page (default root URL) |
| `/register` | `GET, POST` | Public | User registration |
| `/logout` | `GET, POST` | User | User sign-out |
| `/dashboard` | `GET` | User | Live user statistics & quick-access hub |
| `/scanner` | `GET, POST` | User | Image upload/camera, OpenCV+OCR scan & save |
| `/uploads/<filename>` | `GET` | Owner User | Serves user's own uploaded scan image |
| `/medicine-info` | `GET` | User | Verified medicine search & monograph view |
| `/expiry-checker` | `GET, POST` | User | Add & filter expiry records |
| `/expiry-checker/<id>/update`, `.../delete` | `POST` | Owner User | Update or delete expiry record |
| `/interaction-checker` | `GET, POST` | User | Pairwise verified drug interaction check |
| `/reminders` | `GET, POST` | User | Create & list reminders |
| `/reminders/<id>/edit`, `.../toggle`, `.../delete` | `POST` | Owner User | Edit, complete/reopen, or delete reminder |
| `/api/reminders/due` | `GET` | User | JSON feed for in-app reminder notifications |
| `/voice-assistant` | `GET` | User | Web Speech Synthesis reader |
| `/history`, `/history/<id>` | `GET` | Owner User | Search & view personal medicine history |
| `/history/<id>/edit`, `.../delete` | `POST` | Owner User | Update or delete personal record |
| `/profile`, `/profile/update`, `/profile/password` | `GET, POST` | User | User profile & password management |
| `/admin`, `/admin/login`, `/admin/logout` | `GET, POST` | Public / Admin | Separate administrator authentication |
| `/admin/dashboard` | `GET` | Admin | System administration overview |
| `/admin/medicines`, `.../add`, `.../<id>/edit`, `.../<id>/delete` | `GET, POST` | Admin | Manage verified medicine database |
| `/admin/interactions`, `.../add`, `.../<id>/edit`, `.../<id>/delete` | `GET, POST` | Admin | Manage verified drug interaction dataset |
| `/admin/users` | `GET` | Admin | View & search registered user accounts |
| `/admin/settings`, `.../profile`, `.../password` | `GET, POST` | Admin | Admin profile & secure password change |

---

## 7. Testing & Verification

An automated `unittest` suite (`11` test cases) was executed against the Flask application using isolated temporary databases and verified all core workflows:

1. **Authentication & Validation (`test_01`):** Protected route redirection when unauthenticated, registration, login, logout, and duplicate-email rejection.
2. **Expiry Calculations (`test_02`):** Exact boundary checks for `Expired`, `Expiring Soon` (`0` and `30` days), `Not Expired` (`31` days), and missing dates.
3. **Medicine Info Lookup (`test_03`):** Verified search match and exact missing-data consultation message.
4. **Drug Interaction Checker (`test_04`):** Brand-to-generic resolution (*Advil + Warfarin* → *Major*) and unverified combination warning message.
5. **OpenCV & OCR Pipeline (`test_05`):** Image preprocessing variants, regex extraction (`batch_number`, `manufacturing_date`, `expiry_date`), manual correction, and database saving.
6. **Reminders (`test_06`):** Create, edit, completion toggle, and `/api/reminders/due` JSON endpoint.
7. **User Data Privacy (`test_07`):** Cross-user blocking on `/history`, `/history/<id>`, edit/delete actions, and `/uploads/<filename>` (`403`).
8. **Profile & Password (`test_08`):** Profile updates and user password change.
9. **Voice Assistant (`test_09`):** Speech synthesis template loading with medicine context.
10. **File Validation & History CRUD (`test_10`):** Rejecting `.exe` uploads, searching, editing, and deleting records.
11. **Admin Security & CRUD (`test_11`):** Blocking unauthenticated and standard user access to `/admin/*`, verifying zero password exposure in HTML, admin medicine/interaction CRUD, user list privacy, and secure admin password rotation.

**Live Server Verification:** Confirmed `python app.py` serves `http://127.0.0.1:5000/` with HTTP `200 OK` rendering the User Sign In page directly, and `/admin/login` with HTTP `200 OK`.

*(Note: The Python `pytesseract` wrapper and OpenCV preprocessing are installed and tested; installing the host Tesseract OCR binary enables live text extraction on uploaded photos.)*

---

## 8. Educational & Medical Disclaimer

> This application provides general medicine information for educational purposes only. It is not a substitute for professional medical advice, diagnosis or treatment. Always consult a qualified doctor or pharmacist before making decisions about medicines. Never change or stop prescribed medicines based only on this application.

---

## 9. Future Enhancements & Conclusion

### Possible Future Enhancements
- Integration with official public APIs such as OpenFDA / DailyMed for expanded monograph synchronization.
- Multi-language UI and speech synthesis localization.
- Optional barcode / QR code (GS1 DataMatrix) decoding alongside Tesseract OCR.
- Exportable personal medication summary PDFs for doctor visits.

### Conclusion
The **Smart Medicine Safety & Information System** demonstrates how Flask, SQLite, OpenCV, Tesseract OCR, and modern browser APIs can be combined into a practical, privacy-conscious, educational healthcare tool that prioritizes accuracy, clear uncertainty labeling, and strict separation between user safety workflows and administrative dataset maintenance.
