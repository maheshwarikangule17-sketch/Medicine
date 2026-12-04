import base64
import json
import mimetypes
import os
import re

import requests

from helpers import is_valid_iso_date

GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"

# Concise verified general-reference summaries for common medicines beyond the 12 DB seeds
COMMON_MEDICINE_REFERENCE = {
    "azithromycin": {
        "active_ingredient": "Azithromycin (Macrolide Antibiotic)",
        "common_uses": "Prescription antibiotic used for bacterial infections such as respiratory, ear, throat, or skin infections (ineffective for viral colds/flu).",
        "safety_warnings": "Complete the full prescribed course unless told otherwise by a doctor. Seek medical help for severe diarrhea, allergic rash, or irregular heartbeat.",
        "storage_guidance": "Store tablets at room temperature away from moisture and heat.",
        "source": "MedlinePlus / FDA Drug Reference",
    },
    "cetirizine": {
        "active_ingredient": "Cetirizine Hydrochloride (Antihistamine)",
        "common_uses": "Relieves allergy symptoms such as sneezing, runny nose, watery eyes, and mild itching or hives.",
        "safety_warnings": "May cause mild drowsiness in some people; avoid alcohol and use caution when driving until you know how it affects you.",
        "storage_guidance": "Store at room temperature away from moisture and direct sunlight.",
        "source": "MedlinePlus / FDA OTC Reference",
    },
    "levocetirizine": {
        "active_ingredient": "Levocetirizine Dihydrochloride (Antihistamine)",
        "common_uses": "Used for allergic rhinitis symptoms and chronic hives (urticaria).",
        "safety_warnings": "May cause drowsiness; avoid alcohol and consult a doctor if you have kidney impairment.",
        "storage_guidance": "Store in a cool, dry place below 25°C.",
        "source": "MedlinePlus / FDA Reference",
    },
    "pantoprazole": {
        "active_ingredient": "Pantoprazole Sodium (Proton Pump Inhibitor)",
        "common_uses": "Reduces stomach acid to treat acid reflux (GERD), heartburn, and stomach ulcers.",
        "safety_warnings": "Typically taken before a meal as directed. Long-term use requires medical review (risk of low magnesium/vitamin B12).",
        "storage_guidance": "Store at room temperature away from moisture.",
        "source": "MedlinePlus / FDA Reference",
    },
    "rabeprazole": {
        "active_ingredient": "Rabeprazole Sodium (Proton Pump Inhibitor)",
        "common_uses": "Decreases stomach acid to manage GERD, acidity, and peptic ulcers.",
        "safety_warnings": "Swallow delayed-release tablets whole; do not crush or chew. Consult a doctor for persistent pain or swallowing difficulty.",
        "storage_guidance": "Keep tightly closed in a dry place at room temperature.",
        "source": "MedlinePlus / FDA Reference",
    },
    "domperidone": {
        "active_ingredient": "Domperidone (Prokinetic / Antiemetic)",
        "common_uses": "Used as directed by a physician to relieve nausea, vomiting, and upper abdominal bloating.",
        "safety_warnings": "Use strictly at the lowest effective dose for the shortest duration directed. Avoid if you have heart rhythm conditions without doctor approval.",
        "storage_guidance": "Store below 25°C away from moisture.",
        "source": "Educational Clinical Reference",
    },
    "montelukast": {
        "active_ingredient": "Montelukast Sodium (Leukotriene Receptor Antagonist)",
        "common_uses": "Used for long-term prevention of asthma symptoms and seasonal allergic rhinitis (not for sudden asthma attacks).",
        "safety_warnings": "Never use as a rescue inhaler during an acute asthma attack. Report any unusual mood or sleep changes to your doctor.",
        "storage_guidance": "Store at room temperature protected from moisture and light.",
        "source": "MedlinePlus / FDA Reference",
    },
    "cefixime": {
        "active_ingredient": "Cefixime (Cephalosporin Antibiotic)",
        "common_uses": "Prescription antibiotic used for bacterial infections of the urinary tract, throat, ear, and respiratory tract.",
        "safety_warnings": "Do not take if allergic to cephalosporins or penicillins without medical advice. Complete the prescribed course.",
        "storage_guidance": "Store tablets in a dry place at room temperature.",
        "source": "MedlinePlus / FDA Reference",
    },
    "aceclofenac": {
        "active_ingredient": "Aceclofenac (NSAID Pain Reliever)",
        "common_uses": "Anti-inflammatory pain reliever used for joint pain, arthritis, and musculoskeletal aches.",
        "safety_warnings": "Take with or after food to reduce stomach irritation. Avoid combining with other NSAIDs; consult a doctor if you have ulcers, kidney, or heart disease.",
        "storage_guidance": "Store in a cool, dry place below 25°C.",
        "source": "Educational Clinical Reference",
    },
    "diclofenac": {
        "active_ingredient": "Diclofenac Sodium / Potassium (NSAID)",
        "common_uses": "Relieves pain, swelling, and inflammation in joint, muscle, or dental conditions.",
        "safety_warnings": "Increases risk of stomach bleeding and heart/kidney side effects; avoid alcohol and other NSAIDs.",
        "storage_guidance": "Store at room temperature away from heat and moisture.",
        "source": "MedlinePlus / FDA Reference",
    },
    "ondansetron": {
        "active_ingredient": "Ondansetron (5-HT3 Antagonist Antiemetic)",
        "common_uses": "Prevents and treats nausea and vomiting.",
        "safety_warnings": "Use only as prescribed; consult a doctor if you have heart rhythm disorders or liver disease.",
        "storage_guidance": "Store at room temperature away from light and moisture.",
        "source": "MedlinePlus / FDA Reference",
    },
    "doxycycline": {
        "active_ingredient": "Doxycycline (Tetracycline Antibiotic)",
        "common_uses": "Treats bacterial infections including respiratory, skin, and tick-borne infections.",
        "safety_warnings": "Take with a full glass of water and stay upright for 30 minutes to prevent throat irritation; increases sun sensitivity. Avoid during pregnancy unless directed.",
        "storage_guidance": "Store in a tightly closed container away from light and heat.",
        "source": "MedlinePlus / FDA Reference",
    },
    "ciprofloxacin": {
        "active_ingredient": "Ciprofloxacin (Fluoroquinolone Antibiotic)",
        "common_uses": "Prescription antibiotic for specific bacterial urinary, gastrointestinal, and respiratory infections.",
        "safety_warnings": "Stop and contact a doctor if tendon pain, nerve tingling, or severe dizziness occurs. Drink plenty of water; avoid taking right with dairy/antacids.",
        "storage_guidance": "Store at room temperature away from moisture.",
        "source": "MedlinePlus / FDA Reference",
    },
    "losartan": {
        "active_ingredient": "Losartan Potassium (ARB Antihypertensive)",
        "common_uses": "Lowers high blood pressure and protects kidneys in certain diabetic patients.",
        "safety_warnings": "Do not use during pregnancy. May cause dizziness when standing up quickly; monitor blood pressure and potassium as advised.",
        "storage_guidance": "Store at room temperature in a tightly closed container.",
        "source": "MedlinePlus / FDA Reference",
    },
    "amlodipine": {
        "active_ingredient": "Amlodipine Besylate (Calcium Channel Blocker)",
        "common_uses": "Controls high blood pressure (hypertension) and chest pain (angina).",
        "safety_warnings": "Do not stop suddenly without medical guidance. May cause mild ankle swelling or dizziness.",
        "storage_guidance": "Store at room temperature away from light and moisture.",
        "source": "MedlinePlus / FDA Reference",
    },
    "vitamin d3": {
        "active_ingredient": "Cholecalciferol (Vitamin D3)",
        "common_uses": "Dietary supplement supporting calcium absorption, bone strength, and immune function.",
        "safety_warnings": "Excessive vitamin D intake over time can raise blood calcium levels; follow recommended or prescribed dosing.",
        "storage_guidance": "Store in a cool, dry place away from direct sunlight.",
        "source": "MedlinePlus Supplement Reference",
    },
    "vitamin c": {
        "active_ingredient": "Ascorbic Acid (Vitamin C)",
        "common_uses": "Essential antioxidant vitamin supporting tissue repair and immune health.",
        "safety_warnings": "Very high doses may cause stomach upset or increase kidney stone risk in susceptible individuals.",
        "storage_guidance": "Keep tightly closed away from heat and humidity.",
        "source": "MedlinePlus Supplement Reference",
    },
}

