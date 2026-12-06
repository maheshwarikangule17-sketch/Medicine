import os
import re
import secrets
import sqlite3
import threading
from datetime import date, datetime

from werkzeug.security import generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
IS_VERCEL = bool(os.environ.get("VERCEL"))
DB_DIR = "/tmp/smart_med_db" if IS_VERCEL else os.path.join(BASE_DIR, "database")
DB_PATH = os.path.join(DB_DIR, "medicine.db")
ADMIN_EMAIL = "admin@smartmedicine.com"
ADMIN_BOOTSTRAP_FILE = ".admin_bootstrap_password"

_PG_POOL_LOCK = threading.Lock()
_PG_POOL = None
_PG_POOL_URL = ""


def _load_local_env():
    """Load key=value pairs from a local .env file without overriding real env vars."""
    if IS_VERCEL:
        return
    env_path = os.path.join(BASE_DIR, ".env")
    if not os.path.isfile(env_path):
        return
    try:
        with open(env_path, "r", encoding="utf-8") as fh:
            for raw_line in fh:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                if line.startswith("export "):
                    line = line[len("export ") :].strip()
                key, value = line.split("=", 1)
                key = key.strip()
                value = value.strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                    value = value[1:-1]
                if key:
                    os.environ.setdefault(key, value)
    except OSError:
        pass


_load_local_env()


def get_database_url():
    """Return configured PostgreSQL/Supabase connection string, or empty string for SQLite."""
    raw_url = (
        os.environ.get("DATABASE_URL")
        or os.environ.get("SUPABASE_DB_URL")
        or ""
    ).strip()
    if not raw_url:
        return ""
    if "[YOUR-DATABASE-PASSWORD]" in raw_url:
        raise RuntimeError(
            "DATABASE_URL still contains the placeholder '[YOUR-DATABASE-PASSWORD]'. "
            "Replace it with your actual Supabase database password."
        )
    if raw_url.startswith("postgres://"):
        raw_url = "postgresql://" + raw_url[len("postgres://") :]
    if (
        "sslmode=" not in raw_url
        and "localhost" not in raw_url
        and "127.0.0.1" not in raw_url
    ):
        sep = "&" if "?" in raw_url else "?"
        raw_url = f"{raw_url}{sep}sslmode=require"
    return raw_url


def use_postgres():
    """Return True when a Supabase/PostgreSQL DATABASE_URL is configured."""
    return bool(get_database_url())


