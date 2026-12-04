import os
import re
from datetime import date, datetime

ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}

APP_DISCLAIMER = (
    "This application provides general medicine information for educational purposes only. "
    "It is not a substitute for professional medical advice, diagnosis or treatment. "
    "Always consult a qualified doctor or pharmacist before making decisions about medicines. "
    "Never change or stop prescribed medicines based only on this application."
)


def allowed_file(filename):
    """Return True if filename has a permitted image extension."""
    if not filename or "." not in filename:
        return False
    ext = filename.rsplit(".", 1)[1].lower()
    return ext in ALLOWED_EXTENSIONS


def is_valid_email(email):
    """Validate email format."""
    if not email:
        return False
    return bool(re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email.strip()))


def is_valid_iso_date(date_str):
    """Check whether date_str is a valid YYYY-MM-DD date."""
    if not date_str:
        return False
    try:
        datetime.strptime(date_str.strip(), "%Y-%m-%d")
        return True
    except ValueError:
        return False


def is_valid_time_hm(time_str):
    """Check whether time_str is a valid HH:MM 24-hour time."""
    if not time_str:
        return False
    try:
        datetime.strptime(time_str.strip(), "%H:%M")
        return True
    except ValueError:
        return False


def calculate_expiry_status(expiry_date_str, reference_date=None):
    """
    Calculate medicine expiry status using the actual current date.
    Categories:
      - Expired
      - Expiring Soon (within next 30 days inclusive)
      - Not Expired
      - Expiry Date Not Available
    """
    today = reference_date or date.today()
    cleaned = (expiry_date_str or "").strip()

    if not cleaned:
        return {
            "status": "Expiry Date Not Available",
            "badge_class": "badge-muted",
            "days_remaining": None,
            "message": "Expiry date was not recorded. Never assume an unreadable or missing expiry date is safe.",
        }

    try:
        exp_date = datetime.strptime(cleaned, "%Y-%m-%d").date()
    except ValueError:
        return {
            "status": "Expiry Date Not Available",
            "badge_class": "badge-muted",
            "days_remaining": None,
            "message": "Recorded expiry date format is invalid. Please update it using YYYY-MM-DD.",
        }

    delta = (exp_date - today).days

    if delta < 0:
        overdue = abs(delta)
        return {
            "status": "Expired",
            "badge_class": "badge-danger",
            "days_remaining": delta,
            "message": f"Expired {overdue} day{'s' if overdue != 1 else ''} ago. Do not use expired medicines; consult a pharmacist for safe disposal.",
        }
    if delta <= 30:
        if delta == 0:
            msg = "Expires today. Verify with a pharmacist before use."
        else:
            msg = f"Expiring soon in {delta} day{'s' if delta != 1 else ''} (within 30 days). Check remaining treatment duration with a pharmacist."
        return {
            "status": "Expiring Soon",
            "badge_class": "badge-warning",
            "days_remaining": delta,
            "message": msg,
        }

    return {
        "status": "Not Expired",
        "badge_class": "badge-success",
        "days_remaining": delta,
        "message": f"Valid for {delta} more days (expires {exp_date.strftime('%d %b %Y')}). Always inspect packaging and storage conditions.",
    }


def _clean_search_tokens(raw_name):
    """Extract normalized search tokens from a user-entered medicine name."""
    name = (raw_name or "").strip().lower()
    if not name:
        return []
    # Strip parenthetical notes like "(Reference)"
    no_parens = re.sub(r"\(.*?\)", "", name).strip()
    tokens = {name}
    if no_parens:
        tokens.add(no_parens)
    # Also split on spaces/slashes for multi-word inputs like "Tylenol 500mg"
    for part in re.split(r"[\s/,+]+", no_parens):
        part = part.strip()
        if len(part) >= 3 and not re.match(r"^\d+(mg|ml|mcg|g)?$", part):
            tokens.add(part)
    return list(tokens)


def resolve_medicine_terms(conn, raw_name):
    """
    Resolve a medicine input (brand or generic) against the verified medicines table
    to return canonical generic/active ingredient terms for interaction lookup.
    """
    tokens = _clean_search_tokens(raw_name)
    resolved = set(tokens)

    if not tokens:
        return []

    rows = conn.execute(
        "SELECT brand_name, generic_name, active_ingredients FROM medicines"
    ).fetchall()

    for row in rows:
        brand = (row["brand_name"] or "").lower()
        generic = (row["generic_name"] or "").lower()
        ingredients = (row["active_ingredients"] or "").lower()
        haystack = f"{brand} {generic} {ingredients}"

        for token in tokens:
            if len(token) >= 3 and re.search(rf"\b{re.escape(token)}\b", haystack):
                # Add clean generic and ingredient terms
                for source_val in (generic, ingredients):
                    clean_val = re.sub(r"\(.*?\)", "", source_val)
                    for piece in re.split(r"[/,+]+", clean_val):
                        piece = piece.strip()
                        if len(piece) >= 3:
                            resolved.add(piece)
                            first_word = piece.split()[0]
                            if len(first_word) >= 4:
                                resolved.add(first_word)

    # Alias common international names (e.g., Acetaminophen <-> Paracetamol)
    if "acetaminophen" in resolved:
        resolved.add("paracetamol")
    if "paracetamol" in resolved:
        resolved.add("acetaminophen")

    return list(resolved)


def find_verified_interaction(conn, med_a_input, med_b_input):
    """
    Look up verified drug-drug interactions between two entered medicines.
    Returns matching interaction rows (or empty list if none found).
    """
    terms_a = resolve_medicine_terms(conn, med_a_input)
    terms_b = resolve_medicine_terms(conn, med_b_input)

    if not terms_a or not terms_b:
        return []

    all_interactions = conn.execute(
        "SELECT id, medicine_a, medicine_b, severity, explanation, source FROM medicine_interactions"
    ).fetchall()

    matches = []
    seen_ids = set()

    for row in all_interactions:
        ia = row["medicine_a"].strip().lower()
        ib = row["medicine_b"].strip().lower()

        a_matches_ia = any(t == ia or ia in t or t in ia for t in terms_a if len(t) >= 3)
        b_matches_ib = any(t == ib or ib in t or t in ib for t in terms_b if len(t) >= 3)

        a_matches_ib = any(t == ib or ib in t or t in ib for t in terms_a if len(t) >= 3)
        b_matches_ia = any(t == ia or ia in t or t in ia for t in terms_b if len(t) >= 3)

        if (a_matches_ia and b_matches_ib) or (a_matches_ib and b_matches_ia):
            if row["id"] not in seen_ids:
                seen_ids.add(row["id"])
                matches.append(dict(row))

    return matches
