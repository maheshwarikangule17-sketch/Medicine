# Smart Medicine Safety & Information System

**Tagline:** Check • Track • Stay Safe  

An educational, full-stack web application built with **Python Flask**, **SQLite / PostgreSQL (Supabase)**, **Chart.js**, **Multi-Language Translation**, and the **Voice Assistant (Browser Speech Synthesis + Cloud TTS)**, featuring a User Panel and a separate, session-isolated Administrator Portal.

---

## Key Features

1. **User Authentication & Profile Settings**
   - Registration with email validation, duplicate-email prevention, and secure password hashing (`werkzeug.security`).
   - Session-based login/logout, CSRF protection, and personal profile/password management.
2. **Dynamic User Dashboard**
   - Live database metrics: total medicines saved, safe/not-expired count, expired count, expiring-soon count (within 30 days), and active reminders.
   - Expiry status breakdown chart (Chart.js) and quick-access cards for all 6 modules.
3. **Medicine Information Lookup & Multi-Language Translator**
   - Search verified educational dataset by brand name, generic name, or active ingredient.
   - Displays active ingredients, strength, dosage form, general uses, warnings, storage instructions, and source references.
   - Translate medicine information cards directly into Marathi, Hindi, Gujarati, Tamil, Telugu, Kannada, Malayalam, Bengali, Punjabi, Urdu, and more.
4. **Medicine Expiry Checker**
   - Uses the backend's actual current date (`date.today()`) to categorize records as **Expired**, **Expiring Soon**, **Not Expired**, or **Expiry Date Not Available**.
   - Supports adding, editing, filtering, and deleting personal records.
5. **Drug Interaction Checker**
   - Checks two medicine names (resolving brand names to generic ingredients where available) against a verified interaction dataset.
   - Shows severity, explanation, and source, and explicitly warns when no verified interaction is found that safety is not guaranteed.
6. **Medicine Reminders & Dose Alarms**
   - Create, edit, complete/reopen, and delete reminders strictly based on instructions provided by a healthcare professional.
   - Displays live in-app reminder alerts with audible dose alarms.
7. **Voice Assistant**
   - Multi-language script translation paired with **Speech Language** playback (`English`, `Marathi`, `Hindi`, and regional/world languages) using Browser Speech Synthesis and Cloud TTS audio playback with Play, Pause/Resume, Stop, and Clear controls.
8. **Personal Medicine History**
   - Search, inspect, edit, or delete saved medicine records—strictly isolated per logged-in user.

---

## Project Structure

```text
Smart medicine safety&info sys/
├── app.py
├── database.py
├── helpers.py
├── ai_medicine_utils.py
├── requirements.txt
├── README.md
├── api/
│   └── index.py
├── database/
│   └── medicine.db
├── templates/
│   ├── base.html
│   ├── register.html
│   ├── login.html
│   ├── dashboard.html
│   ├── medicine_info.html
│   ├── expiry_checker.html
│   ├── interaction_checker.html
│   ├── reminders.html
│   ├── voice_assistant.html
│   ├── history.html
│   ├── history_detail.html
│   ├── profile.html
│   ├── error.html
│   └── admin/
└── public/
    └── static/
```

---

## Setup & Installation

### 1. Install Python Dependencies
Make sure Python 3.10+ is installed, then run:

```bash
pip install -r requirements.txt
```

### 2. Optional Environment Variables
- `FLASK_SECRET_KEY`: Custom secret key for Flask sessions (if omitted, a random per-installation key is automatically generated and stored in `database/.secret_key`).
- `ADMIN_INITIAL_PASSWORD`: Optional initial password used when first seeding `admin@smartmedicine.com` into the `admins` table.
- `DATABASE_URL`: Your Supabase PostgreSQL URI (`postgresql://...`). When omitted locally, the app automatically falls back to SQLite (`database/medicine.db`).

### 3. Run the Application
```bash
python app.py
```
- **User Portal:** `http://127.0.0.1:5000`
- **Administrator Portal:** `http://127.0.0.1:5000/admin/login` (Admin Email: `admin@smartmedicine.com`)

---

## Deploying to Vercel with Supabase

1. Create a project on [https://supabase.com](https://supabase.com) and copy your **PostgreSQL Connection String**.
2. Go to [https://vercel.com/new](https://vercel.com/new) and import `maheshwarikangule17-sketch/Medicine`.
3. In Vercel **Environment Variables**, set `FLASK_SECRET_KEY`, `ADMIN_INITIAL_PASSWORD`, and `DATABASE_URL`.
4. Click **Deploy**. On the first request, `init_db()` automatically creates the PostgreSQL tables and seeds verified educational reference data.

---

## Educational Disclaimer

> This application provides general medicine information for educational purposes only. It is not a substitute for professional medical advice, diagnosis or treatment. Always consult a qualified doctor or pharmacist before making decisions about medicines. Never change or stop prescribed medicines based only on this application.