def _sqlite_to_pg_sql(sql):
    """Convert SQLite '?' placeholders outside single-quoted literals to PostgreSQL '%s'."""
    out = []
    in_string = False
    i = 0
    length = len(sql)
    while i < length:
        ch = sql[i]
        if ch == "'":
            out.append(ch)
            if in_string and i + 1 < length and sql[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_string = not in_string
        elif ch == "?" and not in_string:
            out.append("%s")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


class CompatRow(dict):
    """Dictionary row supporting both column-name and integer-index access like sqlite3.Row."""

    def __init__(self, row_dict):
        normalized = {}
        for key, value in row_dict.items():
            if isinstance(value, datetime):
                normalized[key] = value.strftime("%Y-%m-%d %H:%M:%S")
            elif isinstance(value, date):
                normalized[key] = value.strftime("%Y-%m-%d")
            else:
                normalized[key] = value
        super().__init__(normalized)

    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


class PgCursorWrapper:
    """Cursor wrapper translating SQLite-style queries and rows to psycopg2."""

    def __init__(self, cursor):
        self._cursor = cursor
        self.lastrowid = None

    def execute(self, sql, params=None):
        pg_sql = _sqlite_to_pg_sql(sql)
        is_insert = bool(re.match(r"^\s*INSERT\s+INTO\s+", pg_sql, re.IGNORECASE))
        has_returning = "RETURNING" in pg_sql.upper()

        if is_insert and not has_returning:
            exec_sql = pg_sql.rstrip().rstrip(";") + " RETURNING id"
            if params is not None:
                self._cursor.execute(exec_sql, params)
            else:
                self._cursor.execute(exec_sql)
            row = self._cursor.fetchone()
            self.lastrowid = row["id"] if row else None
        else:
            if params is not None:
                self._cursor.execute(pg_sql, params)
            else:
                self._cursor.execute(pg_sql)
            self.lastrowid = None
        return self

    def executemany(self, sql, seq_of_params):
        pg_sql = _sqlite_to_pg_sql(sql)
        self._cursor.executemany(pg_sql, seq_of_params)
        self.lastrowid = None
        return self

    def fetchone(self):
        row = self._cursor.fetchone()
        return CompatRow(row) if row is not None else None

    def fetchall(self):
        return [CompatRow(row) for row in self._cursor.fetchall()]

    @property
    def rowcount(self):
        return self._cursor.rowcount

    @property
    def description(self):
        return self._cursor.description

    def close(self):
        self._cursor.close()


class PgConnectionWrapper:
    """Connection wrapper giving psycopg2 a sqlite3.Connection-compatible interface with pooling."""

    def __init__(self, conn, cursor_factory, pool=None):
        self._conn = conn
        self._cursor_factory = cursor_factory
        self._pool = pool
        self._released = False

    def cursor(self):
        return PgCursorWrapper(self._conn.cursor(cursor_factory=self._cursor_factory))

    def execute(self, sql, params=None):
        cur = self.cursor()
        cur.execute(sql, params)
        return cur

    def executemany(self, sql, seq_of_params):
        cur = self.cursor()
        cur.executemany(sql, seq_of_params)
        return cur

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        if self._released:
            return
        self._released = True
        if self._pool is not None:
            try:
                if not self._conn.closed:
                    self._conn.rollback()
            except Exception:
                pass
            self._pool.putconn(self._conn, close=bool(getattr(self._conn, "closed", 0)))
        else:
            self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_type:
            self.rollback()
        else:
            self.commit()
        self.close()


def _get_pg_pool(db_url):
    """Return a lazily initialized ThreadedConnectionPool for Supabase/PostgreSQL."""
    global _PG_POOL, _PG_POOL_URL
    with _PG_POOL_LOCK:
        if _PG_POOL is not None and _PG_POOL_URL == db_url:
            return _PG_POOL
        if _PG_POOL is not None:
            try:
                _PG_POOL.closeall()
            except Exception:
                pass
            _PG_POOL = None

        try:
            from psycopg2.pool import ThreadedConnectionPool
        except ImportError as exc:
            raise RuntimeError(
                "DATABASE_URL is set, but psycopg2-binary is not installed."
            ) from exc

        default_max = 5 if IS_VERCEL else 10
        try:
            max_conns = max(2, int(os.environ.get("PG_POOL_MAX", str(default_max))))
        except ValueError:
            max_conns = default_max

        _PG_POOL = ThreadedConnectionPool(
            minconn=1,
            maxconn=max_conns,
            dsn=db_url,
            connect_timeout=10,
            application_name="smart_medicine_sys",
        )
        _PG_POOL_URL = db_url
        return _PG_POOL


def get_db_connection():
    """Return a pooled PostgreSQL (Supabase) or SQLite connection with dict/index support."""
    db_url = get_database_url()
    if db_url:
        try:
            from psycopg2.extras import RealDictCursor
        except ImportError as exc:
            raise RuntimeError(
                "DATABASE_URL is set, but psycopg2-binary is not installed."
            ) from exc

        pool = _get_pg_pool(db_url)
        conn = pool.getconn()
        if getattr(conn, "closed", 0):
            pool.putconn(conn, close=True)
            conn = pool.getconn()
        return PgConnectionWrapper(conn, RealDictCursor, pool=pool)

    os.makedirs(DB_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def _create_indexes(cursor, is_pg):
    """Create B-tree, composite, partial, expression, and Postgres trigram indexes."""
    statements = [
        # Authentication & admin ordering
        "CREATE INDEX IF NOT EXISTS idx_admins_lower_email ON admins (LOWER(email));",
        "CREATE INDEX IF NOT EXISTS idx_users_created_at ON users (created_at DESC, id DESC);",
        # Foreign-key & user-scoped scans (dashboard, history, expiry tracker, file cleanup)
        "CREATE INDEX IF NOT EXISTS idx_medicine_scans_user_recent ON medicine_scans (user_id, scan_date DESC, id DESC);",
        "CREATE INDEX IF NOT EXISTS idx_medicine_scans_user_expiry ON medicine_scans (user_id, expiry_date);",
        "CREATE INDEX IF NOT EXISTS idx_medicine_scans_image_filename ON medicine_scans (image_filename) WHERE image_filename <> '';",
        # Foreign-key & reminder polling (partial composite index for pending schedule queries)
        "CREATE INDEX IF NOT EXISTS idx_medicine_reminders_user_pending ON medicine_reminders (user_id, reminder_date ASC, reminder_time ASC) WHERE status = 'Pending';",
        "CREATE INDEX IF NOT EXISTS idx_medicine_reminders_user_status_sched ON medicine_reminders (user_id, status, reminder_date ASC, reminder_time ASC);",
        # Verified reference table ordering
        "CREATE INDEX IF NOT EXISTS idx_medicines_generic_name ON medicines (generic_name ASC);",
    ]
    for stmt in statements:
        cursor.execute(stmt)

    if not is_pg:
        return

    # Enable pg_trgm + GIN indexes for fast case-insensitive LIKE '%query%' searches in Postgres
    pg_trgm_statements = [
        "CREATE EXTENSION IF NOT EXISTS pg_trgm;",
        "CREATE INDEX IF NOT EXISTS idx_medicines_brand_trgm ON medicines USING GIN (LOWER(brand_name) gin_trgm_ops);",
        "CREATE INDEX IF NOT EXISTS idx_medicines_generic_trgm ON medicines USING GIN (LOWER(generic_name) gin_trgm_ops);",
        "CREATE INDEX IF NOT EXISTS idx_medicines_ingredients_trgm ON medicines USING GIN (LOWER(active_ingredients) gin_trgm_ops);",
        "CREATE INDEX IF NOT EXISTS idx_medicine_scans_name_trgm ON medicine_scans USING GIN (LOWER(medicine_name) gin_trgm_ops);",
        "CREATE INDEX IF NOT EXISTS idx_medicine_scans_generic_trgm ON medicine_scans USING GIN (LOWER(generic_name) gin_trgm_ops);",
        "CREATE INDEX IF NOT EXISTS idx_interactions_med_a_trgm ON medicine_interactions USING GIN (LOWER(medicine_a) gin_trgm_ops);",
        "CREATE INDEX IF NOT EXISTS idx_interactions_med_b_trgm ON medicine_interactions USING GIN (LOWER(medicine_b) gin_trgm_ops);",
        "CREATE INDEX IF NOT EXISTS idx_users_name_trgm ON users USING GIN (LOWER(full_name) gin_trgm_ops);",
        "CREATE INDEX IF NOT EXISTS idx_users_email_trgm ON users USING GIN (LOWER(email) gin_trgm_ops);",
    ]
    for idx, stmt in enumerate(pg_trgm_statements):
        sp = f"sp_trgm_{idx}"
        try:
            cursor.execute(f"SAVEPOINT {sp};")
            cursor.execute(stmt)
            cursor.execute(f"RELEASE SAVEPOINT {sp};")
        except Exception:
            cursor.execute(f"ROLLBACK TO SAVEPOINT {sp};")

    # Lock down public PostgREST access via RLS while keeping server-side owner access active
    for tbl in (
        "users",
        "admins",
        "medicines",
        "medicine_scans",
        "medicine_interactions",
        "medicine_reminders",
    ):
        sp = f"sp_rls_{tbl}"
        try:
            cursor.execute(f"SAVEPOINT {sp};")
            cursor.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;")
            cursor.execute(f"RELEASE SAVEPOINT {sp};")
        except Exception:
            cursor.execute(f"ROLLBACK TO SAVEPOINT {sp};")


def init_db():
    """Create all required tables, indexes, and seed verified educational reference data."""
    conn = get_db_connection()
    cursor = conn.cursor()
    is_pg = use_postgres()
    id_col = (
        "BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY"
        if is_pg
        else "INTEGER PRIMARY KEY AUTOINCREMENT"
    )
    fk_id_type = "BIGINT" if is_pg else "INTEGER"

    # 1. Users table (normal user accounts)
    cursor.execute(
        f"""
        CREATE TABLE IF NOT EXISTS users (
            id {id_col},
            full_name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            phone TEXT DEFAULT '',
            age INTEGER DEFAULT NULL,
            emergency_contact TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """
    )
    if is_pg:
        try:
            cursor.execute("SAVEPOINT sp_users_age;")
            cursor.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS age INTEGER;")
            cursor.execute("RELEASE SAVEPOINT sp_users_age;")
        except Exception:
            cursor.execute("ROLLBACK TO SAVEPOINT sp_users_age;")
    else:
        existing_cols = {
            row[1] for row in cursor.execute("PRAGMA table_info(users);").fetchall()
        }
        if "age" not in existing_cols:
            cursor.execute("ALTER TABLE users ADD COLUMN age INTEGER DEFAULT NULL;")

    # 1b. Admins table (separate administrator credentials)
    cursor.execute(
        f"""
        CREATE TABLE IF NOT EXISTS admins (
            id {id_col},
            full_name TEXT NOT NULL DEFAULT 'System Administrator',
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """
    )

    # 2. Medicines table (Verified educational reference dataset)
    cursor.execute(
        f"""
        CREATE TABLE IF NOT EXISTS medicines (
            id {id_col},
            brand_name TEXT NOT NULL,
            generic_name TEXT NOT NULL,
            active_ingredients TEXT NOT NULL,
            strength TEXT NOT NULL,
            dosage_form TEXT NOT NULL,
            manufacturer TEXT DEFAULT '',
            uses TEXT NOT NULL,
            warnings TEXT NOT NULL,
            storage_instructions TEXT NOT NULL,
            source_reference TEXT NOT NULL,
            is_sample INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """
    )

    # 3. Personal medicine scans & saved records table
    cursor.execute(
        f"""
        CREATE TABLE IF NOT EXISTS medicine_scans (
            id {id_col},
            user_id {fk_id_type} NOT NULL,
            medicine_name TEXT NOT NULL,
            generic_name TEXT DEFAULT '',
            manufacturer TEXT DEFAULT '',
            batch_number TEXT DEFAULT '',
            manufacturing_date TEXT DEFAULT '',
            expiry_date TEXT DEFAULT '',
            raw_ocr_text TEXT DEFAULT '',
            ocr_confidence_note TEXT DEFAULT '',
            image_filename TEXT DEFAULT '',
            notes TEXT DEFAULT '',
            scan_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        );
        """
    )

    # 4. Verified drug interaction dataset
    cursor.execute(
        f"""
        CREATE TABLE IF NOT EXISTS medicine_interactions (
            id {id_col},
            medicine_a TEXT NOT NULL,
            medicine_b TEXT NOT NULL,
            severity TEXT NOT NULL,
            explanation TEXT NOT NULL,
            source TEXT NOT NULL
        );
        """
    )

    # 5. Personal medicine reminders table
    cursor.execute(
        f"""
        CREATE TABLE IF NOT EXISTS medicine_reminders (
            id {id_col},
            user_id {fk_id_type} NOT NULL,
            medicine_name TEXT NOT NULL,
            reminder_date TEXT NOT NULL,
            reminder_time TEXT NOT NULL,
            frequency TEXT NOT NULL DEFAULT 'Once',
            instructions TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'Pending',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        );
        """
    )

    _create_indexes(cursor, is_pg)

    conn.commit()
    seed_verified_data(conn)
    seed_default_admin(conn)
    conn.close()


def clear_admin_bootstrap_file():
    """Remove temporary bootstrap credential file once the admin updates their password."""
    bootstrap_path = os.path.join(DB_DIR, ADMIN_BOOTSTRAP_FILE)
    if os.path.isfile(bootstrap_path):
        try:
            os.remove(bootstrap_path)
        except OSError:
            pass


def seed_default_admin(conn):
    """Create the initial administrator account with a hashed random password if absent."""
    cursor = conn.cursor()
    existing = cursor.execute(
        "SELECT id FROM admins WHERE email = ?", (ADMIN_EMAIL,)
    ).fetchone()
    if existing:
        return

    env_password = os.environ.get("ADMIN_INITIAL_PASSWORD", "").strip()
    generated_locally = False
    if env_password:
        initial_password = env_password
    else:
        initial_password = secrets.token_urlsafe(12)
        generated_locally = True

    password_hash = generate_password_hash(initial_password)
    cursor.execute(
        """
        INSERT INTO admins (full_name, email, password_hash)
        VALUES (?, ?, ?)
        """,
        ("System Administrator", ADMIN_EMAIL, password_hash),
    )
    conn.commit()

    if generated_locally:
        os.makedirs(DB_DIR, exist_ok=True)
        bootstrap_path = os.path.join(DB_DIR, ADMIN_BOOTSTRAP_FILE)
        with open(bootstrap_path, "w", encoding="utf-8") as fh:
            fh.write(
                f"Admin Email: {ADMIN_EMAIL}\n"
                f"Initial Password: {initial_password}\n"
                "Note: Delete this file or change the password from Admin Settings after first login.\n"
            )


def seed_verified_data(conn):
    """Populate verified reference medicines and drug interactions if empty."""
    cursor = conn.cursor()

    med_count = cursor.execute("SELECT COUNT(*) FROM medicines").fetchone()[0]
    if med_count == 0:
        verified_medicines = [
            (
                "Tylenol / Crocin (Reference)",
                "Paracetamol (Acetaminophen)",
                "Acetaminophen / Paracetamol",
                "500 mg (commonly available tablet strength; verify exact label strength)",
                "Oral Tablet",
                "Various Licensed Manufacturers (Reference Entry)",
                "General educational reference: commonly used as an analgesic (pain reliever) and antipyretic (fever reducer) for mild to moderate aches and fever.",
                "Do not exceed the maximum daily limit stated on the package or advised by a healthcare professional. Overdose or combining multiple acetaminophen-containing products can cause severe liver damage. Avoid heavy alcohol use. Consult a doctor if you have liver disease.",
                "Store at room temperature (20°C to 25°C) away from moisture and heat. Keep out of reach of children.",
                "MedlinePlus (U.S. National Library of Medicine) & FDA OTC Monograph Reference",
                0,
            ),
            (
                "Advil / Brufen (Reference)",
                "Ibuprofen",
                "Ibuprofen (NSAID)",
                "200 mg / 400 mg (verify exact label strength)",
                "Oral Tablet / Capsule",
                "Various Licensed Manufacturers (Reference Entry)",
                "General educational reference: nonsteroidal anti-inflammatory drug (NSAID) used for temporary relief of minor aches, pain, inflammation, and fever.",
                "NSAIDs may cause stomach bleeding or ulcers, especially in older adults, people with ulcer history, or when combined with blood thinners or steroids. May affect kidney function and cardiovascular risk. Avoid in late pregnancy unless directed by a physician. Take with food or milk if stomach upset occurs.",
                "Store at controlled room temperature (20°C to 25°C) in a tightly closed container away from direct light and moisture.",
                "FDA Drug Labeling (DailyMed) & MedlinePlus Drug Information",
                0,
            ),
            (
                "Bayer Aspirin / Ecosprin (Reference)",
                "Aspirin (Acetylsalicylic Acid)",
                "Acetylsalicylic Acid (NSAID / Antiplatelet)",
                "75 mg / 81 mg / 325 mg (verify exact label strength)",
                "Oral Tablet",
                "Various Licensed Manufacturers (Reference Entry)",
                "General educational reference: used for pain relief, fever reduction, and—under medical supervision—antiplatelet cardiovascular protection.",
                "Do not give to children or teenagers recovering from viral illnesses due to risk of Reye's syndrome. Increases bleeding risk, especially in the stomach or when combined with anticoagulants or other NSAIDs. Consult a doctor before stopping prescribed low-dose aspirin.",
                "Store at room temperature away from moisture and excessive heat. Discard if tablets smell strongly of vinegar.",
                "FDA DailyMed & MedlinePlus (Acetylsalicylic Acid Monograph)",
                0,
            ),
            (
                "Amoxil (Reference)",
                "Amoxicillin",
                "Amoxicillin Trihydrate (Penicillin-class Antibiotic)",
                "250 mg / 500 mg (prescription-only; verify exact label)",
                "Oral Capsule / Tablet",
                "Various Licensed Manufacturers (Reference Entry)",
                "General educational reference: penicillin-type antibiotic prescribed by clinicians to treat specific bacterial infections. Not effective against viral infections like the common cold or flu.",
                "Prescription medicine only. Do not use if allergic to penicillins or cephalosporins; severe allergic reactions (anaphylaxis) can occur. Complete the full prescribed course as directed by your doctor unless instructed otherwise. Report severe diarrhea or rash promptly.",
                "Store capsules/tablets at room temperature (20°C to 25°C) in a dry, tightly closed container. Keep away from children.",
                "FDA DailyMed & NHS Medicines A-Z (Amoxicillin)",
                0,
            ),
            (
                "Glucophage (Reference)",
                "Metformin",
                "Metformin Hydrochloride",
                "500 mg / 850 mg / 1000 mg (prescription-only; verify exact label)",
                "Oral Tablet / Extended-Release Tablet",
                "Various Licensed Manufacturers (Reference Entry)",
                "General educational reference: prescription oral antihyperglycemic medication used alongside diet and exercise to help manage blood sugar levels in type 2 diabetes.",
                "Prescription medicine only. Carries a rare but serious risk of lactic acidosis, especially in patients with kidney impairment, severe dehydration, heavy alcohol intake, or before certain iodinated contrast imaging procedures. Inform your doctor before medical imaging or surgery.",
                "Store at 20°C to 25°C in a light-resistant, tightly closed container.",
                "FDA Prescribing Information (DailyMed) & MedlinePlus",
                0,
            ),
            (
                "Zyrtec / Cetzine (Reference)",
                "Cetirizine",
                "Cetirizine Hydrochloride (Second-generation Antihistamine)",
                "10 mg (verify exact label strength)",
                "Oral Tablet",
                "Various Licensed Manufacturers (Reference Entry)",
                "General educational reference: antihistamine used to temporarily relieve allergy symptoms such as sneezing, runny nose, itchy eyes, and hives.",
                "May cause drowsiness in some individuals; use caution when driving or operating machinery until you know how it affects you. Avoid alcohol and other sedating substances. Consult a healthcare professional if you have kidney or liver impairment.",
                "Store at room temperature (20°C to 25°C) in a dry place.",
                "MedlinePlus & FDA OTC Cetirizine Drug Facts",
                0,
            ),
            (
                "Prilosec / Omez (Reference)",
                "Omeprazole",
                "Omeprazole (Proton Pump Inhibitor)",
                "20 mg / 40 mg (verify exact label strength)",
                "Delayed-Release Capsule",
                "Various Licensed Manufacturers (Reference Entry)",
                "General educational reference: proton pump inhibitor (PPI) that reduces stomach acid production; used for gastroesophageal reflux disease (GERD), heartburn, and certain ulcer conditions.",
                "Swallow delayed-release capsules whole unless package or doctor instructs otherwise. Long-term use without medical supervision may be associated with low magnesium, vitamin B12 deficiency, or bone fracture risk. Seek medical attention for trouble swallowing, vomiting blood, or black stools.",
                "Store at room temperature (20°C to 25°C) protected from light and moisture.",
                "FDA DailyMed & MedlinePlus (Omeprazole)",
                0,
            ),
            (
                "Coumadin (Reference)",
                "Warfarin",
                "Warfarin Sodium (Anticoagulant)",
                "1 mg / 2 mg / 5 mg (prescription-only; verify exact label)",
                "Oral Tablet",
                "Various Licensed Manufacturers (Reference Entry)",
                "General educational reference: prescription blood thinner (anticoagulant) used to prevent or treat dangerous blood clots under close medical monitoring.",
                "High-alert prescription medication requiring regular INR blood monitoring. Major risk of serious or fatal bleeding. Many medicines, herbal supplements (such as St. John's wort or ginkgo), and sudden changes in vitamin K intake (leafy greens) can alter its effect. Never change dose without doctor guidance.",
                "Store at controlled room temperature (20°C to 25°C) protected from light and moisture.",
                "FDA Medication Guide (Warfarin Sodium) & MedlinePlus",
                0,
            ),
            (
                "Prinivil / Zestril (Reference)",
                "Lisinopril",
                "Lisinopril (ACE Inhibitor)",
                "5 mg / 10 mg / 20 mg (prescription-only; verify exact label)",
                "Oral Tablet",
                "Various Licensed Manufacturers (Reference Entry)",
                "General educational reference: prescription ACE inhibitor used to manage high blood pressure, heart failure, and post-heart-attack recovery.",
                "Must NOT be used during pregnancy due to risk of fetal harm. May cause dizziness, dry cough, high potassium levels (hyperkalemia), or rare swelling of the face/throat (angioedema — seek emergency care if this occurs). Avoid potassium supplements unless directed by a doctor.",
                "Store at room temperature (20°C to 25°C) away from moisture and heat.",
                "FDA DailyMed & MedlinePlus (Lisinopril)",
                0,
            ),
            (
                "Augmentin (Reference)",
                "Amoxicillin and Clavulanate Potassium",
                "Amoxicillin + Clavulanic Acid",
                "500 mg / 125 mg or 875 mg / 125 mg (prescription-only; verify exact label)",
                "Oral Tablet",
                "Various Licensed Manufacturers (Reference Entry)",
                "General educational reference: combination antibiotic prescribed for bacterial infections resistant to amoxicillin alone.",
                "Prescription medicine only. Contraindicated in patients with severe penicillin allergy or prior cholestatic jaundice/liver dysfunction linked to amoxicillin-clavulanate. Report yellowing of skin/eyes, severe rash, or persistent diarrhea to a healthcare professional.",
                "Store in original tightly closed container at or below 25°C in a dry place.",
                "FDA DailyMed & NHS Medicines A-Z",
                0,
            ),
            (
                "Azithral / Zithromax (Reference)",
                "Azithromycin",
                "Azithromycin Dihydrate (Macrolide Antibiotic)",
                "250 mg / 500 mg (prescription-only; verify exact label)",
                "Oral Tablet",
                "Various Licensed Manufacturers (Reference Entry)",
                "General educational reference: macrolide antibiotic prescribed for certain bacterial infections.",
                "Prescription medicine only. May prolong the heart's QT interval in susceptible patients; inform your doctor of heart rhythm conditions or other QT-prolonging drugs. Stop and seek care if allergic reaction or severe watery diarrhea occurs.",
                "Store tablets at room temperature (15°C to 30°C) in a dry place.",
                "FDA DailyMed & MedlinePlus (Azithromycin)",
                0,
            ),
            (
                "Claritin / Alavert (Reference)",
                "Loratadine",
                "Loratadine (Non-drowsy Antihistamine)",
                "10 mg (verify exact label strength)",
                "Oral Tablet",
                "Various Licensed Manufacturers (Reference Entry)",
                "General educational reference: antihistamine used to temporarily relieve hay fever and upper respiratory allergy symptoms.",
                "Generally non-drowsy at standard OTC strengths, though individual sensitivity varies. Consult a healthcare professional before use if you have liver or kidney disease, or if pregnant or breastfeeding.",
                "Store between 20°C and 25°C in a dry location.",
                "MedlinePlus & FDA OTC Loratadine Labeling",
                0,
            ),
        ]

        cursor.executemany(
            """
            INSERT INTO medicines (
                brand_name, generic_name, active_ingredients, strength,
                dosage_form, manufacturer, uses, warnings,
                storage_instructions, source_reference, is_sample
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            verified_medicines,
        )

    interaction_count = cursor.execute(
        "SELECT COUNT(*) FROM medicine_interactions"
    ).fetchone()[0]
    if interaction_count == 0:
        verified_interactions = [
            (
                "Warfarin",
                "Aspirin",
                "Major",
                "Combining warfarin (an anticoagulant) with aspirin (an antiplatelet/NSAID) significantly increases the risk of serious gastrointestinal and systemic bleeding. Concomitant use requires explicit physician supervision and closer monitoring.",
                "FDA Warfarin Medication Guide & MedlinePlus Drug Interactions",
            ),
            (
                "Warfarin",
                "Ibuprofen",
                "Major",
                "Ibuprofen and other NSAIDs can irritate the stomach lining and impair platelet function while warfarin prevents clotting, markedly raising the risk of severe bleeding. Consult a physician or pharmacist before combining.",
                "FDA Drug Labeling (DailyMed) & NHS Interaction Guidance",
            ),
            (
                "Ibuprofen",
                "Aspirin",
                "Moderate",
                "Co-administration increases the risk of gastrointestinal irritation, ulcers, and bleeding. Additionally, ibuprofen taken before immediate-release low-dose aspirin can interfere with aspirin's cardioprotective antiplatelet effect.",
                "FDA Information for Healthcare Professionals (Ibuprofen & Aspirin)",
            ),
            (
                "Paracetamol",
                "Alcohol",
                "Major",
                "Regular or heavy alcohol consumption combined with paracetamol (acetaminophen) increases the risk of serious liver toxicity (hepatotoxicity), because alcohol alters how the liver metabolizes acetaminophen.",
                "FDA OTC Acetaminophen Warning & MedlinePlus",
            ),
            (
                "Metformin",
                "Alcohol",
                "Major",
                "Excessive alcohol intake increases metformin's effect on lactate metabolism, raising the risk of lactic acidosis—a rare but potentially life-threatening medical emergency. Avoid heavy drinking while taking metformin.",
                "FDA Metformin Prescribing Information (Boxed Warning)",
            ),
            (
                "Omeprazole",
                "Clopidogrel",
                "Major",
                "Omeprazole inhibits the CYP2C19 liver enzyme needed to convert clopidogrel into its active antiplatelet form, potentially reducing clopidogrel's effectiveness in preventing blood clots.",
                "FDA Drug Safety Communication (Clopidogrel & Omeprazole)",
            ),
            (
                "Lisinopril",
                "Ibuprofen",
                "Moderate",
                "NSAIDs like ibuprofen may reduce the blood-pressure-lowering effect of ACE inhibitors (lisinopril) and increase the risk of kidney function decline, especially in dehydrated or older patients.",
                "FDA Lisinopril Labeling & MedlinePlus",
            ),
            (
                "Lisinopril",
                "Spironolactone",
                "Major",
                "Both lisinopril and spironolactone can increase blood potassium levels. Taking them together increases the risk of hyperkalemia (dangerously high potassium), requiring medical supervision and lab monitoring.",
                "FDA Lisinopril Prescribing Information",
            ),
            (
                "Sildenafil",
                "Nitroglycerin",
                "Major",
                "Combining sildenafil with organic nitrates such as nitroglycerin can cause a sudden, severe, and potentially fatal drop in blood pressure (hypotension). This combination is strictly contraindicated.",
                "FDA Sildenafil Prescribing Information (Contraindications)",
            ),
            (
                "Simvastatin",
                "Clarithromycin",
                "Major",
                "Clarithromycin strongly inhibits CYP3A4 metabolism of simvastatin, causing markedly elevated statin levels and increasing the risk of severe muscle injury (myopathy / rhabdomyolysis). Contraindicated together.",
                "FDA Drug Safety Communication (Simvastatin)",
            ),
            (
                "Ciprofloxacin",
                "Calcium",
                "Moderate",
                "Calcium supplements, dairy-rich antacids, or multivalent cations can bind to ciprofloxacin in the digestive tract and substantially reduce antibiotic absorption, lowering its effectiveness.",
                "FDA Ciprofloxacin Labeling & MedlinePlus",
            ),
            (
                "Amoxicillin",
                "Methotrexate",
                "Moderate",
                "Penicillins such as amoxicillin can reduce kidney clearance of methotrexate, potentially raising methotrexate levels and increasing toxicity risk. Close medical monitoring is needed if co-prescribed.",
                "FDA DailyMed (Amoxicillin / Methotrexate Interaction)",
            ),
            (
                "Warfarin",
                "Paracetamol",
                "Moderate",
                "Repeated high-dose or prolonged use of paracetamol (acetaminophen) can enhance the anticoagulant effect of warfarin and raise INR, increasing bleeding risk. Discuss regular pain reliever use with your doctor or anticoagulation clinic.",
                "NHS Medicines Guidance & FDA Warfarin Labeling",
            ),
            (
                "Fluoxetine",
                "Tramadol",
                "Major",
                "Combining an SSRI antidepressant (fluoxetine) with tramadol increases the risk of serotonin syndrome (agitation, rapid heart rate, high fever, muscle stiffness) and lowers the seizure threshold.",
                "FDA Tramadol Prescribing Information & MedlinePlus",
            ),
        ]

        cursor.executemany(
            """
            INSERT INTO medicine_interactions (
                medicine_a, medicine_b, severity, explanation, source
            ) VALUES (?, ?, ?, ?, ?)
            """,
            verified_interactions,
        )

    conn.commit()
