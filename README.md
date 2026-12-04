# Smart Medicine Safety & Information System

**Tagline:** Scan • Check • Stay Safe  

An educational, full-stack web application built with **Python Flask**, **SQLite**, **OpenCV**, **Tesseract OCR (`pytesseract`)**, **Chart.js**, and the **Browser Speech Synthesis API**, featuring a User Panel and a separate, session-isolated Administrator Portal.

---

## Key Features

1. **User Authentication & Profile Settings**
   - Registration with email validation, duplicate-email prevention, and secure password hashing (`werkzeug.security`).
   - Session-based login/logout, CSRF protection, and personal profile/password management.
2. **Dynamic User Dashboard**
   - Live SQLite metrics: total medicines saved, total scans, expired count, expiring-soon count (within 30 days), and active reminders.
   - Expiry status breakdown chart (Chart.js) and quick-access cards for all 7 modules.
3. **Medicine Scanner with OpenCV & Tesseract OCR**
   - Upload packaging images (`PNG`, `JPG`, `JPEG`, `WEBP`, up to 5 MB) or capture via a supported device camera.
   - OpenCV preprocessing (upscaling, grayscale conversion, bilateral denoising, CLAHE contrast enhancement, Otsu & adaptive thresholding).
   - Tesseract OCR text extraction into editable fields for manual verification before saving—never guesses unreadable names or dates.
4. **Medicine Information Lookup**
   - Search verified local educational dataset by brand name, generic name, or active ingredient.
   - Displays active ingredients, strength, dosage form, general uses, warnings, storage instructions, and source references. 
   - Explicitly informs the user when verified data is unavailable.
5. **Medicine Expiry Checker**
   - Uses the backend's actual current date (`date.today()`) to categorize records as **Expired**, **Expiring Soon**, **Not Expired**, or **Expiry Date Not Available**.
   - Supports adding, editing, filtering, and deleting personal records.
6. **Drug Interaction Checker**
   - Checks two medicine names (resolving brand names to generic ingredients where available) against a verified interaction dataset.
   - Shows severity, explanation, and source, and explicitly warns when no verified interaction is found that safety is not guaranteed.
7. **Medicine Reminders**
   - Create, edit, complete/reopen, and delete reminders strictly based on instructions provided by a healthcare professional.
   - Displays live in-app reminder alerts while the application is open in the browser.
8. **Voice Assistant**
   - Uses the Browser Speech Synthesis API (`window.speechSynthesis`) with Play, Pause/Resume, Stop, voice selection, and speech speed controls.
9. **Personal Medicine History**
   - Search, view scan images/OCR logs, edit, or delete saved records—strictly isolated per logged-in user.

---

## Project Structure

```text
Smart medicine safety&info sys/
├── app.py
├── database.py
├── helpers.py
├── ocr_utils.py
├── requirements.txt
├── README.md
├── database/
│   └── medicine.db
├── uploads/
├── templates/
│   ├── base.html
│   ├── register.html
│   ├── login.html
│   ├── dashboard.html
│   ├── scanner.html
│   ├── medicine_info.html
│   ├── expiry_checker.html
│   ├── interaction_checker.html
│   ├── reminders.html
│   ├── voice_assistant.html
│   ├── history.html
│   ├── history_detail.html
│   ├── profile.html
│   └── error.html
└── static/
    ├── css/
    │   └── style.css
    ├── js/
    │   └── script.js
    └── images/
        └── logo.svg
```

---

## Setup & Installation

### 1. Install Python Dependencies
Make sure Python 3.10+ is installed, then run:

```bash
pip install -r requirements.txt
```

### 2. Install Tesseract OCR (Required for Automatic OCR Extraction)
`pytesseract` requires the Tesseract OCR engine installed on your system:
- **Windows:** Download and install Tesseract OCR (e.g., from UB Mannheim builds) into `C:\Program Files\Tesseract-OCR\tesseract.exe`, or set the `TESSERACT_CMD` environment variable to your `tesseract.exe` path.
- **Ubuntu/Debian:** `sudo apt-get install tesseract-ocr`
- **macOS:** `brew install tesseract`

*(Note: If Tesseract OCR is not installed, the application still opens and preprocesses uploaded packaging images with OpenCV and lets you enter and save packaging details manually.)*

### 3. Optional Environment Variables
- `FLASK_SECRET_KEY`: Custom secret key for Flask sessions (if omitted, a random per-installation key is automatically generated and stored in `database/.secret_key`).
- `ADMIN_INITIAL_PASSWORD`: Optional initial password used when first seeding `admin@smartmedicine.com` into the `admins` table. If omitted during initial setup, a cryptographically random password is generated, hashed into SQLite, and written once to `database/.admin_bootstrap_password` (which is automatically deleted when the administrator changes their password).
- `TESSERACT_CMD`: Custom path to the `tesseract` executable if not on `PATH`.

### 4. Run the Application
```bash
python app.py
```
- **User Portal:** `http://127.0.0.1:5000`
- **Administrator Portal:** `http://127.0.0.1:5000/admin/login` (Admin Email: `admin@smartmedicine.com`; change the initial password from **Admin Security & Password** after first sign-in.)

---

## Deploying to Vercel with Supabase

This repository includes Vercel serverless configuration (`vercel.json`, `api/index.py`, `.vercelignore`, `opencv-python-headless`) as well as **Supabase PostgreSQL** and **Supabase Storage** support:

1. Create a project on [https://supabase.com](https://supabase.com) and copy your **PostgreSQL Connection String** (URI mode; on Vercel serverless use the **Transaction/Session Pooler** URI if needed).
2. *(Optional)* Create a private bucket named `medicine-scans` in **Supabase Storage** for persistent scan image uploads.
3. Go to [https://vercel.com/new](https://vercel.com/new) and import `maheshwarikangule17-sketch/Medicine`.
4. In Vercel **Environment Variables**, set:
   - `FLASK_SECRET_KEY`: A strong random secret string (keeps sessions valid across serverless instances).
   - `ADMIN_INITIAL_PASSWORD`: Your chosen initial password for `admin@smartmedicine.com`.
   - `DATABASE_URL`: Your Supabase PostgreSQL URI (`postgresql://...`). When omitted locally, the app automatically falls back to SQLite (`database/medicine.db`).
   - `SUPABASE_URL` *(optional)*: Your Supabase Project URL (`https://<project-ref>.supabase.co`) for cloud scan image storage.
   - `SUPABASE_SERVICE_ROLE_KEY` *(optional)*: Your Supabase service role key (server-side only; never commit to Git).
   - `SUPABASE_BUCKET` *(optional)*: Storage bucket name (defaults to `medicine-scans`).
5. Click **Deploy**. On the first request, `init_db()` automatically creates the PostgreSQL tables and seeds verified educational reference data.

> **Serverless Notes:**
> - When `DATABASE_URL` (or `SUPABASE_DB_URL`) is not set on Vercel, SQLite and uploaded images fall back to `/tmp`, which is ephemeral and resets on cold starts.
> - Vercel's default Python runtime does not bundle the native `tesseract` binary; the scanner falls back gracefully to image preview and manual entry.

---

## Educational Disclaimer

> This application provides general medicine information for educational purposes only. It is not a substitute for professional medical advice, diagnosis or treatment. Always consult a qualified doctor or pharmacist before making decisions about medicines. Never change or stop prescribed medicines based only on this application.