COMMON_BRAND_ALIASES = {
    "dolo": "paracetamol",
    "crocin": "paracetamol",
    "calpol": "paracetamol",
    "pan": "pantoprazole",
    "pan-d": "pantoprazole",
    "pantocid": "pantoprazole",
    "azithral": "azithromycin",
    "azee": "azithromycin",
    "cetzine": "cetirizine",
    "okacet": "cetirizine",
    "zyrtec": "cetirizine",
    "montair": "montelukast",
    "montek": "montelukast",
    "augmentin": "amoxicillin",
    "mox": "amoxicillin",
    "taxim-o": "cefixime",
    "zifi": "cefixime",
    "zerodol": "aceclofenac",
    "voveran": "diclofenac",
    "brufen": "ibuprofen",
    "combiflam": "ibuprofen",
    "vomikind": "ondansetron",
    "emeset": "ondansetron",
    "ecosprin": "aspirin",
    "glycomet": "metformin",
    "atorva": "atorvastatin",
    "lipitor": "atorvastatin",
    "stamlo": "amlodipine",
}


def _truncate_snippet(text, max_len=240):
    cleaned = re.sub(r"\s+", " ", (text or "")).strip()
    if len(cleaned) <= max_len:
        return cleaned
    cut = cleaned[: max_len - 3].rsplit(" ", 1)[0]
    return (cut or cleaned[: max_len - 3]) + "..."


