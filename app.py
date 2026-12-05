import io
import os
import secrets
import uuid
from datetime import date, datetime, timedelta
from functools import wraps
from urllib.parse import parse_qsl, unquote, urlencode

from flask import (
    Flask,
    Response,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    send_from_directory,
    session,
    url_for,
)
from PIL import Image
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from database import (
    BASE_DIR,
    DB_DIR,
    clear_admin_bootstrap_file,
    get_db_connection,
    init_db,
)
from helpers import (
    APP_DISCLAIMER,
    allowed_file,
    calculate_expiry_status,
    find_verified_interaction,
    is_valid_email,
    is_valid_iso_date,
    is_valid_time_hm,
)
from ai_medicine_utils import (
    analyze_with_gemini,
    lookup_medicine_summary,
    normalize_lang_code,
    synthesize_speech_audio,
    translate_medicine_text,
)
from ocr_utils import (
    extract_medicine_details,
    find_tesseract_cmd,
    parse_ocr_fields,
    preprocess_image_opencv,
)
from storage_utils import (
    delete_scan_from_supabase,
    download_scan_from_supabase,
    is_supabase_storage_enabled,
    upload_scan_to_supabase,
)

IS_VERCEL = bool(os.environ.get("VERCEL"))
UPLOAD_FOLDER = "/tmp/smart_med_uploads" if IS_VERCEL else os.path.join(BASE_DIR, "uploads")
MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB


def _load_or_create_secret_key():
    """Load secret key from environment or persist a locally generated key."""
    env_key = os.environ.get("FLASK_SECRET_KEY", "").strip()
    if env_key:
        return env_key
    os.makedirs(DB_DIR, exist_ok=True)
    key_file = os.path.join(DB_DIR, ".secret_key")
    if os.path.isfile(key_file):
        with open(key_file, "r", encoding="utf-8") as fh:
            stored = fh.read().strip()
            if stored:
                return stored
    generated = secrets.token_hex(32)
    with open(key_file, "w", encoding="utf-8") as fh:
        fh.write(generated)
    return generated


STATIC_FOLDER = os.path.join(BASE_DIR, "public", "static")
TEMPLATE_FOLDER = os.path.join(BASE_DIR, "templates")

app = Flask(
    __name__,
    template_folder=TEMPLATE_FOLDER,
    static_folder=STATIC_FOLDER,
    static_url_path="/static",
)
app.config["SECRET_KEY"] = _load_or_create_secret_key()
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["TEMPLATES_AUTO_RELOAD"] = True


class VercelRewritePathMiddleware:
    """Restore original PATH_INFO when Vercel rewrites '/(.*)' to '/api/index'."""

    _REWRITE_PATHS = (
        "",
        "/api",
        "/api/",
        "/api/index",
        "/api/index/",
        "/api/index.py",
        "/index",
        "/index.py",
    )

    def __init__(self, wsgi_app):
        self.wsgi_app = wsgi_app

    def __call__(self, environ, start_response):
        raw_qs = environ.get("QUERY_STRING", "")
        restored_path = None

        if "__vpath=" in raw_qs:
            filtered_params = []
            for key, value in parse_qsl(raw_qs, keep_blank_values=True):
                if key == "__vpath" and restored_path is None:
                    restored_path = unquote(value)
                else:
                    filtered_params.append((key, value))
            environ["QUERY_STRING"] = urlencode(filtered_params)

        if environ.get("SCRIPT_NAME", "") in ("/api", "/api/index", "/api/index.py"):
            environ["SCRIPT_NAME"] = ""

        current_path = environ.get("PATH_INFO", "")
        if restored_path is not None:
            target = restored_path or "/"
            if not target.startswith("/"):
                target = "/" + target
            environ["PATH_INFO"] = target
        elif current_path in self._REWRITE_PATHS:
            target = None
            for header_key in (
                "HTTP_X_VERCEL_ORIGINAL_PATH",
                "HTTP_X_FORWARDED_URI",
                "HTTP_X_MATCHED_PATH",
                "REQUEST_URI",
            ):
                candidate = (environ.get(header_key) or "").split("?", 1)[0].strip()
                if candidate and candidate not in self._REWRITE_PATHS:
                    target = candidate
                    break
            if not target:
                target = "/"
            if not target.startswith("/"):
                target = "/" + target
            environ["PATH_INFO"] = target

        return self.wsgi_app(environ, start_response)


app.wsgi_app = VercelRewritePathMiddleware(app.wsgi_app)

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
init_db()


def generate_csrf_token():
    """Generate or retrieve per-session CSRF token."""
    if "_csrf_token" not in session:
        session["_csrf_token"] = secrets.token_hex(24)
    return session["_csrf_token"]


def validate_csrf():
    """Validate CSRF token on POST requests."""
    session_token = session.get("_csrf_token")
    submitted_token = (
        request.form.get("csrf_token") or request.headers.get("X-CSRFToken")
    )
    if not session_token or not submitted_token:
        return False
    return secrets.compare_digest(session_token, submitted_token)


@app.context_processor
def inject_globals():
    """Inject shared template variables across all pages."""
    return {
        "app_name": "Smart Medicine Safety & Information System",
        "app_tagline": "Scan • Check • Stay Safe",
        "app_disclaimer": APP_DISCLAIMER,
        "csrf_token": generate_csrf_token,
        "current_user_name": session.get("user_name"),
        "current_user_email": session.get("user_email"),
        "current_admin_name": session.get("admin_name"),
        "current_admin_email": session.get("admin_email"),
        "today_iso": date.today().isoformat(),
    }


def login_required(view_func):
    """Ensure only authenticated users can access protected user routes."""

    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to access your medicine safety workspace.", "warning")
            return redirect(url_for("login"))
        return view_func(*args, **kwargs)

    return wrapped


def admin_required(view_func):
    """Ensure only authenticated administrators can access protected admin routes."""

    @wraps(view_func)
    def wrapped(*args, **kwargs):
        admin_id = session.get("admin_id")
        if not admin_id:
            flash("Administrator authentication is required to access this page.", "warning")
            return redirect(url_for("admin_login"))

        conn = get_db_connection()
        try:
            admin_row = conn.execute(
                "SELECT id FROM admins WHERE id = ?", (admin_id,)
            ).fetchone()
        finally:
            conn.close()

        if not admin_row:
            session.clear()
            flash("Administrator session expired or invalid. Please sign in again.", "warning")
            return redirect(url_for("admin_login"))

        return view_func(*args, **kwargs)

    return wrapped


@app.errorhandler(413)
def file_too_large(_error):
    flash("Uploaded file exceeds the maximum allowed size of 5 MB.", "error")
    return redirect(url_for("scanner"))


@app.errorhandler(404)
def page_not_found(_error):
    return (
        render_template(
            "error.html",
            code=404,
            message=f"Page not found ({request.path}).",
        ),
        404,
    )


@app.errorhandler(500)
def internal_error(_error):
    return (
        render_template(
            "error.html",
            code=500,
            message="An unexpected server error occurred. Please try again.",
        ),
        500,
    )


@app.route("/favicon.ico")
def favicon():
    return send_from_directory(
        os.path.join(STATIC_FOLDER, "images"),
        "logo.svg",
        mimetype="image/svg+xml",
    )


# ---------------------------------------------------------------------------
# Public Authentication Routes
# ---------------------------------------------------------------------------


