import base64
import difflib
import json
import mimetypes
import os
import re

import requests

from helpers import is_valid_iso_date

GEMINI_MODEL = (
    os.environ.get("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"
)

# Simple, easy-to-read educational summaries for common medicines
COMMON_MEDICINE_REFERENCE = {
    "paracetamol": {
        "active_ingredient": "Paracetamol (Acetaminophen)",
        "common_uses": "Reduces fever and relieves mild to moderate pain like headache, toothache, or body ache.",
        "safety_warnings": "Do not take more than the daily limit printed on the pack. Too much can harm the liver; avoid alcohol.",
        "storage_guidance": "Store in a cool, dry place away from sunlight and children.",
        "source": "MedlinePlus / FDA OTC Reference",
    },
    "ibuprofen": {
        "active_ingredient": "Ibuprofen (Pain & Swelling Reliever)",
        "common_uses": "Relieves pain, swelling, fever, muscle ache, period cramps, and dental pain.",
        "safety_warnings": "Take with food or milk to avoid stomach upset. Avoid if you have stomach ulcers, kidney issues, or take blood thinners.",
        "storage_guidance": "Keep tightly closed at room temperature away from heat and moisture.",
        "source": "MedlinePlus / FDA Reference",
    },
    "aspirin": {
        "active_ingredient": "Aspirin (Pain Reliever / Blood Thinner)",
        "common_uses": "Relieves mild pain and fever; low doses are used only on doctor advice for heart protection.",
        "safety_warnings": "Can irritate the stomach or increase bleeding risk. Never give to children/teens with fever unless prescribed.",
        "storage_guidance": "Store in a dry place; discard if tablets smell strongly like vinegar.",
        "source": "MedlinePlus / FDA Reference",
    },
    "azithromycin": {
        "active_ingredient": "Azithromycin (Antibiotic)",
        "common_uses": "Treats bacterial infections of the throat, chest, ears, or skin (does not treat viral colds).",
        "safety_warnings": "Finish the full course prescribed by your doctor. Seek medical help if severe diarrhea or skin rash occurs.",
        "storage_guidance": "Store at room temperature away from moisture and heat.",
        "source": "MedlinePlus / FDA Reference",
    },
    "amoxicillin": {
        "active_ingredient": "Amoxicillin (Penicillin Antibiotic)",
        "common_uses": "Treats bacterial infections such as ear, throat, chest, dental, and urinary infections.",
        "safety_warnings": "Do not take if allergic to penicillin. Complete the full prescribed course even if you feel better early.",
        "storage_guidance": "Keep tablets in a dry place at room temperature.",
        "source": "MedlinePlus / FDA Reference",
    },
    "cetirizine": {
        "active_ingredient": "Cetirizine (Allergy Antihistamine)",
        "common_uses": "Relieves sneezing, runny nose, itchy eyes, and skin allergy rashes or hives.",
        "safety_warnings": "May cause mild sleepiness. Avoid alcohol and be careful when driving or operating machinery.",
        "storage_guidance": "Store at room temperature away from moisture.",
        "source": "MedlinePlus / FDA OTC Reference",
    },
    "levocetirizine": {
        "active_ingredient": "Levocetirizine (Allergy Antihistamine)",
        "common_uses": "Relieves allergy symptoms like sneezing, watery eyes, nasal congestion, and itching.",
        "safety_warnings": "May cause drowsiness in some users; avoid alcohol and consult a doctor if you have kidney disease.",
        "storage_guidance": "Store in a cool, dry place below 25°C.",
        "source": "MedlinePlus / FDA Reference",
    },
    "fexofenadine": {
        "active_ingredient": "Fexofenadine (Non-Drowsy Antihistamine)",
        "common_uses": "Relieves seasonal allergies, sneezing, itchy throat/eyes, and skin hives without strong sleepiness.",
        "safety_warnings": "Take with plain water (avoid fruit juices like orange or apple juice right before taking, as they lower absorption).",
        "storage_guidance": "Keep at room temperature away from moisture.",
        "source": "MedlinePlus / FDA Reference",
    },
    "loratadine": {
        "active_ingredient": "Loratadine (Non-Drowsy Antihistamine)",
        "common_uses": "Controls sneezing, runny nose, watery eyes, and skin allergy itching.",
        "safety_warnings": "Generally non-drowsy; check with a doctor if you have liver or kidney issues.",
        "storage_guidance": "Store in a dry place at room temperature.",
        "source": "MedlinePlus / FDA Reference",
    },
    "pantoprazole": {
        "active_ingredient": "Pantoprazole (Acidity / Stomach Acid Reducer)",
        "common_uses": "Reduces excess stomach acid to relieve acidity, heartburn, gas, and acid reflux (GERD).",
        "safety_warnings": "Usually taken before breakfast as directed. Swallow the tablet whole; do not crush or chew.",
        "storage_guidance": "Store at room temperature away from moisture.",
        "source": "MedlinePlus / FDA Reference",
    },
    "omeprazole": {
        "active_ingredient": "Omeprazole (Acidity / Acid Reducer)",
        "common_uses": "Treats frequent heartburn, acidity, acid reflux, and stomach ulcers.",
        "safety_warnings": "Swallow capsules whole before a meal. Consult a doctor if heartburn lasts more than 2 weeks.",
        "storage_guidance": "Keep tightly closed in a cool, dry place.",
        "source": "MedlinePlus / FDA Reference",
    },
    "rabeprazole": {
        "active_ingredient": "Rabeprazole (Acidity / Stomach Acid Reducer)",
        "common_uses": "Relieves acid reflux, heartburn, and stomach ulcers by lowering stomach acid.",
        "safety_warnings": "Swallow whole; do not crush or chew. Long-term daily use should be reviewed by a doctor.",
        "storage_guidance": "Keep in a dry place away from heat.",
        "source": "MedlinePlus / FDA Reference",
    },
    "ranitidine": {
        "active_ingredient": "Ranitidine / Famotidine (H2 Acid Blocker)",
        "common_uses": "Used for short-term relief of acidity, heartburn, and indigestion.",
        "safety_warnings": "Use only under current medical guidance; check with a pharmacist for approved alternatives.",
        "storage_guidance": "Store in a cool, dry place.",
        "source": "Educational Clinical Reference",
    },
    "famotidine": {
        "active_ingredient": "Famotidine (Acidity / Acid Reducer)",
        "common_uses": "Quickly reduces stomach acid to relieve heartburn and acid indigestion.",
        "safety_warnings": "Consult a doctor if you have kidney problems or trouble swallowing.",
        "storage_guidance": "Store at room temperature away from moisture.",
        "source": "MedlinePlus / FDA Reference",
    },
    "antacid": {
        "active_ingredient": "Aluminium / Magnesium Hydroxide + Simethicone",
        "common_uses": "Gives fast relief from stomach acidity, heartburn, sour stomach, and trapped gas.",
        "safety_warnings": "Leave a 2-hour gap from other tablets/antibiotics so it does not block their absorption.",
        "storage_guidance": "Store at room temperature; shake liquid bottles well before use.",
        "source": "MedlinePlus / OTC Reference",
    },
    "domperidone": {
        "active_ingredient": "Domperidone (Anti-Nausea / Digestion Aid)",
        "common_uses": "Relieves nausea, vomiting, bloating, and heaviness after meals.",
        "safety_warnings": "Take only at the dose and duration prescribed by a doctor; avoid if you have heart rhythm problems.",
        "storage_guidance": "Store below 25°C away from moisture.",
        "source": "Educational Clinical Reference",
    },
    "ondansetron": {
        "active_ingredient": "Ondansetron (Anti-Nausea & Vomiting)",
        "common_uses": "Prevents and stops nausea and vomiting.",
        "safety_warnings": "Use only as directed by a doctor; report dizziness or irregular heartbeat immediately.",
        "storage_guidance": "Store at room temperature away from light and moisture.",
        "source": "MedlinePlus / FDA Reference",
    },
    "montelukast": {
        "active_ingredient": "Montelukast (Asthma & Allergy Preventer)",
        "common_uses": "Helps prevent daily asthma symptoms and allergic sneezing/runny nose.",
        "safety_warnings": "Does NOT stop a sudden asthma attack—always keep a rescue inhaler if prescribed. Report mood or sleep changes.",
        "storage_guidance": "Store at room temperature protected from moisture and light.",
        "source": "MedlinePlus / FDA Reference",
    },
    "cefixime": {
        "active_ingredient": "Cefixime (Antibiotic)",
        "common_uses": "Treats bacterial infections of the throat, ears, chest, and urinary tract.",
        "safety_warnings": "Inform your doctor if allergic to penicillin/cephalosporins. Finish the entire prescribed course.",
        "storage_guidance": "Store in a cool, dry place.",
        "source": "MedlinePlus / FDA Reference",
    },
    "ciprofloxacin": {
        "active_ingredient": "Ciprofloxacin (Antibiotic)",
        "common_uses": "Treats bacterial urinary, stomach, and respiratory infections.",
        "safety_warnings": "Drink plenty of water; avoid taking directly with milk or antacids. Stop and see a doctor if tendon pain appears.",
        "storage_guidance": "Store at room temperature away from moisture.",
        "source": "MedlinePlus / FDA Reference",
    },
    "doxycycline": {
        "active_ingredient": "Doxycycline (Antibiotic)",
        "common_uses": "Treats bacterial skin, chest, eye, and tick-borne infections.",
        "safety_warnings": "Take with a full glass of water and sit upright for 30 minutes. Skin burns more easily in sunlight; avoid during pregnancy.",
        "storage_guidance": "Keep tightly closed away from light and heat.",
        "source": "MedlinePlus / FDA Reference",
    },
    "metronidazole": {
        "active_ingredient": "Metronidazole (Antibacterial / Antiprotozoal)",
        "common_uses": "Treats stomach, dental, and gut infections caused by bacteria or parasites.",
        "safety_warnings": "Strictly avoid alcohol while taking this medicine and for 48 hours after finishing it.",
        "storage_guidance": "Store at room temperature away from light and moisture.",
        "source": "MedlinePlus / FDA Reference",
    },
    "aceclofenac": {
        "active_ingredient": "Aceclofenac (Pain & Joint Inflammation Reliever)",
        "common_uses": "Relieves joint pain, backache, arthritis stiffness, and muscle swelling.",
        "safety_warnings": "Take after food to protect your stomach. Avoid combining with other painkillers unless prescribed.",
        "storage_guidance": "Store in a cool, dry place below 25°C.",
        "source": "Educational Clinical Reference",
    },
    "diclofenac": {
        "active_ingredient": "Diclofenac (Pain & Swelling Reliever)",
        "common_uses": "Reduces pain, swelling, and joint stiffness in muscle, dental, or arthritis pain.",
        "safety_warnings": "Take after food; frequent use can affect the stomach, kidneys, or heart. Do not mix with other NSAIDs.",
        "storage_guidance": "Store at room temperature away from heat and moisture.",
        "source": "MedlinePlus / FDA Reference",
    },
    "mefenamic acid": {
        "active_ingredient": "Mefenamic Acid + Dicyclomine (Cramp / Pain Reliever)",
        "common_uses": "Relieves stomach cramps, period pain, and mild muscle/joint pain.",
        "safety_warnings": "Take with food. Stop and consult a doctor if stomach pain, dark stools, or skin rash occurs.",
        "storage_guidance": "Store in a cool, dry place away from light.",
        "source": "MedlinePlus / Clinical Reference",
    },
    "nimesulide": {
        "active_ingredient": "Nimesulide (Pain & Fever Reliever)",
        "common_uses": "Used short-term on doctor advice for acute pain and fever.",
        "safety_warnings": "Not recommended for children under 12 or people with liver problems; use strictly as prescribed.",
        "storage_guidance": "Store in a dry place below 25°C.",
        "source": "Educational Clinical Reference",
    },
    "metformin": {
        "active_ingredient": "Metformin (Blood Sugar Control)",
        "common_uses": "Helps control high blood sugar levels in Type 2 diabetes.",
        "safety_warnings": "Take with meals to avoid stomach upset. Never stop or change your diabetes dose without consulting your doctor.",
        "storage_guidance": "Store at room temperature away from moisture.",
        "source": "MedlinePlus / FDA Reference",
    },
    "atorvastatin": {
        "active_ingredient": "Atorvastatin (Cholesterol-Lowering Medicine)",
        "common_uses": "Lowers bad cholesterol (LDL) and triglycerides to reduce heart attack and stroke risk.",
        "safety_warnings": "Report unexplained muscle pain or weakness to your doctor. Avoid heavy alcohol and grapefruit juice.",
        "storage_guidance": "Store at room temperature away from heat and moisture.",
        "source": "MedlinePlus / FDA Reference",
    },
    "amlodipine": {
        "active_ingredient": "Amlodipine (Blood Pressure Medicine)",
        "common_uses": "Lowers high blood pressure and helps prevent chest pain (angina).",
        "safety_warnings": "Do not stop suddenly without doctor advice. Mild ankle swelling or dizziness can happen initially.",
        "storage_guidance": "Store at room temperature away from light.",
        "source": "MedlinePlus / FDA Reference",
    },
    "losartan": {
        "active_ingredient": "Losartan (Blood Pressure Medicine)",
        "common_uses": "Controls high blood pressure and protects kidneys in certain diabetic patients.",
        "safety_warnings": "Do not use during pregnancy. Stand up slowly to avoid dizziness.",
        "storage_guidance": "Keep tightly closed at room temperature.",
        "source": "MedlinePlus / FDA Reference",
    },
    "telmisartan": {
        "active_ingredient": "Telmisartan (Blood Pressure Medicine)",
        "common_uses": "Helps keep high blood pressure under control and lowers heart risk.",
        "safety_warnings": "Avoid during pregnancy. Take daily at the same time as prescribed.",
        "storage_guidance": "Keep tablets inside original blister strip until ready to take.",
        "source": "MedlinePlus / FDA Reference",
    },
    "levothyroxine": {
        "active_ingredient": "Levothyroxine (Thyroid Hormone)",
        "common_uses": "Replaces low thyroid hormone in hypothyroidism to support normal energy and metabolism.",
        "safety_warnings": "Usually taken on an empty stomach early morning; keep a gap from calcium, iron, or antacids.",
        "storage_guidance": "Store away from heat, light, and bathroom humidity.",
        "source": "MedlinePlus / FDA Reference",
    },
    "vitamin c": {
        "active_ingredient": "Ascorbic Acid (Vitamin C)",
        "common_uses": "Supports immunity, skin repair, and iron absorption.",
        "safety_warnings": "Follow daily label amount; very high doses can upset the stomach.",
        "storage_guidance": "Keep tightly closed away from heat and moisture.",
        "source": "MedlinePlus Supplement Reference",
    },
    "vitamin d3": {
        "active_ingredient": "Cholecalciferol (Vitamin D3)",
        "common_uses": "Helps the body absorb calcium for stronger bones, teeth, and immunity.",
        "safety_warnings": "Avoid taking extra high doses without doctor testing, as excess Vitamin D builds up in the body.",
        "storage_guidance": "Store in a cool, dry place away from direct sunlight.",
        "source": "MedlinePlus Supplement Reference",
    },
    "calcium": {
        "active_ingredient": "Calcium + Vitamin D3 Supplement",
        "common_uses": "Supports bone strength and prevents calcium deficiency.",
        "safety_warnings": "Drink plenty of water; separate by 2 hours from thyroid tablets or certain antibiotics.",
        "storage_guidance": "Store in a cool, dry place.",
        "source": "MedlinePlus Supplement Reference",
    },
    "multivitamin": {
        "active_ingredient": "Daily Vitamins & Minerals Supplement",
        "common_uses": "Fills common nutritional gaps and supports daily energy and immunity.",
        "safety_warnings": "Take after a meal; do not exceed the recommended daily serving.",
        "storage_guidance": "Keep tightly closed in a cool, dry place out of reach of children.",
        "source": "MedlinePlus Supplement Reference",
    },
    "ors": {
        "active_ingredient": "Oral Rehydration Salts (Electrolytes + Glucose)",
        "common_uses": "Replaces lost water and salts during diarrhea, vomiting, or heat dehydration.",
        "safety_warnings": "Mix the full packet in the exact amount of clean drinking water stated on the pack.",
        "storage_guidance": "Store dry packets at room temperature; use mixed solution within 24 hours.",
        "source": "WHO / MedlinePlus Reference",
    },
}

COMMON_BRAND_ALIASES = {
    "dolo": "paracetamol",
    "dolo650": "paracetamol",
    "crocin": "paracetamol",
    "calpol": "paracetamol",
    "p650": "paracetamol",
    "paracetam0l": "paracetamol",
    "acetaminophen": "paracetamol",
    "combiflam": "ibuprofen",
    "brufen": "ibuprofen",
    "ibugesic": "ibuprofen",
    "disprin": "aspirin",
    "ecosprin": "aspirin",
    "saridon": "paracetamol",
    "pan": "pantoprazole",
    "pan40": "pantoprazole",
    "pan-d": "pantoprazole",
    "pantocid": "pantoprazole",
    "omez": "omeprazole",
    "omiz": "omeprazole",
    "razo": "rabeprazole",
    "rabeloc": "rabeprazole",
    "rantac": "ranitidine",
    "aciloc": "ranitidine",
    "gelusil": "antacid",
    "digene": "antacid",
    "eno": "antacid",
    "azithral": "azithromycin",
    "azee": "azithromycin",
    "azimax": "azithromycin",
    "augmentin": "amoxicillin",
    "clavam": "amoxicillin",
    "mox": "amoxicillin",
    "cetzine": "cetirizine",
    "okacet": "cetirizine",
    "zyrtec": "cetirizine",
    "cetrizine": "cetirizine",
    "alerd": "levocetirizine",
    "levocet": "levocetirizine",
    "allegra": "fexofenadine",
    "claritin": "loratadine",
    "montair": "montelukast",
    "montek": "montelukast",
    "sinarest": "paracetamol",
    "cheston": "cetirizine",
    "taxim": "cefixime",
    "taxim-o": "cefixime",
    "zifi": "cefixime",
    "ciplox": "ciprofloxacin",
    "metrogyl": "metronidazole",
    "flagyl": "metronidazole",
    "zerodol": "aceclofenac",
    "hifenac": "aceclofenac",
    "voveran": "diclofenac",
    "dynapar": "diclofenac",
    "volini": "diclofenac",
    "meftal": "mefenamic acid",
    "nicip": "nimesulide",
    "domstal": "domperidone",
    "vomikind": "ondansetron",
    "emeset": "ondansetron",
    "glycomet": "metformin",
    "gluconorm": "metformin",
    "atorva": "atorvastatin",
    "lipitor": "atorvastatin",
    "stamlo": "amlodipine",
    "amlong": "amlodipine",
    "losar": "losartan",
    "telma": "telmisartan",
    "telmikind": "telmisartan",
    "thyronorm": "levothyroxine",
    "eltroxin": "levothyroxine",
    "shelcal": "calcium",
    "limcee": "vitamin c",
    "celin": "vitamin c",
    "becosules": "multivitamin",
    "zincovit": "multivitamin",
    "neurobion": "multivitamin",
    "revital": "multivitamin",
    "supradyn": "multivitamin",
    "electral": "ors",
}

ALL_KNOWN_KEYWORDS = list(COMMON_MEDICINE_REFERENCE.keys()) + list(COMMON_BRAND_ALIASES.keys())


def _truncate_snippet(text, max_len=190):
    cleaned = re.sub(r"\s+", " ", (text or "")).strip()
    if len(cleaned) <= max_len:
        return cleaned
    cut = cleaned[: max_len - 3].rsplit(" ", 1)[0]
    return (cut or cleaned[: max_len - 3]) + "..."


def _simplify_medical_text(text, max_len=190):
    """Strip regulatory headers like '1 INDICATIONS AND USAGE' and return 1-2 short plain sentences."""
    cleaned = re.sub(r"\s+", " ", (text or "")).strip()
    cleaned = re.sub(
        r"^(?:\d+(?:\.\d+)?\s+)?(?:INDICATIONS AND USAGE|PURPOSE|USES|WARNINGS AND PRECAUTIONS|WARNINGS|BOXED WARNING|DO NOT USE|STORAGE AND HANDLING)\s*[:\-]?\s*",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    sentences = re.split(r"(?<=[.!?])\s+", cleaned)
    short = " ".join(sentences[:2]).strip() if sentences else cleaned
    return _truncate_snippet(short, max_len=max_len)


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
                    "common_uses": _simplify_medical_text(row["uses"], 200),
                    "safety_warnings": _simplify_medical_text(row["warnings"], 200),
                    "storage_guidance": _simplify_medical_text(row["storage_instructions"], 150),
                    "source": row["source_reference"] or "Verified Local Reference",
                    "powered_by": "Verified Medicine Database",
                }
    return None


def _rxnav_spelling_suggestion(term):
    """Ask free keyless NLM RxNav API for spelling correction if OCR misread a drug name."""
    clean = re.sub(r"[^A-Za-z0-9\s\-]", "", term or "").strip()
    if len(clean) < 4:
        return None
    try:
        resp = requests.get(
            "https://rxnav.nlm.nih.gov/REST/spellingsuggestions.json",
            params={"name": clean},
            timeout=3,
        )
        if resp.status_code == 200:
            sugg = (
                (resp.json().get("suggestionGroup") or {})
                .get("suggestionList") or {}
            ).get("suggestion") or []
            if sugg:
                return sugg[0]
    except Exception:
        pass
    return None


def _lookup_openfda(query_terms):
    """Fetch brief official label details from the public OpenFDA Drug Label API and simplify them."""
    expanded = list(query_terms[:2])
    if len(expanded) == 1:
        fixed = _rxnav_spelling_suggestion(expanded[0])
        if fixed and fixed.lower() != expanded[0].lower():
            expanded.append(fixed)

    for term in expanded:
        clean_term = re.sub(r"[^A-Za-z0-9\s\-]", "", term).strip()
        if len(clean_term) < 3:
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
            warn_list = label.get("warnings") or label.get("do_not_use") or label.get("boxed_warning") or []
            stor_list = label.get("storage_and_handling") or []

            uses_text = _simplify_medical_text(" ".join(uses_list), 200) if uses_list else ""
            warn_text = _simplify_medical_text(" ".join(warn_list), 200) if warn_list else ""
            stor_text = _simplify_medical_text(" ".join(stor_list), 140) if stor_list else "Store in a cool, dry place away from children."
            if uses_text or warn_text:
                return {
                    "medicine_name": (generic or brand or clean_term).title(),
                    "active_ingredient": _truncate_snippet(str(active), 120) or clean_term.title(),
                    "common_uses": uses_text or "Check the label or consult a doctor for approved uses.",
                    "safety_warnings": warn_text or "Read package warnings and consult a doctor or pharmacist before use.",
                    "storage_guidance": stor_text,
                    "source": "OpenFDA Drug Reference",
                    "powered_by": "OpenFDA Cloud Lookup",
                }
        except Exception:
            continue
    return None


def _lookup_wikipedia_summary(query_terms):
    """Fallback to concise Wikipedia summary ONLY if page describes a medication/drug."""
    headers = {"User-Agent": "SmartMedicineSafetySys/1.0 (educational-project)"}
    for term in query_terms[:2]:
        clean = re.sub(r"[^A-Za-z0-9\s\-]", "", term or "").strip()
        if len(clean) < 4:
            continue
        try:
            resp = requests.get(
                f"https://en.wikipedia.org/api/rest_v1/page/summary/{requests.utils.quote(clean.title())}",
                headers=headers,
                timeout=3,
            )
            if resp.status_code != 200:
                continue
            data = resp.json()
            extract = (data.get("extract") or "").strip()
            desc = (data.get("description") or "").lower()
            med_hints = ("medication", "drug", "antibiotic", "medicine", "used to treat", "antihistamine", "analgesic", "vitamin", "supplement")
            if extract and any(h in desc or h in extract.lower() for h in med_hints):
                return {
                    "medicine_name": data.get("title") or clean.title(),
                    "active_ingredient": data.get("title") or clean.title(),
                    "common_uses": _simplify_medical_text(extract, 200),
                    "safety_warnings": "Always verify exact dosage, side effects, and precautions with your doctor or printed label.",
                    "storage_guidance": "Follow storage instructions printed on the medicine strip/box.",
                    "source": "Wikipedia Medication Summary (Educational)",
                    "powered_by": "Cloud Drug Reference",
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
                if not tok:
                    continue
                if tok in COMMON_BRAND_ALIASES:
                    terms.append(COMMON_BRAND_ALIASES[tok])
                elif tok in COMMON_MEDICINE_REFERENCE:
                    terms.append(tok)
                elif len(tok) >= 5:
                    close = difflib.get_close_matches(tok, ALL_KNOWN_KEYWORDS, n=1, cutoff=0.80)
                    if close:
                        hit = close[0]
                        terms.append(COMMON_BRAND_ALIASES.get(hit, hit))
                    elif not tok.isdigit() and tok not in ("tablet", "tablets", "capsule", "capsules", "syrup", "500mg", "650mg"):
                        terms.append(tok)

    if ocr_text:
        ocr_lower = ocr_text.lower()
        for alias, target in COMMON_BRAND_ALIASES.items():
            if re.search(rf"\b{re.escape(alias)}\b", ocr_lower):
                terms.append(target)
        for known in COMMON_MEDICINE_REFERENCE:
            if re.search(rf"\b{re.escape(known)}\b", ocr_lower):
                terms.append(known)
        # Fuzzy fallback over words in OCR text (handles minor OCR typos like 'Paracetam0l')
        for word in re.findall(r"[A-Za-z0-9]{5,18}", ocr_lower):
            if word in COMMON_BRAND_ALIASES:
                terms.append(COMMON_BRAND_ALIASES[word])
            elif word in COMMON_MEDICINE_REFERENCE:
                terms.append(word)
            else:
                close = difflib.get_close_matches(word, ALL_KNOWN_KEYWORDS, n=1, cutoff=0.82)
                if close:
                    hit = close[0]
                    terms.append(COMMON_BRAND_ALIASES.get(hit, hit))

    deduped = []
    seen = set()
    for t in terms:
        tl = t.strip().lower()
        if tl and tl not in seen:
            seen.add(tl)
            deduped.append(t.strip())
    return deduped


def lookup_medicine_summary(medicine_name="", generic_name="", ocr_text="", conn=None):
    """Return a short, simple medicine summary from Local DB, Reference Map, OpenFDA, or Wikipedia."""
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
                "powered_by": "Simple Medicine Guide",
            }

    fda_hit = _lookup_openfda(terms)
    if fda_hit:
        return fda_hit

    wiki_hit = _lookup_wikipedia_summary(terms)
    if wiki_hit:
        return wiki_hit

    return None


def analyze_with_gemini(image_path=None, ocr_text="", medicine_name_hint=""):
    """Use Google Gemini API (when GEMINI_API_KEY is set) to read packaging & provide simple info."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None

    prompt = (
        "You are helping a patient understand a medicine package in VERY SIMPLE, easy-to-read English.\n"
        "Carefully look at the medicine packaging image and/or OCR text provided.\n"
        "RULES:\n"
        "1. Extract ONLY clearly visible packaging details (medicine_name, generic_name, manufacturer, batch_number, manufacturing_date, expiry_date, visible_text).\n"
        "2. Dates MUST be YYYY-MM-DD (if only MM/YY is visible, use last day of month for expiry_date and 1st for manufacturing_date). If unreadable or missing, return \"\". NEVER guess.\n"
        "3. Write common_uses, safety_warnings, and storage_guidance in 1-2 VERY SIMPLE, everyday sentences (easy to read in 5 seconds, no complex medical jargon). Never prescribe personal doses or diagnose.\n"
        "Return valid JSON ONLY with keys: medicine_name, generic_name, manufacturer, batch_number, manufacturing_date, expiry_date, visible_text, common_uses, safety_warnings, storage_guidance."
    )
    if medicine_name_hint:
        prompt += f"\nDetected or typed medicine name: {medicine_name_hint}"
    if ocr_text:
        prompt += f"\nOCR text:\n{ocr_text[:2000]}"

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
                "common_uses": _simplify_medical_text(parsed.get("common_uses") or "", 200),
                "safety_warnings": _simplify_medical_text(parsed.get("safety_warnings") or "", 200),
                "storage_guidance": _simplify_medical_text(parsed.get("storage_guidance") or "", 140),
                "source": f"Google Gemini AI ({GEMINI_MODEL}) — Verify with printed label & doctor",
                "powered_by": "Gemini AI Summary",
            }
            if (parsed.get("common_uses") or parsed.get("safety_warnings"))
            else None,
        }
    except Exception:
        return None


_TRANSLATION_CACHE = {}


def normalize_lang_code(lang_code):
    """Normalize browser/select language tags like 'mr-IN' or 'hi_IN' to TTS/translate codes."""
    raw = (lang_code or "en").strip().replace("_", "-")
    if not raw:
        return "en"
    lower = raw.lower()
    if lower in ("zh-cn", "zh-hans"):
        return "zh-CN"
    if lower in ("zh-tw", "zh-hant"):
        return "zh-TW"
    base = re.split(r"[-]", lower)[0]
    if not re.match(r"^[a-z]{2,3}$", base):
        return "en"
    return base


def translate_medicine_text(text, target_lang="en"):
    """Translate medicine explanation text cleanly into target_lang (e.g., 'mr', 'hi', 'es')."""
    clean_text = (text or "").strip()
    if not clean_text:
        return ""
    lang = normalize_lang_code(target_lang)
    if lang == "en":
        return clean_text

    cache_key = (lang, clean_text)
    if cache_key in _TRANSLATION_CACHE:
        return _TRANSLATION_CACHE[cache_key]

    translated = None

    # 1. Optional Gemini translation if GEMINI_API_KEY is configured
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if api_key:
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
            prompt = (
                f"Translate the following medicine information accurately into simple language code '{lang}'. "
                "Keep medicine brand names, generic names, numbers, and dates clear. Return ONLY the translated text.\n\n"
                f"{clean_text[:3000]}"
            )
            resp = requests.post(
                url,
                params={"key": api_key},
                json={"contents": [{"parts": [{"text": prompt}]}]},
                timeout=10,
            )
            if resp.status_code == 200:
                cands = resp.json().get("candidates") or []
                if cands:
                    out = (
                        ((cands[0].get("content") or {}).get("parts") or [{}])[0]
                        .get("text", "")
                        .strip()
                    )
                    if out:
                        translated = out
        except Exception:
            pass

    # 2. Keyless Google Translate endpoint (chunked so long texts never fail URL limits)
    if not translated:
        text_chunks = _chunk_text_for_tts(clean_text, max_chars=700)
        translated_chunks = []
        headers = {"User-Agent": "Mozilla/5.0"}
        for chunk in text_chunks:
            part_out = None
            try:
                resp = requests.get(
                    "https://translate.googleapis.com/translate_a/single",
                    params={
                        "client": "gtx",
                        "sl": "auto",
                        "tl": lang,
                        "dt": "t",
                        "q": chunk,
                    },
                    headers=headers,
                    timeout=6,
                )
                if resp.status_code == 200:
                    payload = resp.json()
                    if isinstance(payload, list) and payload and isinstance(payload[0], list):
                        joined = "".join(
                            seg[0] for seg in payload[0] if isinstance(seg, list) and seg and seg[0]
                        ).strip()
                        if joined:
                            part_out = joined
            except Exception:
                pass
            if not part_out and len(chunk) <= 450:
                try:
                    mm = requests.get(
                        "https://api.mymemory.translated.net/get",
                        params={"q": chunk, "langpair": f"en|{lang}"},
                        timeout=5,
                    )
                    if mm.status_code == 200:
                        out = ((mm.json().get("responseData") or {}).get("translatedText") or "").strip()
                        if out and "MYMEMORY WARNING" not in out.upper():
                            part_out = out
                except Exception:
                    pass
            translated_chunks.append(part_out or chunk)

        combined = " ".join(translated_chunks).strip()
        if combined and combined != clean_text:
            translated = combined

    result = translated or clean_text
    if translated:
        if len(_TRANSLATION_CACHE) > 256:
            _TRANSLATION_CACHE.clear()
        _TRANSLATION_CACHE[cache_key] = result
    return result


def _chunk_text_for_tts(text, max_chars=170):
    clean = re.sub(r"\s+", " ", (text or "")).strip()
    if not clean:
        return []
    sentences = re.split(r"(?<=[.!?।])\s+", clean)
    chunks = []
    current = ""
    for sent in sentences:
        if len(sent) > max_chars:
            words = sent.split(" ")
            for w in words:
                if len(current) + len(w) + 1 > max_chars:
                    if current:
                        chunks.append(current.strip())
                    current = w
                else:
                    current = f"{current} {w}".strip()
        elif len(current) + len(sent) + 1 > max_chars:
            if current:
                chunks.append(current.strip())
            current = sent
        else:
            current = f"{current} {sent}".strip()
    if current:
        chunks.append(current.strip())
    return chunks


def synthesize_speech_audio(text, target_lang="en"):
    """Fetch MP3 speech bytes in target_lang as a reliable fallback when browser TTS lacks a voice."""
    lang = normalize_lang_code(target_lang)
    chunks = _chunk_text_for_tts(text, max_chars=170)
    if not chunks:
        return b""

    audio_parts = []
    headers = {"User-Agent": "Mozilla/5.0"}
    endpoints = (
        ("https://translate.google.com/translate_tts", "tw-ob"),
        ("https://translate.googleapis.com/translate_tts", "gtx"),
    )
    for chunk in chunks[:18]:
        chunk_bytes = b""
        for base_url, client_id in endpoints:
            try:
                resp = requests.get(
                    base_url,
                    params={
                        "ie": "UTF-8",
                        "client": client_id,
                        "tl": lang,
                        "q": chunk,
                    },
                    headers=headers,
                    timeout=6,
                )
                if resp.status_code == 200 and resp.content:
                    chunk_bytes = resp.content
                    break
            except Exception:
                continue
        if chunk_bytes:
            audio_parts.append(chunk_bytes)

    return b"".join(audio_parts)