def _lookup_local_db(query_terms, conn):
    if not conn or not query_terms:
        return None
    rows = conn.execute(
        "SELECT brand_name, generic_name, active_ingredients, strength, dosage_form, uses, warnings, storage_instructions, source_reference FROM medicines"
    ).fetchall()
    for term in query_terms:
        t = term.lower().strip()
        if len(t) < 3:
            continue
        for row in rows:
            haystack = " ".join(
                [
                    row["brand_name"] or "",
                    row["generic_name"] or "",
                    row["active_ingredients"] or "",
                ]
            ).lower()
            if re.search(rf"\b{re.escape(t)}\b", haystack):
                return {
                    "medicine_name": row["generic_name"] or row["brand_name"],
                    "active_ingredient": f"{row['active_ingredients']} ({row['strength']}, {row['dosage_form']})",
                    "common_uses": _truncate_snippet(row["uses"], 260),
                    "safety_warnings": _truncate_snippet(row["warnings"], 260),
                    "storage_guidance": _truncate_snippet(row["storage_instructions"], 180),
                    "source": row["source_reference"] or "Verified Local Reference",
                    "powered_by": "Verified Medicine Database",
                }
    return None


def _lookup_openfda(query_terms):
    """Fetch brief official label details from the public OpenFDA Drug Label API."""
    for term in query_terms[:2]:
        clean_term = re.sub(r"[^A-Za-z0-9\s\-]", "", term).strip()
        if len(clean_term) < 4:
            continue
        search_expr = f'(openfda.brand_name:"{clean_term}"+openfda.generic_name:"{clean_term}")'
        try:
            resp = requests.get(
                "https://api.fda.gov/drug/label.json",
                params={"search": search_expr, "limit": 1},
                timeout=4,
            )
            if resp.status_code != 200:
                continue
            data = resp.json()
            results = data.get("results") or []
            if not results:
                continue
            label = results[0]
            openfda = label.get("openfda") or {}
            brand = (openfda.get("brand_name") or [""])[0]
            generic = (openfda.get("generic_name") or [""])[0]
            active = (label.get("active_ingredient") or openfda.get("substance_name") or [generic])[0]
            uses_list = label.get("indications_and_usage") or label.get("purpose") or []
            warn_list = label.get("warnings") or label.get("boxed_warning") or label.get("do_not_use") or []
            stor_list = label.get("storage_and_handling") or []

            uses_text = _truncate_snippet(" ".join(uses_list), 260) if uses_list else ""
            warn_text = _truncate_snippet(" ".join(warn_list), 260) if warn_list else ""
            stor_text = _truncate_snippet(" ".join(stor_list), 180) if stor_list else "Follow packaging storage instructions."
            if uses_text or warn_text:
                return {
                    "medicine_name": generic or brand or clean_term.title(),
                    "active_ingredient": _truncate_snippet(str(active), 140) or clean_term.title(),
                    "common_uses": uses_text or "Refer to printed label or healthcare professional for approved uses.",
                    "safety_warnings": warn_text or "Read package warnings carefully and consult a doctor or pharmacist before use.",
                    "storage_guidance": stor_text,
                    "source": "OpenFDA Official Drug Label API",
                    "powered_by": "OpenFDA Cloud Lookup",
                }
        except Exception:
            continue
    return None