@app.route("/register", methods=["GET", "POST"])
def register():
    if "user_id" in session:
        return redirect(url_for("dashboard"))

    form_data = {"full_name": "", "email": "", "phone": ""}

    if request.method == "POST":
        if not validate_csrf():
            flash("Security check failed. Please submit the form again.", "error")
            return redirect(url_for("register"))

        full_name = (request.form.get("full_name") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        phone = (request.form.get("phone") or "").strip()
        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""

        form_data = {"full_name": full_name, "email": email, "phone": phone}

        if not full_name or len(full_name) < 2:
            flash("Please enter your full name (at least 2 characters).", "error")
            return render_template("register.html", form_data=form_data)

        if not is_valid_email(email):
            flash("Please enter a valid email address.", "error")
            return render_template("register.html", form_data=form_data)

        if len(password) < 6:
            flash("Password must be at least 6 characters long.", "error")
            return render_template("register.html", form_data=form_data)

        if password != confirm_password:
            flash("Passwords do not match. Please re-enter them.", "error")
            return render_template("register.html", form_data=form_data)

        conn = get_db_connection()
        try:
            existing = conn.execute(
                "SELECT id FROM users WHERE email = ?", (email,)
            ).fetchone()
            if existing:
                flash(
                    "An account with this email already exists. Please log in instead.",
                    "error",
                )
                return render_template("register.html", form_data=form_data)

            password_hash = generate_password_hash(password)
            conn.execute(
                """
                INSERT INTO users (full_name, email, password_hash, phone)
                VALUES (?, ?, ?, ?)
                """,
                (full_name, email, password_hash, phone),
            )
            conn.commit()
            flash(
                "Registration successful! Please log in with your email and password.",
                "success",
            )
            return redirect(url_for("login"))
        finally:
            conn.close()

    return render_template("register.html", form_data=form_data)


@app.route("/", methods=["GET", "POST"])
@app.route("/login", methods=["GET", "POST"])
def login():
    if "user_id" in session:
        return redirect(url_for("dashboard"))
    if "admin_id" in session:
        return redirect(url_for("admin_dashboard"))

    email_val = ""
    if request.method == "POST":
        if not validate_csrf():
            flash("Security check failed. Please submit the form again.", "error")
            return redirect(url_for("login"))

        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        email_val = email

        if not email or not password:
            flash("Please enter both your email address and password.", "error")
            return render_template("login.html", email_val=email_val)

        conn = get_db_connection()
        try:
            user = conn.execute(
                "SELECT id, full_name, email, password_hash FROM users WHERE email = ?",
                (email,),
            ).fetchone()
        finally:
            conn.close()

        if not user or not check_password_hash(user["password_hash"], password):
            flash("Invalid email address or password.", "error")
            return render_template("login.html", email_val=email_val)

        session.clear()
        session["user_id"] = user["id"]
        session["user_name"] = user["full_name"]
        session["user_email"] = user["email"]
        generate_csrf_token()

        flash(f"Welcome back, {user['full_name']}!", "success")
        return redirect(url_for("dashboard"))

    return render_template("login.html", email_val=email_val)


@app.route("/logout", methods=["POST", "GET"])
def logout():
    session.clear()
    flash("You have been logged out safely.", "success")
    return redirect(url_for("login"))


# ---------------------------------------------------------------------------
# User Dashboard
# ---------------------------------------------------------------------------


@app.route("/dashboard")
@login_required
def dashboard():
    user_id = session["user_id"]
    today = date.today()

    conn = get_db_connection()
    try:
        scans = conn.execute(
            """
            SELECT id, medicine_name, generic_name, batch_number, expiry_date,
                   scan_date,
                   CASE WHEN TRIM(COALESCE(image_filename, '')) <> '' THEN 1 ELSE 0 END AS has_image,
                   CASE WHEN TRIM(COALESCE(raw_ocr_text, '')) <> '' THEN 1 ELSE 0 END AS has_ocr
            FROM medicine_scans
            WHERE user_id = ?
            ORDER BY scan_date DESC, id DESC
            """,
            (user_id,),
        ).fetchall()

        upcoming_reminders = conn.execute(
            """
            SELECT id, medicine_name, reminder_date, reminder_time, frequency, instructions,
                   COUNT(*) OVER() AS pending_total
            FROM medicine_reminders
            WHERE user_id = ? AND status = 'Pending'
            ORDER BY reminder_date ASC, reminder_time ASC
            LIMIT 4
            """,
            (user_id,),
        ).fetchall()
    finally:
        conn.close()

    active_reminders_count = upcoming_reminders[0]["pending_total"] if upcoming_reminders else 0
    total_saved = len(scans)
    total_scans = sum(1 for row in scans if row["has_image"] or row["has_ocr"])

    expired_count = 0
    expiring_soon_count = 0
    not_expired_count = 0
    no_date_count = 0

    recent_items = []
    for row in scans:
        exp_info = calculate_expiry_status(row["expiry_date"], reference_date=today)
        status = exp_info["status"]
        if status == "Expired":
            expired_count += 1
        elif status == "Expiring Soon":
            expiring_soon_count += 1
        elif status == "Not Expired":
            not_expired_count += 1
        else:
            no_date_count += 1

        if len(recent_items) < 5:
            item = dict(row)
            item["expiry_info"] = exp_info
            recent_items.append(item)

    stats = {
        "total_saved": total_saved,
        "total_scans": total_scans,
        "expired_count": expired_count,
        "expiring_soon_count": expiring_soon_count,
        "not_expired_count": not_expired_count,
        "no_date_count": no_date_count,
        "active_reminders": active_reminders_count,
    }

    return render_template(
        "dashboard.html",
        active_page="dashboard",
        stats=stats,
        recent_items=recent_items,
        upcoming_reminders=upcoming_reminders,
    )


# ---------------------------------------------------------------------------
# Medicine Scanner with OpenCV + Tesseract OCR
# ---------------------------------------------------------------------------


def _save_validated_image(file_storage):
    """Validate uploaded image extension & readability, save with safe UUID name."""
    if not file_storage or not file_storage.filename:
        return None, "Please select or capture a medicine packaging image."

    if not allowed_file(file_storage.filename):
        return (
            None,
            "Unsupported file type. Allowed formats: PNG, JPG, JPEG, WEBP.",
        )

    safe_orig = secure_filename(file_storage.filename)
    ext = safe_orig.rsplit(".", 1)[1].lower()
    unique_name = f"scan_{session['user_id']}_{uuid.uuid4().hex[:12]}.{ext}"
    save_path = os.path.join(app.config["UPLOAD_FOLDER"], unique_name)
    file_storage.save(save_path)

    # Verify the file is a genuine, non-corrupt image
    try:
        with Image.open(save_path) as img:
            img.verify()
    except Exception:
        if os.path.exists(save_path):
            os.remove(save_path)
        return None, "The uploaded file is not a valid image."

    if is_supabase_storage_enabled():
        upload_scan_to_supabase(save_path, unique_name)

    return unique_name, None


@app.route("/scanner", methods=["GET", "POST"])
@login_required
def scanner():
    tesseract_ready = bool(find_tesseract_cmd())
    ocr_result = None
    medicine_summary = None
    uploaded_filename = ""
    form_values = {
        "medicine_name": "",
        "generic_name": "",
        "manufacturer": "",
        "batch_number": "",
        "manufacturing_date": "",
        "expiry_date": "",
        "raw_ocr_text": "",
        "ocr_confidence_note": "",
        "image_filename": "",
        "notes": "",
    }

    if request.method == "POST":
        if not validate_csrf():
            flash("Security check failed. Please submit the form again.", "error")
            return redirect(url_for("scanner"))

        action = request.form.get("action") or "scan"

        if action == "scan":
            image_file = request.files.get("medicine_image")
            saved_name, err = _save_validated_image(image_file)
            if err:
                flash(err, "error")
                return render_template(
                    "scanner.html",
                    active_page="scanner",
                    tesseract_ready=tesseract_ready,
                    ocr_result=None,
                    medicine_summary=None,
                    uploaded_filename="",
                    form_values=form_values,
                )

            uploaded_filename = saved_name
            full_path = os.path.join(app.config["UPLOAD_FOLDER"], saved_name)
            client_ocr_text = (request.form.get("client_ocr_text") or "").strip()

            conn = get_db_connection()
            try:
                meds = [
                    dict(r)
                    for r in conn.execute(
                        "SELECT brand_name, generic_name FROM medicines"
                    ).fetchall()
                ]

                if tesseract_ready:
                    ocr_result = extract_medicine_details(full_path, known_medicines=meds)
                elif client_ocr_text:
                    try:
                        preprocess_image_opencv(full_path)
                    except Exception:
                        pass
                    fields, notes = parse_ocr_fields(
                        client_ocr_text, known_medicines=meds
                    )
                    ocr_result = {
                        "ocr_available": True,
                        "raw_text": client_ocr_text,
                        "fields": fields,
                        "notes": notes,
                        "error": None,
                    }
                else:
                    ocr_result = extract_medicine_details(full_path, known_medicines=meds)

                fields = dict(ocr_result.get("fields") or {})
                raw_ocr_text = (ocr_result.get("raw_text") or "").strip()
                notes_list = list(ocr_result.get("notes") or [])

                # Optional Gemini Vision analysis when GEMINI_API_KEY is configured
                gemini_res = analyze_with_gemini(
                    image_path=full_path,
                    ocr_text=raw_ocr_text,
                    medicine_name_hint=fields.get("medicine_name", ""),
                )
                if gemini_res:
                    g_fields = gemini_res.get("fields") or {}
                    for k in (
                        "medicine_name",
                        "generic_name",
                        "manufacturer",
                        "batch_number",
                        "manufacturing_date",
                        "expiry_date",
                    ):
                        if not fields.get(k) and g_fields.get(k):
                            fields[k] = g_fields[k]
                    if not raw_ocr_text and g_fields.get("visible_text"):
                        raw_ocr_text = g_fields["visible_text"]
                    ocr_result["ocr_available"] = True
                    ocr_result["raw_text"] = raw_ocr_text
                    if g_fields.get("medicine_name"):
                        notes_list = [
                            n
                            for n in notes_list
                            if "could not be verified automatically" not in n.lower()
                        ]
                        notes_list.insert(
                            0,
                            f"AI vision identified '{g_fields['medicine_name']}'—please confirm against the physical package.",
                        )
                    medicine_summary = gemini_res.get("summary")

                if not medicine_summary:
                    medicine_summary = lookup_medicine_summary(
                        medicine_name=fields.get("medicine_name", ""),
                        generic_name=fields.get("generic_name", ""),
                        ocr_text=raw_ocr_text,
                        conn=conn,
                    )
            finally:
                conn.close()

            if medicine_summary and not fields.get("generic_name"):
                fields["generic_name"] = medicine_summary.get("active_ingredient", "")

            notes_joined = " | ".join(notes_list)
            ocr_result["notes"] = notes_list

            form_values = {
                "medicine_name": fields.get("medicine_name", ""),
                "generic_name": fields.get("generic_name", ""),
                "manufacturer": fields.get("manufacturer", ""),
                "batch_number": fields.get("batch_number", ""),
                "manufacturing_date": fields.get("manufacturing_date", ""),
                "expiry_date": fields.get("expiry_date", ""),
                "raw_ocr_text": raw_ocr_text,
                "ocr_confidence_note": notes_joined,
                "image_filename": saved_name,
                "notes": "",
            }

            if medicine_summary:
                flash(
                    "Scan processed and concise medicine information loaded! Please verify all printed label details before saving.",
                    "success",
                )
            elif not ocr_result["ocr_available"]:
                flash(
                    "Image saved. Enter the printed medicine name or details on the right and click 'Get Info' to load medicine summary.",
                    "info",
                )
            elif not raw_ocr_text:
                flash(
                    "No readable text was extracted from this image angle. Enter the printed medicine name on the right and click 'Get Info'.",
                    "warning",
                )
            else:
                flash(
                    "Text extracted! Please carefully review and correct any OCR mistakes before saving.",
                    "success",
                )

        elif action == "save":
            medicine_name = (request.form.get("medicine_name") or "").strip()
            generic_name = (request.form.get("generic_name") or "").strip()
            manufacturer = (request.form.get("manufacturer") or "").strip()
            batch_number = (request.form.get("batch_number") or "").strip()
            manufacturing_date = (request.form.get("manufacturing_date") or "").strip()
            expiry_date = (request.form.get("expiry_date") or "").strip()
            raw_ocr_text = (request.form.get("raw_ocr_text") or "").strip()
            ocr_confidence_note = (
                request.form.get("ocr_confidence_note") or ""
            ).strip()
            image_filename = (request.form.get("image_filename") or "").strip()
            notes = (request.form.get("notes") or "").strip()

            # Validate image_filename stays strictly a basename
            if image_filename:
                image_filename = os.path.basename(image_filename)

            form_values = {
                "medicine_name": medicine_name,
                "generic_name": generic_name,
                "manufacturer": manufacturer,
                "batch_number": batch_number,
                "manufacturing_date": manufacturing_date,
                "expiry_date": expiry_date,
                "raw_ocr_text": raw_ocr_text,
                "ocr_confidence_note": ocr_confidence_note,
                "image_filename": image_filename,
                "notes": notes,
            }
            uploaded_filename = image_filename

            if not medicine_name:
                flash(
                    "Medicine name is required before saving. Please verify and enter the name printed on the package.",
                    "error",
                )
                return render_template(
                    "scanner.html",
                    active_page="scanner",
                    tesseract_ready=tesseract_ready,
                    ocr_result=ocr_result,
                    medicine_summary=medicine_summary,
                    uploaded_filename=uploaded_filename,
                    form_values=form_values,
                )

            if manufacturing_date and not is_valid_iso_date(manufacturing_date):
                flash(
                    "Manufacturing date must be a valid date (YYYY-MM-DD) or left blank.",
                    "error",
                )
                return render_template(
                    "scanner.html",
                    active_page="scanner",
                    tesseract_ready=tesseract_ready,
                    ocr_result=ocr_result,
                    medicine_summary=medicine_summary,
                    uploaded_filename=uploaded_filename,
                    form_values=form_values,
                )

            if expiry_date and not is_valid_iso_date(expiry_date):
                flash(
                    "Expiry date must be a valid date (YYYY-MM-DD) or left blank.",
                    "error",
                )
                return render_template(
                    "scanner.html",
                    active_page="scanner",
                    tesseract_ready=tesseract_ready,
                    ocr_result=ocr_result,
                    medicine_summary=medicine_summary,
                    uploaded_filename=uploaded_filename,
                    form_values=form_values,
                )

            conn = get_db_connection()
            try:
                cursor = conn.execute(
                    """
                    INSERT INTO medicine_scans (
                        user_id, medicine_name, generic_name, manufacturer,
                        batch_number, manufacturing_date, expiry_date,
                        raw_ocr_text, ocr_confidence_note, image_filename, notes
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        session["user_id"],
                        medicine_name,
                        generic_name,
                        manufacturer,
                        batch_number,
                        manufacturing_date,
                        expiry_date,
                        raw_ocr_text,
                        ocr_confidence_note,
                        image_filename,
                        notes,
                    ),
                )
                conn.commit()
                new_id = cursor.lastrowid
            finally:
                conn.close()

            flash(
                "Medicine scan record saved to your personal history.", "success"
            )
            return redirect(url_for("history_detail", scan_id=new_id))

    return render_template(
        "scanner.html",
        active_page="scanner",
        tesseract_ready=tesseract_ready,
        ocr_result=ocr_result,
        medicine_summary=medicine_summary,
        uploaded_filename=uploaded_filename,
        form_values=form_values,
    )


@app.route("/scanner/lookup-info", methods=["POST"])
@login_required
def scanner_lookup_info():
    """Return concise verified/AI medicine summary for a scanned or typed medicine name."""
    if not validate_csrf():
        return jsonify({"found": False, "error": "Invalid CSRF token."}), 403

    payload = request.get_json(silent=True) or {}
    medicine_name = (payload.get("medicine_name") or request.form.get("medicine_name") or "").strip()
    generic_name = (payload.get("generic_name") or request.form.get("generic_name") or "").strip()

    if not medicine_name and not generic_name:
        return jsonify({"found": False, "error": "Enter a medicine name first."}), 400

    conn = get_db_connection()
    try:
        summary = lookup_medicine_summary(
            medicine_name=medicine_name,
            generic_name=generic_name,
            conn=conn,
        )
    finally:
        conn.close()

    if not summary:
        gemini_res = analyze_with_gemini(
            medicine_name_hint=f"{medicine_name} {generic_name}".strip()
        )
        if gemini_res:
            summary = gemini_res.get("summary")

    if not summary:
        return jsonify({"found": False, "summary": None})

    return jsonify({"found": True, "summary": summary})


@app.route("/uploads/<path:filename>")
@login_required
def uploaded_file(filename):
    """Serve an uploaded scan image only to the user who owns that record."""
    safe_name = os.path.basename(filename)
    conn = get_db_connection()
    try:
        row = conn.execute(
            "SELECT id FROM medicine_scans WHERE user_id = ? AND image_filename = ?",
            (session["user_id"], safe_name),
        ).fetchone()
    finally:
        conn.close()

    # Also allow previewing a freshly scanned image during current session before saving
    if not row:
        # Check if file exists in uploads and belongs to this user's prefix scan_<user_id>_
        expected_prefix = f"scan_{session['user_id']}_"
        if not safe_name.startswith(expected_prefix):
            abort(403)

    local_path = os.path.join(app.config["UPLOAD_FOLDER"], safe_name)
    if os.path.isfile(local_path):
        return send_from_directory(app.config["UPLOAD_FOLDER"], safe_name)

    if is_supabase_storage_enabled():
        data, content_type = download_scan_from_supabase(safe_name)
        if data is not None:
            return send_file(
                io.BytesIO(data),
                mimetype=content_type or "image/jpeg",
                download_name=safe_name,
            )

    abort(404)


# ---------------------------------------------------------------------------
# Medicine Information (Verified Local Reference Database)
# ---------------------------------------------------------------------------


@app.route("/medicine-info")
@login_required
def medicine_info():
    query = (request.args.get("q") or "").strip()
    selected_id = request.args.get("id", type=int)

    conn = get_db_connection()
    try:
        if not query and not selected_id:
            all_medicines = conn.execute(
                "SELECT * FROM medicines ORDER BY generic_name ASC"
            ).fetchall()
            results = all_medicines
        else:
            all_medicines = conn.execute(
                "SELECT id, brand_name, generic_name, strength, dosage_form FROM medicines ORDER BY generic_name ASC"
            ).fetchall()
            if query:
                like_q = f"%{query}%"
                results = conn.execute(
                    """
                    SELECT * FROM medicines
                    WHERE LOWER(brand_name) LIKE LOWER(?)
                       OR LOWER(generic_name) LIKE LOWER(?)
                       OR LOWER(active_ingredients) LIKE LOWER(?)
                    ORDER BY generic_name ASC
                    """,
                    (like_q, like_q, like_q),
                ).fetchall()
            else:
                results = conn.execute(
                    "SELECT * FROM medicines WHERE id = ?", (selected_id,)
                ).fetchall()
    finally:
        conn.close()

    return render_template(
        "medicine_info.html",
        active_page="medicine_info",
        query=query,
        selected_id=selected_id,
        results=results,
        all_medicines=all_medicines,
    )


# ---------------------------------------------------------------------------
# Medicine Expiry Checker
# ---------------------------------------------------------------------------


@app.route("/expiry-checker", methods=["GET", "POST"])
@login_required
def expiry_checker():
    user_id = session["user_id"]
    today = date.today()

    if request.method == "POST":
        if not validate_csrf():
            flash("Security check failed. Please submit the form again.", "error")
            return redirect(url_for("expiry_checker"))

        medicine_name = (request.form.get("medicine_name") or "").strip()
        batch_number = (request.form.get("batch_number") or "").strip()
        manufacturing_date = (request.form.get("manufacturing_date") or "").strip()
        expiry_date = (request.form.get("expiry_date") or "").strip()
        notes = (request.form.get("notes") or "").strip()

        if not medicine_name:
            flash("Please enter the medicine name.", "error")
            return redirect(url_for("expiry_checker"))

        if manufacturing_date and not is_valid_iso_date(manufacturing_date):
            flash("Invalid manufacturing date format.", "error")
            return redirect(url_for("expiry_checker"))

        if expiry_date and not is_valid_iso_date(expiry_date):
            flash("Invalid expiry date format.", "error")
            return redirect(url_for("expiry_checker"))

        conn = get_db_connection()
        try:
            conn.execute(
                """
                INSERT INTO medicine_scans (
                    user_id, medicine_name, batch_number,
                    manufacturing_date, expiry_date, notes
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    medicine_name,
                    batch_number,
                    manufacturing_date,
                    expiry_date,
                    notes,
                ),
            )
            conn.commit()
        finally:
            conn.close()

        flash(f"Expiry record saved for '{medicine_name}'.", "success")
        return redirect(url_for("expiry_checker"))

    status_filter = (request.args.get("status") or "all").strip()

    conn = get_db_connection()
    try:
        rows = conn.execute(
            """
            SELECT id, medicine_name, generic_name, batch_number,
                   manufacturing_date, expiry_date, notes, scan_date
            FROM medicine_scans
            WHERE user_id = ?
            ORDER BY
                CASE WHEN expiry_date = '' OR expiry_date IS NULL THEN 1 ELSE 0 END,
                expiry_date ASC,
                id DESC
            """,
            (user_id,),
        ).fetchall()
    finally:
        conn.close()

    records = []
    counts = {
        "all": len(rows),
        "Expired": 0,
        "Expiring Soon": 0,
        "Not Expired": 0,
        "Expiry Date Not Available": 0,
    }

    for row in rows:
        item = dict(row)
        exp_info = calculate_expiry_status(row["expiry_date"], reference_date=today)
        item["expiry_info"] = exp_info
        counts[exp_info["status"]] += 1

        if status_filter == "all" or status_filter == exp_info["status"]:
            records.append(item)

    return render_template(
        "expiry_checker.html",
        active_page="expiry_checker",
        records=records,
        counts=counts,
        status_filter=status_filter,
    )


@app.route("/expiry-checker/<int:record_id>/update", methods=["POST"])
@login_required
def expiry_update(record_id):
    if not validate_csrf():
        flash("Security check failed.", "error")
        return redirect(url_for("expiry_checker"))

    medicine_name = (request.form.get("medicine_name") or "").strip()
    manufacturing_date = (request.form.get("manufacturing_date") or "").strip()
    expiry_date = (request.form.get("expiry_date") or "").strip()
    batch_number = (request.form.get("batch_number") or "").strip()

    if not medicine_name:
        flash("Medicine name cannot be empty.", "error")
        return redirect(url_for("expiry_checker"))

    if manufacturing_date and not is_valid_iso_date(manufacturing_date):
        flash("Invalid manufacturing date.", "error")
        return redirect(url_for("expiry_checker"))

    if expiry_date and not is_valid_iso_date(expiry_date):
        flash("Invalid expiry date.", "error")
        return redirect(url_for("expiry_checker"))

    conn = get_db_connection()
    try:
        cursor = conn.execute(
            """
            UPDATE medicine_scans
            SET medicine_name = ?,
                manufacturing_date = ?,
                expiry_date = ?,
                batch_number = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ? AND user_id = ?
            """,
            (
                medicine_name,
                manufacturing_date,
                expiry_date,
                batch_number,
                record_id,
                session["user_id"],
            ),
        )
        conn.commit()
        if cursor.rowcount == 0:
            flash("Record not found or access denied.", "error")
        else:
            flash("Expiry record updated.", "success")
    finally:
        conn.close()

    return redirect(url_for("expiry_checker"))


@app.route("/expiry-checker/<int:record_id>/delete", methods=["POST"])
@login_required
def expiry_delete(record_id):
    if not validate_csrf():
        flash("Security check failed.", "error")
        return redirect(url_for("expiry_checker"))

    conn = get_db_connection()
    try:
        row = conn.execute(
            "SELECT image_filename FROM medicine_scans WHERE id = ? AND user_id = ?",
            (record_id, session["user_id"]),
        ).fetchone()
        if not row:
            flash("Record not found or access denied.", "error")
            return redirect(url_for("expiry_checker"))

        conn.execute(
            "DELETE FROM medicine_scans WHERE id = ? AND user_id = ?",
            (record_id, session["user_id"]),
        )
        conn.commit()
        _cleanup_image_if_unused(conn, row["image_filename"])
        flash("Medicine record deleted.", "success")
    finally:
        conn.close()

    return redirect(url_for("expiry_checker"))


# ---------------------------------------------------------------------------
# Drug Interaction Checker
# ---------------------------------------------------------------------------


@app.route("/interaction-checker", methods=["GET", "POST"])
@login_required
def interaction_checker():
    med_a = ""
    med_b = ""
    checked = False
    matches = []
    same_medicine_warning = False

    conn = get_db_connection()
    try:
        known_rows = conn.execute(
            "SELECT brand_name, generic_name FROM medicines ORDER BY generic_name ASC"
        ).fetchall()
        interaction_terms = conn.execute(
            "SELECT DISTINCT medicine_a, medicine_b FROM medicine_interactions"
        ).fetchall()

        suggestions = set()
        for r in known_rows:
            suggestions.add(r["generic_name"])
            clean_brand = r["brand_name"].replace("(Reference)", "").strip()
            for part in clean_brand.split("/"):
                if part.strip():
                    suggestions.add(part.strip())
        for r in interaction_terms:
            suggestions.add(r["medicine_a"])
            suggestions.add(r["medicine_b"])
        suggestions = sorted(suggestions)

        if request.method == "POST":
            if not validate_csrf():
                flash("Security check failed. Please submit again.", "error")
                return redirect(url_for("interaction_checker"))

            med_a = (request.form.get("medicine_a") or "").strip()
            med_b = (request.form.get("medicine_b") or "").strip()

            if not med_a or not med_b:
                flash(
                    "Please enter both the first and second medicine names to check interactions.",
                    "error",
                )
            else:
                checked = True
                if med_a.lower() == med_b.lower():
                    same_medicine_warning = True
                else:
                    matches = find_verified_interaction(conn, med_a, med_b)
    finally:
        conn.close()

    return render_template(
        "interaction_checker.html",
        active_page="interaction_checker",
        med_a=med_a,
        med_b=med_b,
        checked=checked,
        matches=matches,
        same_medicine_warning=same_medicine_warning,
        suggestions=suggestions,
    )


# ---------------------------------------------------------------------------
# Medicine Reminders
# ---------------------------------------------------------------------------


@app.route("/reminders", methods=["GET", "POST"])
@login_required
def reminders():
    user_id = session["user_id"]

    if request.method == "POST":
        if not validate_csrf():
            flash("Security check failed. Please submit again.", "error")
            return redirect(url_for("reminders"))

        medicine_name = (request.form.get("medicine_name") or "").strip()
        reminder_date = (request.form.get("reminder_date") or "").strip()
        reminder_time = (request.form.get("reminder_time") or "").strip()
        frequency = (request.form.get("frequency") or "Once").strip()
        instructions = (request.form.get("instructions") or "").strip()

        allowed_freq = {"Once", "Daily", "Twice Daily", "Weekly", "As Directed by Doctor"}
        if frequency not in allowed_freq:
            frequency = "Once"

        if not medicine_name:
            flash("Medicine name is required.", "error")
            return redirect(url_for("reminders"))

        if not is_valid_iso_date(reminder_date):
            flash("Please provide a valid reminder date (YYYY-MM-DD).", "error")
            return redirect(url_for("reminders"))

        if not is_valid_time_hm(reminder_time):
            flash("Please provide a valid reminder time (HH:MM).", "error")
            return redirect(url_for("reminders"))

        if not instructions:
            flash(
                "Please enter the instructions provided by your healthcare professional.",
                "error",
            )
            return redirect(url_for("reminders"))

        conn = get_db_connection()
        try:
            conn.execute(
                """
                INSERT INTO medicine_reminders (
                    user_id, medicine_name, reminder_date, reminder_time,
                    frequency, instructions, status
                ) VALUES (?, ?, ?, ?, ?, ?, 'Pending')
                """,
                (
                    user_id,
                    medicine_name,
                    reminder_date,
                    reminder_time,
                    frequency,
                    instructions,
                ),
            )
            conn.commit()
        finally:
            conn.close()

        flash(f"Reminder created for '{medicine_name}'.", "success")
        return redirect(url_for("reminders"))

    conn = get_db_connection()
    try:
        rows = conn.execute(
            """
            SELECT * FROM medicine_reminders
            WHERE user_id = ?
            ORDER BY
                CASE WHEN status = 'Pending' THEN 0 ELSE 1 END,
                reminder_date ASC,
                reminder_time ASC
            """,
            (user_id,),
        ).fetchall()
    finally:
        conn.close()

    pending = [dict(r) for r in rows if r["status"] == "Pending"]
    completed = [dict(r) for r in rows if r["status"] == "Completed"]

    return render_template(
        "reminders.html",
        active_page="reminders",
        pending=pending,
        completed=completed,
    )


@app.route("/reminders/<int:reminder_id>/edit", methods=["POST"])
@login_required
def reminder_edit(reminder_id):
    if not validate_csrf():
        flash("Security check failed.", "error")
        return redirect(url_for("reminders"))

    medicine_name = (request.form.get("medicine_name") or "").strip()
    reminder_date = (request.form.get("reminder_date") or "").strip()
    reminder_time = (request.form.get("reminder_time") or "").strip()
    frequency = (request.form.get("frequency") or "Once").strip()
    instructions = (request.form.get("instructions") or "").strip()

    if (
        not medicine_name
        or not is_valid_iso_date(reminder_date)
        or not is_valid_time_hm(reminder_time)
        or not instructions
    ):
        flash("Please fill in all reminder fields with valid values.", "error")
        return redirect(url_for("reminders"))

    conn = get_db_connection()
    try:
        cursor = conn.execute(
            """
            UPDATE medicine_reminders
            SET medicine_name = ?,
                reminder_date = ?,
                reminder_time = ?,
                frequency = ?,
                instructions = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ? AND user_id = ?
            """,
            (
                medicine_name,
                reminder_date,
                reminder_time,
                frequency,
                instructions,
                reminder_id,
                session["user_id"],
            ),
        )
        conn.commit()
        if cursor.rowcount == 0:
            flash("Reminder not found or access denied.", "error")
        else:
            flash("Reminder updated successfully.", "success")
    finally:
        conn.close()

    return redirect(url_for("reminders"))


@app.route("/reminders/<int:reminder_id>/toggle", methods=["POST"])
@login_required
def reminder_toggle(reminder_id):
    if not validate_csrf():
        flash("Security check failed.", "error")
        return redirect(url_for("reminders"))

    conn = get_db_connection()
    try:
        row = conn.execute(
            "SELECT status FROM medicine_reminders WHERE id = ? AND user_id = ?",
            (reminder_id, session["user_id"]),
        ).fetchone()
        if not row:
            flash("Reminder not found or access denied.", "error")
            return redirect(url_for("reminders"))

        new_status = "Completed" if row["status"] == "Pending" else "Pending"
        conn.execute(
            """
            UPDATE medicine_reminders
            SET status = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ? AND user_id = ?
            """,
            (new_status, reminder_id, session["user_id"]),
        )
        conn.commit()
        flash(f"Reminder marked as {new_status}.", "success")
    finally:
        conn.close()

    return redirect(url_for("reminders"))


@app.route("/reminders/<int:reminder_id>/delete", methods=["POST"])
@login_required
def reminder_delete(reminder_id):
    if not validate_csrf():
        flash("Security check failed.", "error")
        return redirect(url_for("reminders"))

    conn = get_db_connection()
    try:
        cursor = conn.execute(
            "DELETE FROM medicine_reminders WHERE id = ? AND user_id = ?",
            (reminder_id, session["user_id"]),
        )
        conn.commit()
        if cursor.rowcount == 0:
            flash("Reminder not found or access denied.", "error")
        else:
            flash("Reminder deleted.", "success")
    finally:
        conn.close()

    return redirect(url_for("reminders"))


@app.route("/reminders/due")
@app.route("/api/reminders/due")
@login_required
def api_due_reminders():
    """Return pending reminders scheduled up to 15 minutes from now for in-app alerts."""
    raw_local_now = (request.args.get("local_now") or "").strip()
    now = None
    if raw_local_now:
        try:
            now = datetime.strptime(raw_local_now, "%Y-%m-%d %H:%M")
        except ValueError:
            now = None
    if now is None:
        now = datetime.now()

    window_end = now + timedelta(minutes=15)
    today_str = now.strftime("%Y-%m-%d")

    conn = get_db_connection()
    try:
        rows = conn.execute(
            """
            SELECT id, medicine_name, reminder_date, reminder_time, frequency, instructions
            FROM medicine_reminders
            WHERE user_id = ? AND status = 'Pending' AND reminder_date <= ?
            ORDER BY reminder_date ASC, reminder_time ASC
            """,
            (session["user_id"], today_str),
        ).fetchall()
    finally:
        conn.close()

    due = []
    for row in rows:
        try:
            sched_dt = datetime.strptime(
                f"{row['reminder_date']} {row['reminder_time']}", "%Y-%m-%d %H:%M"
            )
        except ValueError:
            continue
        if sched_dt <= window_end:
            item = dict(row)
            item["is_due_now"] = sched_dt <= now
            item["is_overdue"] = sched_dt < now - timedelta(minutes=1)
            due.append(item)

    return jsonify({"due": due})


# ---------------------------------------------------------------------------
# Voice Assistant
# ---------------------------------------------------------------------------


@app.route("/voice-assistant")
@login_required
def voice_assistant():
    user_id = session["user_id"]
    today = date.today()

    preset_text = (request.args.get("text") or "").strip()
    preset_med_id = request.args.get("medicine_id", type=int)
    preset_scan_id = request.args.get("scan_id", type=int)

    conn = get_db_connection()
    try:
        medicines = conn.execute(
            "SELECT * FROM medicines ORDER BY generic_name ASC"
        ).fetchall()
        scans = conn.execute(
            """
            SELECT * FROM medicine_scans
            WHERE user_id = ?
            ORDER BY scan_date DESC, id DESC
            """,
            (user_id,),
        ).fetchall()
        interactions = conn.execute(
            "SELECT * FROM medicine_interactions ORDER BY severity ASC, medicine_a ASC"
        ).fetchall()
    finally:
        conn.close()

    enriched_scans = []
    for s in scans:
        d = dict(s)
        d["expiry_info"] = calculate_expiry_status(s["expiry_date"], reference_date=today)
        enriched_scans.append(d)

    if not preset_text and preset_med_id:
        for m in medicines:
            if m["id"] == preset_med_id:
                preset_text = (
                    f"Medicine Information for {m['generic_name']}, brand reference {m['brand_name']}. "
                    f"Active ingredients: {m['active_ingredients']}. "
                    f"Strength and form: {m['strength']}, {m['dosage_form']}. "
                    f"General uses: {m['uses']} "
                    f"Warnings and precautions: {m['warnings']} "
                    f"Storage instructions: {m['storage_instructions']}"
                )
                break

    if not preset_text and preset_scan_id:
        for s in enriched_scans:
            if s["id"] == preset_scan_id:
                exp = s["expiry_info"]
                preset_text = (
                    f"Saved medicine record for {s['medicine_name']}. "
                    f"Batch number: {s['batch_number'] or 'not recorded'}. "
                    f"Expiry date: {s['expiry_date'] or 'not available'}. "
                    f"Expiry status: {exp['status']}. {exp['message']}"
                )
                break

    return render_template(
        "voice_assistant.html",
        active_page="voice_assistant",
        medicines=[dict(m) for m in medicines],
        scans=enriched_scans,
        interactions=[dict(i) for i in interactions],
        preset_text=preset_text,
    )


@app.route("/voice-assistant/translate", methods=["POST"])
@login_required
def voice_assistant_translate():
    """Translate loaded medicine information into the user's selected language."""
    if not validate_csrf():
        return jsonify({"ok": False, "error": "Invalid CSRF token."}), 403

    payload = request.get_json(silent=True) or {}
    text = (payload.get("text") or "").strip()
    lang = normalize_lang_code(payload.get("lang") or "en")
    if not text:
        return jsonify({"ok": True, "translated_text": "", "lang": lang})

    translated = translate_medicine_text(text, target_lang=lang)
    return jsonify(
        {
            "ok": True,
            "translated_text": translated,
            "lang": lang,
            "translated": (lang == "en") or (translated.strip() != text.strip()),
        }
    )


@app.route("/voice-assistant/tts", methods=["POST"])
@login_required
def voice_assistant_tts():
    """Return MP3 speech audio in the selected language when browser TTS lacks a voice."""
    if not validate_csrf():
        return jsonify({"ok": False, "error": "Invalid CSRF token."}), 403

    payload = request.get_json(silent=True) or {}
    text = (payload.get("text") or "").strip()
    lang = normalize_lang_code(payload.get("lang") or "en")
    if not text:
        return jsonify({"ok": False, "error": "No text provided."}), 400

    audio_bytes = synthesize_speech_audio(text, target_lang=lang)
    if not audio_bytes:
        return jsonify({"ok": False, "error": "Unable to synthesize speech audio."}), 502

    return Response(audio_bytes, mimetype="audio/mpeg")


# ---------------------------------------------------------------------------
# Medicine History (Personal Records)
# ---------------------------------------------------------------------------


def _cleanup_image_if_unused(conn, filename):
    """Remove uploaded image file if no remaining scan record references it."""
    if not filename:
        return
    safe_name = os.path.basename(filename)
    remaining = conn.execute(
        "SELECT COUNT(*) FROM medicine_scans WHERE image_filename = ?", (safe_name,)
    ).fetchone()[0]
    if remaining == 0:
        path = os.path.join(app.config["UPLOAD_FOLDER"], safe_name)
        if os.path.isfile(path):
            try:
                os.remove(path)
            except OSError:
                pass
        if is_supabase_storage_enabled():
            delete_scan_from_supabase(safe_name)


@app.route("/history")
@login_required
def history():
    user_id = session["user_id"]
    query = (request.args.get("q") or "").strip()
    today = date.today()

    conn = get_db_connection()
    try:
        if query:
            like_q = f"%{query}%"
            rows = conn.execute(
                """
                SELECT * FROM medicine_scans
                WHERE user_id = ?
                  AND (
                    LOWER(medicine_name) LIKE LOWER(?)
                    OR LOWER(generic_name) LIKE LOWER(?)
                    OR LOWER(batch_number) LIKE LOWER(?)
                    OR LOWER(manufacturer) LIKE LOWER(?)
                    OR LOWER(notes) LIKE LOWER(?)
                  )
                ORDER BY scan_date DESC, id DESC
                """,
                (user_id, like_q, like_q, like_q, like_q, like_q),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT * FROM medicine_scans
                WHERE user_id = ?
                ORDER BY scan_date DESC, id DESC
                """,
                (user_id,),
            ).fetchall()
    finally:
        conn.close()

    records = []
    for r in rows:
        item = dict(r)
        item["expiry_info"] = calculate_expiry_status(
            r["expiry_date"], reference_date=today
        )
        records.append(item)

    return render_template(
        "history.html",
        active_page="history",
        records=records,
        query=query,
    )


@app.route("/history/<int:scan_id>")
@login_required
def history_detail(scan_id):
    conn = get_db_connection()
    try:
        row = conn.execute(
            "SELECT * FROM medicine_scans WHERE id = ? AND user_id = ?",
            (scan_id, session["user_id"]),
        ).fetchone()
    finally:
        conn.close()

    if not row:
        flash("Medicine record not found or access denied.", "error")
        return redirect(url_for("history"))

    record = dict(row)
    record["expiry_info"] = calculate_expiry_status(record["expiry_date"])

    return render_template(
        "history_detail.html",
        active_page="history",
        record=record,
    )


@app.route("/history/<int:scan_id>/edit", methods=["POST"])
@login_required
def history_edit(scan_id):
    if not validate_csrf():
        flash("Security check failed.", "error")
        return redirect(url_for("history_detail", scan_id=scan_id))

    medicine_name = (request.form.get("medicine_name") or "").strip()
    generic_name = (request.form.get("generic_name") or "").strip()
    manufacturer = (request.form.get("manufacturer") or "").strip()
    batch_number = (request.form.get("batch_number") or "").strip()
    manufacturing_date = (request.form.get("manufacturing_date") or "").strip()
    expiry_date = (request.form.get("expiry_date") or "").strip()
    notes = (request.form.get("notes") or "").strip()

    if not medicine_name:
        flash("Medicine name cannot be empty.", "error")
        return redirect(url_for("history_detail", scan_id=scan_id))

    if manufacturing_date and not is_valid_iso_date(manufacturing_date):
        flash("Manufacturing date must be valid (YYYY-MM-DD).", "error")
        return redirect(url_for("history_detail", scan_id=scan_id))

    if expiry_date and not is_valid_iso_date(expiry_date):
        flash("Expiry date must be valid (YYYY-MM-DD).", "error")
        return redirect(url_for("history_detail", scan_id=scan_id))

    conn = get_db_connection()
    try:
        cursor = conn.execute(
            """
            UPDATE medicine_scans
            SET medicine_name = ?,
                generic_name = ?,
                manufacturer = ?,
                batch_number = ?,
                manufacturing_date = ?,
                expiry_date = ?,
                notes = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ? AND user_id = ?
            """,
            (
                medicine_name,
                generic_name,
                manufacturer,
                batch_number,
                manufacturing_date,
                expiry_date,
                notes,
                scan_id,
                session["user_id"],
            ),
        )
        conn.commit()
        if cursor.rowcount == 0:
            flash("Record not found or access denied.", "error")
            return redirect(url_for("history"))
    finally:
        conn.close()

    flash("Saved medicine record updated successfully.", "success")
    return redirect(url_for("history_detail", scan_id=scan_id))


@app.route("/history/<int:scan_id>/delete", methods=["POST"])
@login_required
def history_delete(scan_id):
    if not validate_csrf():
        flash("Security check failed.", "error")
        return redirect(url_for("history"))

    conn = get_db_connection()
    try:
        row = conn.execute(
            "SELECT image_filename FROM medicine_scans WHERE id = ? AND user_id = ?",
            (scan_id, session["user_id"]),
        ).fetchone()
        if not row:
            flash("Record not found or access denied.", "error")
            return redirect(url_for("history"))

        conn.execute(
            "DELETE FROM medicine_scans WHERE id = ? AND user_id = ?",
            (scan_id, session["user_id"]),
        )
        conn.commit()
        _cleanup_image_if_unused(conn, row["image_filename"])
    finally:
        conn.close()

    flash("Medicine record deleted from your history.", "success")
    return redirect(url_for("history"))


# ---------------------------------------------------------------------------
# Profile / Settings
# ---------------------------------------------------------------------------


@app.route("/profile")
@login_required
def profile():
    user_id = session["user_id"]
    conn = get_db_connection()
    try:
        user = conn.execute(
            """
            SELECT u.id, u.full_name, u.email, u.phone, u.emergency_contact, u.created_at,
                   (SELECT COUNT(*) FROM medicine_scans s WHERE s.user_id = u.id) AS scans_count,
                   (SELECT COUNT(*) FROM medicine_reminders r WHERE r.user_id = u.id) AS reminders_count
            FROM users u
            WHERE u.id = ?
            """,
            (user_id,),
        ).fetchone()
    finally:
        conn.close()

    if not user:
        session.clear()
        return redirect(url_for("login"))

    scans_count = user["scans_count"]
    reminders_count = user["reminders_count"]

    return render_template(
        "profile.html",
        active_page="profile",
        user=dict(user),
        scans_count=scans_count,
        reminders_count=reminders_count,
    )


@app.route("/profile/update", methods=["POST"])
@login_required
def profile_update():
    if not validate_csrf():
        flash("Security check failed.", "error")
        return redirect(url_for("profile"))

    full_name = (request.form.get("full_name") or "").strip()
    phone = (request.form.get("phone") or "").strip()
    emergency_contact = (request.form.get("emergency_contact") or "").strip()

    if not full_name or len(full_name) < 2:
        flash("Full name must be at least 2 characters.", "error")
        return redirect(url_for("profile"))

    conn = get_db_connection()
    try:
        conn.execute(
            """
            UPDATE users
            SET full_name = ?, phone = ?, emergency_contact = ?
            WHERE id = ?
            """,
            (full_name, phone, emergency_contact, session["user_id"]),
        )
        conn.commit()
    finally:
        conn.close()

    session["user_name"] = full_name
    flash("Profile details updated successfully.", "success")
    return redirect(url_for("profile"))


@app.route("/profile/password", methods=["POST"])
@login_required
def profile_password():
    if not validate_csrf():
        flash("Security check failed.", "error")
        return redirect(url_for("profile"))

    current_password = request.form.get("current_password") or ""
    new_password = request.form.get("new_password") or ""
    confirm_password = request.form.get("confirm_password") or ""

    if len(new_password) < 6:
        flash("New password must be at least 6 characters long.", "error")
        return redirect(url_for("profile"))

    if new_password != confirm_password:
        flash("New passwords do not match.", "error")
        return redirect(url_for("profile"))

    conn = get_db_connection()
    try:
        user = conn.execute(
            "SELECT password_hash FROM users WHERE id = ?", (session["user_id"],)
        ).fetchone()
        if not user or not check_password_hash(
            user["password_hash"], current_password
        ):
            flash("Current password is incorrect.", "error")
            return redirect(url_for("profile"))

        new_hash = generate_password_hash(new_password)
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (new_hash, session["user_id"]),
        )
        conn.commit()
    finally:
        conn.close()

    flash("Password changed successfully.", "success")
    return redirect(url_for("profile"))


# ---------------------------------------------------------------------------
# Separate & Secure Administrator Portal
# ---------------------------------------------------------------------------


@app.route("/admin")
def admin_index():
    if "admin_id" in session:
        return redirect(url_for("admin_dashboard"))
    return redirect(url_for("admin_login"))


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if "admin_id" in session:
        return redirect(url_for("admin_dashboard"))

    email_val = ""
    if request.method == "POST":
        if not validate_csrf():
            flash("Security check failed. Please submit the form again.", "error")
            return redirect(url_for("admin_login"))

        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        email_val = email

        if not email or not password:
            flash("Please enter both administrator email and password.", "error")
            return render_template("admin/login.html", email_val=email_val)

        conn = get_db_connection()
        try:
            admin_user = conn.execute(
                "SELECT id, full_name, email, password_hash FROM admins WHERE LOWER(email) = ?",
                (email,),
            ).fetchone()
        finally:
            conn.close()

        if not admin_user or not check_password_hash(
            admin_user["password_hash"], password
        ):
            flash("Invalid administrator credentials.", "error")
            return render_template("admin/login.html", email_val=email_val)

        # Isolate admin session completely from any standard user session
        session.clear()
        session["admin_id"] = admin_user["id"]
        session["admin_name"] = admin_user["full_name"]
        session["admin_email"] = admin_user["email"]
        generate_csrf_token()

        flash("Signed in to the Administrator Portal.", "success")
        return redirect(url_for("admin_dashboard"))

    return render_template("admin/login.html", email_val=email_val)


@app.route("/admin/logout", methods=["POST", "GET"])
def admin_logout():
    session.clear()
    flash("Administrator signed out securely.", "success")
    return redirect(url_for("admin_login"))


@app.route("/admin/dashboard")
@admin_required
def admin_dashboard():
    today = date.today()
    conn = get_db_connection()
    try:
        counts_row = conn.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM users) AS total_users,
                (SELECT COUNT(*) FROM medicines) AS total_medicines,
                (SELECT COUNT(*) FROM medicine_interactions) AS total_interactions,
                (SELECT COUNT(*) FROM medicine_scans) AS total_scans,
                (SELECT COUNT(*) FROM medicine_reminders WHERE status = 'Pending') AS active_reminders
            """
        ).fetchone()

        grouped_expiry_rows = conn.execute(
            "SELECT expiry_date, COUNT(*) AS cnt FROM medicine_scans GROUP BY expiry_date"
        ).fetchall()

        recent_users = conn.execute(
            """
            SELECT u.id, u.full_name, u.email, u.created_at,
                   (SELECT COUNT(*) FROM medicine_scans s WHERE s.user_id = u.id) AS scan_count
            FROM users u
            ORDER BY u.created_at DESC, u.id DESC
            LIMIT 6
            """
        ).fetchall()

        recent_medicines = conn.execute(
            """
            SELECT id, generic_name, brand_name, dosage_form, source_reference
            FROM medicines
            ORDER BY id DESC
            LIMIT 5
            """
        ).fetchall()
    finally:
        conn.close()

    total_users = counts_row["total_users"]
    total_medicines = counts_row["total_medicines"]
    total_interactions = counts_row["total_interactions"]
    total_scans = counts_row["total_scans"]
    active_reminders = counts_row["active_reminders"]

    expired_count = 0
    expiring_soon_count = 0
    not_expired_count = 0
    no_date_count = 0
    for row in grouped_expiry_rows:
        status = calculate_expiry_status(row["expiry_date"], reference_date=today)[
            "status"
        ]
        bucket_count = row["cnt"]
        if status == "Expired":
            expired_count += bucket_count
        elif status == "Expiring Soon":
            expiring_soon_count += bucket_count
        elif status == "Not Expired":
            not_expired_count += bucket_count
        else:
            no_date_count += bucket_count

    stats = {
        "total_users": total_users,
        "total_medicines": total_medicines,
        "total_interactions": total_interactions,
        "total_scans": total_scans,
        "active_reminders": active_reminders,
        "expired_count": expired_count,
        "expiring_soon_count": expiring_soon_count,
        "not_expired_count": not_expired_count,
        "no_date_count": no_date_count,
    }

    return render_template(
        "admin/dashboard.html",
        active_admin_page="dashboard",
        stats=stats,
        recent_users=[dict(u) for u in recent_users],
        recent_medicines=[dict(m) for m in recent_medicines],
    )


@app.route("/admin/medicines")
@admin_required
def admin_medicines():
    query = (request.args.get("q") or "").strip()
    conn = get_db_connection()
    try:
        if query:
            like_q = f"%{query}%"
            rows = conn.execute(
                """
                SELECT * FROM medicines
                WHERE LOWER(brand_name) LIKE LOWER(?)
                   OR LOWER(generic_name) LIKE LOWER(?)
                   OR LOWER(active_ingredients) LIKE LOWER(?)
                ORDER BY id DESC
                """,
                (like_q, like_q, like_q),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM medicines ORDER BY id DESC"
            ).fetchall()
    finally:
        conn.close()

    return render_template(
        "admin/medicines.html",
        active_admin_page="medicines",
        medicines=[dict(r) for r in rows],
        query=query,
    )


@app.route("/admin/medicines/add", methods=["POST"])
@admin_required
def admin_medicine_add():
    if not validate_csrf():
        flash("Security check failed.", "error")
        return redirect(url_for("admin_medicines"))

    brand_name = (request.form.get("brand_name") or "").strip()
    generic_name = (request.form.get("generic_name") or "").strip()
    active_ingredients = (request.form.get("active_ingredients") or "").strip()
    strength = (request.form.get("strength") or "").strip()
    dosage_form = (request.form.get("dosage_form") or "").strip()
    manufacturer = (request.form.get("manufacturer") or "").strip()
    uses = (request.form.get("uses") or "").strip()
    warnings = (request.form.get("warnings") or "").strip()
    storage_instructions = (request.form.get("storage_instructions") or "").strip()
    source_reference = (request.form.get("source_reference") or "").strip()

    required_vals = [
        brand_name,
        generic_name,
        active_ingredients,
        strength,
        dosage_form,
        uses,
        warnings,
        storage_instructions,
        source_reference,
    ]
    if any(not v for v in required_vals):
        flash("All required medicine reference fields and source citation must be filled.", "error")
        return redirect(url_for("admin_medicines"))

    conn = get_db_connection()
    try:
        conn.execute(
            """
            INSERT INTO medicines (
                brand_name, generic_name, active_ingredients, strength,
                dosage_form, manufacturer, uses, warnings,
                storage_instructions, source_reference, is_sample
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
            """,
            (
                brand_name,
                generic_name,
                active_ingredients,
                strength,
                dosage_form,
                manufacturer,
                uses,
                warnings,
                storage_instructions,
                source_reference,
            ),
        )
        conn.commit()
    finally:
        conn.close()

    flash(f"Verified medicine '{generic_name}' added to reference database.", "success")
    return redirect(url_for("admin_medicines"))


@app.route("/admin/medicines/<int:med_id>/edit", methods=["POST"])
@admin_required
def admin_medicine_edit(med_id):
    if not validate_csrf():
        flash("Security check failed.", "error")
        return redirect(url_for("admin_medicines"))

    brand_name = (request.form.get("brand_name") or "").strip()
    generic_name = (request.form.get("generic_name") or "").strip()
    active_ingredients = (request.form.get("active_ingredients") or "").strip()
    strength = (request.form.get("strength") or "").strip()
    dosage_form = (request.form.get("dosage_form") or "").strip()
    manufacturer = (request.form.get("manufacturer") or "").strip()
    uses = (request.form.get("uses") or "").strip()
    warnings = (request.form.get("warnings") or "").strip()
    storage_instructions = (request.form.get("storage_instructions") or "").strip()
    source_reference = (request.form.get("source_reference") or "").strip()

    if any(
        not v
        for v in [
            brand_name,
            generic_name,
            active_ingredients,
            strength,
            dosage_form,
            uses,
            warnings,
            storage_instructions,
            source_reference,
        ]
    ):
        flash("All required fields must be completed.", "error")
        return redirect(url_for("admin_medicines"))

    conn = get_db_connection()
    try:
        cursor = conn.execute(
            """
            UPDATE medicines
            SET brand_name = ?, generic_name = ?, active_ingredients = ?,
                strength = ?, dosage_form = ?, manufacturer = ?, uses = ?,
                warnings = ?, storage_instructions = ?, source_reference = ?
            WHERE id = ?
            """,
            (
                brand_name,
                generic_name,
                active_ingredients,
                strength,
                dosage_form,
                manufacturer,
                uses,
                warnings,
                storage_instructions,
                source_reference,
                med_id,
            ),
        )
        conn.commit()
        if cursor.rowcount == 0:
            flash("Medicine entry not found.", "error")
        else:
            flash(f"Medicine entry '{generic_name}' updated.", "success")
    finally:
        conn.close()

    return redirect(url_for("admin_medicines"))


@app.route("/admin/medicines/<int:med_id>/delete", methods=["POST"])
@admin_required
def admin_medicine_delete(med_id):
    if not validate_csrf():
        flash("Security check failed.", "error")
        return redirect(url_for("admin_medicines"))

    conn = get_db_connection()
    try:
        cursor = conn.execute("DELETE FROM medicines WHERE id = ?", (med_id,))
        conn.commit()
        if cursor.rowcount == 0:
            flash("Medicine entry not found.", "error")
        else:
            flash("Medicine entry removed from reference database.", "success")
    finally:
        conn.close()

    return redirect(url_for("admin_medicines"))


@app.route("/admin/interactions")
@admin_required
def admin_interactions():
    query = (request.args.get("q") or "").strip()
    conn = get_db_connection()
    try:
        if query:
            like_q = f"%{query}%"
            rows = conn.execute(
                """
                SELECT * FROM medicine_interactions
                WHERE LOWER(medicine_a) LIKE LOWER(?)
                   OR LOWER(medicine_b) LIKE LOWER(?)
                   OR LOWER(severity) LIKE LOWER(?)
                ORDER BY id DESC
                """,
                (like_q, like_q, like_q),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM medicine_interactions ORDER BY id DESC"
            ).fetchall()
    finally:
        conn.close()

    return render_template(
        "admin/interactions.html",
        active_admin_page="interactions",
        interactions=[dict(r) for r in rows],
        query=query,
    )


@app.route("/admin/interactions/add", methods=["POST"])
@admin_required
def admin_interaction_add():
    if not validate_csrf():
        flash("Security check failed.", "error")
        return redirect(url_for("admin_interactions"))

    medicine_a = (request.form.get("medicine_a") or "").strip()
    medicine_b = (request.form.get("medicine_b") or "").strip()
    severity = (request.form.get("severity") or "").strip()
    explanation = (request.form.get("explanation") or "").strip()
    source = (request.form.get("source") or "").strip()

    if severity not in {"Major", "Moderate", "Minor"}:
        flash("Severity must be Major, Moderate, or Minor.", "error")
        return redirect(url_for("admin_interactions"))

    if not medicine_a or not medicine_b or not explanation or not source:
        flash("All interaction fields and source reference are required.", "error")
        return redirect(url_for("admin_interactions"))

    conn = get_db_connection()
    try:
        conn.execute(
            """
            INSERT INTO medicine_interactions (
                medicine_a, medicine_b, severity, explanation, source
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (medicine_a, medicine_b, severity, explanation, source),
        )
        conn.commit()
    finally:
        conn.close()

    flash(f"Verified interaction '{medicine_a} + {medicine_b}' added.", "success")
    return redirect(url_for("admin_interactions"))


@app.route("/admin/interactions/<int:inter_id>/edit", methods=["POST"])
@admin_required
def admin_interaction_edit(inter_id):
    if not validate_csrf():
        flash("Security check failed.", "error")
        return redirect(url_for("admin_interactions"))

    medicine_a = (request.form.get("medicine_a") or "").strip()
    medicine_b = (request.form.get("medicine_b") or "").strip()
    severity = (request.form.get("severity") or "").strip()
    explanation = (request.form.get("explanation") or "").strip()
    source = (request.form.get("source") or "").strip()

    if (
        severity not in {"Major", "Moderate", "Minor"}
        or not medicine_a
        or not medicine_b
        or not explanation
        or not source
    ):
        flash("Please provide valid interaction details and source.", "error")
        return redirect(url_for("admin_interactions"))

    conn = get_db_connection()
    try:
        cursor = conn.execute(
            """
            UPDATE medicine_interactions
            SET medicine_a = ?, medicine_b = ?, severity = ?, explanation = ?, source = ?
            WHERE id = ?
            """,
            (medicine_a, medicine_b, severity, explanation, source, inter_id),
        )
        conn.commit()
        if cursor.rowcount == 0:
            flash("Interaction record not found.", "error")
        else:
            flash("Interaction record updated.", "success")
    finally:
        conn.close()

    return redirect(url_for("admin_interactions"))


@app.route("/admin/interactions/<int:inter_id>/delete", methods=["POST"])
@admin_required
def admin_interaction_delete(inter_id):
    if not validate_csrf():
        flash("Security check failed.", "error")
        return redirect(url_for("admin_interactions"))

    conn = get_db_connection()
    try:
        cursor = conn.execute(
            "DELETE FROM medicine_interactions WHERE id = ?", (inter_id,)
        )
        conn.commit()
        if cursor.rowcount == 0:
            flash("Interaction record not found.", "error")
        else:
            flash("Interaction record removed.", "success")
    finally:
        conn.close()

    return redirect(url_for("admin_interactions"))


@app.route("/admin/users")
@admin_required
def admin_users():
    query = (request.args.get("q") or "").strip()
    conn = get_db_connection()
    try:
        if query:
            like_q = f"%{query}%"
            rows = conn.execute(
                """
                SELECT u.id, u.full_name, u.email, u.phone, u.created_at,
                       COALESCE(sc.scan_count, 0) AS scan_count,
                       COALESCE(rc.reminder_count, 0) AS reminder_count
                FROM users u
                LEFT JOIN (
                    SELECT user_id, COUNT(*) AS scan_count
                    FROM medicine_scans
                    GROUP BY user_id
                ) sc ON sc.user_id = u.id
                LEFT JOIN (
                    SELECT user_id, COUNT(*) AS reminder_count
                    FROM medicine_reminders
                    GROUP BY user_id
                ) rc ON rc.user_id = u.id
                WHERE LOWER(u.full_name) LIKE LOWER(?)
                   OR LOWER(u.email) LIKE LOWER(?)
                ORDER BY u.created_at DESC, u.id DESC
                """,
                (like_q, like_q),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT u.id, u.full_name, u.email, u.phone, u.created_at,
                       COALESCE(sc.scan_count, 0) AS scan_count,
                       COALESCE(rc.reminder_count, 0) AS reminder_count
                FROM users u
                LEFT JOIN (
                    SELECT user_id, COUNT(*) AS scan_count
                    FROM medicine_scans
                    GROUP BY user_id
                ) sc ON sc.user_id = u.id
                LEFT JOIN (
                    SELECT user_id, COUNT(*) AS reminder_count
                    FROM medicine_reminders
                    GROUP BY user_id
                ) rc ON rc.user_id = u.id
                ORDER BY u.created_at DESC, u.id DESC
                """
            ).fetchall()
    finally:
        conn.close()

    return render_template(
        "admin/users.html",
        active_admin_page="users",
        users=[dict(r) for r in rows],
        query=query,
    )


@app.route("/admin/settings")
@admin_required
def admin_settings():
    conn = get_db_connection()
    try:
        admin_user = conn.execute(
            "SELECT id, full_name, email, created_at, updated_at FROM admins WHERE id = ?",
            (session["admin_id"],),
        ).fetchone()
    finally:
        conn.close()

    return render_template(
        "admin/settings.html",
        active_admin_page="settings",
        admin_user=dict(admin_user),
    )


@app.route("/admin/settings/profile", methods=["POST"])
@admin_required
def admin_profile_update():
    if not validate_csrf():
        flash("Security check failed.", "error")
        return redirect(url_for("admin_settings"))

    full_name = (request.form.get("full_name") or "").strip()
    if not full_name or len(full_name) < 2:
        flash("Administrator display name must be at least 2 characters.", "error")
        return redirect(url_for("admin_settings"))

    conn = get_db_connection()
    try:
        conn.execute(
            """
            UPDATE admins
            SET full_name = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (full_name, session["admin_id"]),
        )
        conn.commit()
    finally:
        conn.close()

    session["admin_name"] = full_name
    flash("Administrator profile updated.", "success")
    return redirect(url_for("admin_settings"))


@app.route("/admin/settings/password", methods=["POST"])
@admin_required
def admin_password_change():
    if not validate_csrf():
        flash("Security check failed.", "error")
        return redirect(url_for("admin_settings"))

    current_password = request.form.get("current_password") or ""
    new_password = request.form.get("new_password") or ""
    confirm_password = request.form.get("confirm_password") or ""

    if len(new_password) < 8:
        flash("New administrator password must be at least 8 characters long.", "error")
        return redirect(url_for("admin_settings"))

    if new_password != confirm_password:
        flash("New passwords do not match.", "error")
        return redirect(url_for("admin_settings"))

    if current_password == new_password:
        flash("New password must be different from your current password.", "error")
        return redirect(url_for("admin_settings"))

    conn = get_db_connection()
    try:
        admin_user = conn.execute(
            "SELECT password_hash FROM admins WHERE id = ?",
            (session["admin_id"],),
        ).fetchone()
        if not admin_user or not check_password_hash(
            admin_user["password_hash"], current_password
        ):
            flash("Current administrator password is incorrect.", "error")
            return redirect(url_for("admin_settings"))

        new_hash = generate_password_hash(new_password)
        conn.execute(
            """
            UPDATE admins
            SET password_hash = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (new_hash, session["admin_id"]),
        )
        conn.commit()
        clear_admin_bootstrap_file()
    finally:
        conn.close()

    flash("Administrator password changed securely.", "success")
    return redirect(url_for("admin_settings"))


if __name__ == "__main__":
    app.run(debug=False, host="127.0.0.1", port=5000)