def _extract_candidate_terms(medicine_name="", generic_name="", ocr_text=""):
    terms = []
    for val in (generic_name, medicine_name):
        cleaned = re.sub(r"\(.*?\)", "", (val or "")).strip()
        if cleaned:
            terms.append(cleaned)
            for token in re.split(r"[\s/,+\-]+", cleaned):
                tok = token.strip().lower()
                if tok in COMMON_BRAND_ALIASES:
                    terms.append(COMMON_BRAND_ALIASES[tok])
                elif len(tok) >= 4 and not tok.isdigit() and tok not in ("tablet", "tablets", "capsule", "capsules", "syrup", "500mg", "650mg"):
                    terms.append(tok)

    if ocr_text:
        ocr_lower = ocr_text.lower()
        for alias, target in COMMON_BRAND_ALIASES.items():
            if re.search(rf"\b{re.escape(alias)}\b", ocr_lower):
                terms.append(target)
        for known in COMMON_MEDICINE_REFERENCE:
            if re.search(rf"\b{re.escape(known)}\b", ocr_lower):
                terms.append(known)

    deduped = []
    seen = set()
    for t in terms:
        tl = t.strip().lower()
        if tl and tl not in seen:
            seen.add(tl)
            deduped.append(t.strip())
    return deduped


def lookup_medicine_summary(medicine_name="", generic_name="", ocr_text="", conn=None):
    """Return a concise educational medicine summary from Local DB, Reference Map, or OpenFDA."""
    terms = _extract_candidate_terms(medicine_name, generic_name, ocr_text)
    if not terms:
        return None

    local_hit = _lookup_local_db(terms, conn)
    if local_hit:
        return local_hit

    for term in terms:
        tl = term.lower()
        if tl in COMMON_MEDICINE_REFERENCE:
            ref = COMMON_MEDICINE_REFERENCE[tl]
            return {
                "medicine_name": term.title(),
                "active_ingredient": ref["active_ingredient"],
                "common_uses": ref["common_uses"],
                "safety_warnings": ref["safety_warnings"],
                "storage_guidance": ref["storage_guidance"],
                "source": ref["source"],
                "powered_by": "Reference Knowledge Base",
            }

    fda_hit = _lookup_openfda(terms)
    if fda_hit:
        return fda_hit

    return None


def analyze_with_gemini(image_path=None, ocr_text="", medicine_name_hint=""):
    """Use Google Gemini API (when GEMINI_API_KEY is set) to read packaging & provide concise info."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None

    prompt = (
        "You are assisting a Medicine Safety & Information educational web app.\n"
        "Carefully inspect the medicine packaging image and/or OCR text provided.\n"
        "STRICT SAFETY RULES:\n"
        "1. Extract ONLY clearly visible details (medicine_name, generic_name, manufacturer, batch_number, manufacturing_date, expiry_date, visible_text).\n"
        "2. Dates MUST be ISO format YYYY-MM-DD (if only MM/YY is visible, use last day of month for expiry_date and 1st for manufacturing_date). If unreadable or not visible, return empty string \"\". NEVER guess.\n"
        "3. Provide concise, accurate general educational info (common_uses, safety_warnings, storage_guidance) ONLY if a real medicine name/active ingredient is clearly identified. Never prescribe doses or diagnose.\n"
        "Return valid JSON ONLY with keys: medicine_name, generic_name, manufacturer, batch_number, manufacturing_date, expiry_date, visible_text, common_uses, safety_warnings, storage_guidance."
    )
    if medicine_name_hint:
        prompt += f"\nUser-provided or detected medicine name hint: {medicine_name_hint}"
    if ocr_text:
        prompt += f"\nOCR extracted text:\n{ocr_text[:2000]}"

    parts = [{"text": prompt}]
    if image_path and os.path.isfile(image_path):
        try:
            mime_type, _ = mimetypes.guess_type(image_path)
            if not mime_type or not mime_type.startswith("image/"):
                mime_type = "image/jpeg"
            with open(image_path, "rb") as fh:
                b64_data = base64.b64encode(fh.read()).decode("ascii")
            parts.append(
                {"inline_data": {"mime_type": mime_type, "data": b64_data}}
            )
        except OSError:
            pass

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
    payload = {
        "contents": [{"parts": parts}],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
        },
    }

    try:
        resp = requests.post(
            url,
            params={"key": api_key},
            json=payload,
            timeout=15,
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
        candidates = data.get("candidates") or []
        if not candidates:
            return None
        raw_json = (
            ((candidates[0].get("content") or {}).get("parts") or [{}])[0]
            .get("text", "")
            .strip()
        )
        if not raw_json:
            return None
        parsed = json.loads(raw_json)
        if not isinstance(parsed, dict):
            return None

        mfg_date = (parsed.get("manufacturing_date") or "").strip()
        exp_date = (parsed.get("expiry_date") or "").strip()
        if mfg_date and not is_valid_iso_date(mfg_date):
            mfg_date = ""
        if exp_date and not is_valid_iso_date(exp_date):
            exp_date = ""

        return {
            "fields": {
                "medicine_name": (parsed.get("medicine_name") or "").strip(),
                "generic_name": (parsed.get("generic_name") or "").strip(),
                "manufacturer": (parsed.get("manufacturer") or "").strip(),
                "batch_number": (parsed.get("batch_number") or "").strip(),
                "manufacturing_date": mfg_date,
                "expiry_date": exp_date,
                "visible_text": (parsed.get("visible_text") or "").strip(),
            },
            "summary": {
                "medicine_name": (parsed.get("medicine_name") or parsed.get("generic_name") or "").strip(),
                "active_ingredient": (parsed.get("generic_name") or parsed.get("medicine_name") or "").strip(),
                "common_uses": _truncate_snippet(parsed.get("common_uses") or "", 280),
                "safety_warnings": _truncate_snippet(parsed.get("safety_warnings") or "", 280),
                "storage_guidance": _truncate_snippet(parsed.get("storage_guidance") or "", 180),
                "source": f"Google Gemini ({GEMINI_MODEL}) — Verify with printed label & doctor",
                "powered_by": "Gemini AI Vision",
            }
            if (parsed.get("common_uses") or parsed.get("safety_warnings"))
            else None,
        }
    except Exception:
        return None
