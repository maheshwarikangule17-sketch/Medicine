import calendar
import os
import re
import shutil
from datetime import datetime

import cv2
import pytesseract

MONTH_MAP = {
    "JAN": 1, "JANUARY": 1,
    "FEB": 2, "FEBRUARY": 2,
    "MAR": 3, "MARCH": 3,
    "APR": 4, "APRIL": 4,
    "MAY": 5,
    "JUN": 6, "JUNE": 6,
    "JUL": 7, "JULY": 7,
    "AUG": 8, "AUGUST": 8,
    "SEP": 9, "SEPT": 9, "SEPTEMBER": 9,
    "OCT": 10, "OCTOBER": 10,
    "NOV": 11, "NOVEMBER": 11,
    "DEC": 12, "DECEMBER": 12,
}


def find_tesseract_cmd():
    """Locate the Tesseract OCR executable across PATH and common install directories."""
    env_cmd = os.environ.get("TESSERACT_CMD", "").strip()
    if env_cmd and os.path.isfile(env_cmd):
        return env_cmd

    which_cmd = shutil.which("tesseract")
    if which_cmd:
        return which_cmd

    common_paths = [
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
        os.path.join(
            os.environ.get("LOCALAPPDATA", ""),
            "Programs",
            "Tesseract-OCR",
            "tesseract.exe",
        ),
        "/usr/bin/tesseract",
        "/usr/local/bin/tesseract",
        "/opt/homebrew/bin/tesseract",
    ]
    for path in common_paths:
        if path and os.path.isfile(path):
            return path
    return None


def preprocess_image_opencv(image_path):
    """
    Process a medicine packaging image with OpenCV to improve OCR readability.
    Returns a list of preprocessed grayscale/binary numpy arrays.
    """
    img = cv2.imread(image_path)
    if img is None:
        raise ValueError("Unable to read the uploaded image file.")

    # Upscale small images so small printed text (batch/expiry) is clearer
    height, width = img.shape[:2]
    if width < 1000:
        scale = 1000.0 / max(width, 1)
        img = cv2.resize(
            img, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC
        )

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    # Denoise while preserving edges
    denoised = cv2.bilateralFilter(gray, 9, 75, 75)

    # Enhance local contrast using CLAHE
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(denoised)

    # Otsu binarization
    _, otsu = cv2.threshold(
        enhanced, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU
    )

    # Adaptive thresholding (helpful for uneven lighting on glossy blister packs)
    adaptive = cv2.adaptiveThreshold(
        enhanced,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY,
        31,
        11,
    )

    return [enhanced, otsu, adaptive]


def _normalize_year(year_str):
    year = int(year_str)
    if year < 100:
        year += 2000 if year <= 79 else 1900
    return year


def parse_date_string(raw_date, is_expiry=False):
    """
    Cautiously parse common packaging date formats into YYYY-MM-DD.
    Returns (iso_date, note) or (None, None) if uncertain/invalid.
    """
    if not raw_date:
        return None, None

    cleaned = raw_date.strip().upper()
    cleaned = re.sub(r"\s+", " ", cleaned)

    # 1. YYYY-MM-DD, YYYY/MM/DD, or YYYY MM DD
    m = re.match(r"^(\d{4})[-/.\s]+(\d{1,2})[-/.\s]+(\d{1,2})$", cleaned)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            return datetime(y, mo, d).strftime("%Y-%m-%d"), None
        except ValueError:
            return None, None

    # 2. DD/MM/YYYY, DD-MM-YYYY, DD MM YY, etc.
    m = re.match(r"^(\d{1,2})[-/.\s]+(\d{1,2})[-/.\s]+(\d{2,4})$", cleaned)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), _normalize_year(m.group(3))
        try:
            return datetime(y, mo, d).strftime("%Y-%m-%d"), None
        except ValueError:
            return None, None

    # 3. MM/YYYY, MM-YYYY, MM YY, etc.
    m = re.match(r"^(\d{1,2})[-/.\s]+(\d{2,4})$", cleaned)
    if m:
        mo, y = int(m.group(1)), _normalize_year(m.group(2))
        if 1 <= mo <= 12 and 1990 <= y <= 2099:
            last_day = calendar.monthrange(y, mo)[1]
            day = last_day if is_expiry else 1
            note = (
                f"Only month/year ({mo:02d}/{y}) detected; "
                f"day set to {'month end' if is_expiry else '1st of month'}—please confirm exact label."
            )
            return f"{y:04d}-{mo:02d}-{day:02d}", note

    # 4. MMM YYYY or MMM-YYYY or MMM YY (e.g., DEC 2027, NOV-26)
    m = re.match(r"^([A-Z]{3,9})[-/.\s]+(\d{2,4})$", cleaned)
    if m and m.group(1) in MONTH_MAP:
        mo = MONTH_MAP[m.group(1)]
        y = _normalize_year(m.group(2))
        if 1990 <= y <= 2099:
            last_day = calendar.monthrange(y, mo)[1]
            day = last_day if is_expiry else 1
            note = (
                f"Only month/year ({m.group(1)} {y}) detected; "
                f"day set to {'month end' if is_expiry else '1st of month'}—please confirm exact label."
            )
            return f"{y:04d}-{mo:02d}-{day:02d}", note

    # 5. DD MMM YYYY (e.g., 15 AUG 2027)
    m = re.match(r"^(\d{1,2})[-/.\s]+([A-Z]{3,9})[-/.\s]+(\d{2,4})$", cleaned)
    if m and m.group(2) in MONTH_MAP:
        d = int(m.group(1))
        mo = MONTH_MAP[m.group(2)]
        y = _normalize_year(m.group(3))
        try:
            return datetime(y, mo, d).strftime("%Y-%m-%d"), None
        except ValueError:
            return None, None

    return None, None


def parse_ocr_fields(raw_text, known_medicines=None):
    """
    Cautiously extract medicine packaging fields from OCR text.
    Never guesses missing names or dates; marks uncertain fields clearly.
    """
    fields = {
        "medicine_name": "",
        "generic_name": "",
        "manufacturer": "",
        "batch_number": "",
        "manufacturing_date": "",
        "expiry_date": "",
    }
    notes = []

    if not raw_text or not raw_text.strip():
        return fields, [
            "No readable text was extracted. Please enter details manually from the package."
        ]

    # Match against known medicine brand/generic names only if explicitly present
    text_lower = raw_text.lower()
    if known_medicines:
        for med in known_medicines:
            candidates = []
            for key in ("generic_name", "brand_name"):
                val = (med.get(key) or "").strip()
                # Split reference names like "Tylenol / Crocin (Reference)"
                cleaned = re.sub(r"\(.*?\)", "", val)
                for part in cleaned.split("/"):
                    token = part.strip()
                    if len(token) >= 4:
                        candidates.append(token)
            matched = False
            for token in candidates:
                if re.search(rf"\b{re.escape(token.lower())}\b", text_lower):
                    fields["medicine_name"] = token
                    matched = True
                    break
            if matched:
                break

    if not fields["medicine_name"]:
        import difflib
        from ai_medicine_utils import (
            ALL_KNOWN_KEYWORDS,
            COMMON_BRAND_ALIASES,
            COMMON_MEDICINE_REFERENCE,
        )

        for alias, generic_val in COMMON_BRAND_ALIASES.items():
            if re.search(rf"\b{re.escape(alias)}\b", text_lower):
                fields["medicine_name"] = alias.title()
                fields["generic_name"] = generic_val.title()
                break

        if not fields["medicine_name"]:
            for med_key in COMMON_MEDICINE_REFERENCE:
                if re.search(rf"\b{re.escape(med_key)}\b", text_lower):
                    fields["medicine_name"] = med_key.title()
                    fields["generic_name"] = med_key.title()
                    break

        if not fields["medicine_name"]:
            for word in re.findall(r"[A-Za-z0-9]{5,18}", text_lower):
                close = difflib.get_close_matches(word, ALL_KNOWN_KEYWORDS, n=1, cutoff=0.80)
                if close:
                    hit = close[0]
                    fields["medicine_name"] = hit.title()
                    fields["generic_name"] = COMMON_BRAND_ALIASES.get(hit, hit).title()
                    break

        if not fields["medicine_name"]:
            suffix_match = re.search(
                r"\b([A-Za-z]{4,}(?:mycin|cillin|prazole|statin|sartan|olol|dipine|floxacin|cetam|fenac|conazole|tidine|zolam|zepam|gliptin|formin|iramine|tadine|phylline))\b",
                raw_text,
                re.IGNORECASE,
            )
            if suffix_match:
                candidate = suffix_match.group(1).strip().title()
                fields["medicine_name"] = candidate
                fields["generic_name"] = candidate

        if not fields["medicine_name"]:
            dosage_line = re.search(
                r"\b([A-Za-z][A-Za-z\-]{3,20})\s+(?:\d+\s*(?:MG|MCG|ML|G)\b|TABLETS?\b|CAPSULES?\b|SYRUP\b|I\.?P\.?\b|B\.?P\.?\b|U\.?S\.?P\.?\b)",
                raw_text,
                re.IGNORECASE,
            )
            if dosage_line:
                cand = dosage_line.group(1).strip()
                if cand.upper() not in {
                    "BATCH", "EXPIRY", "DATE", "STORE", "KEEP", "DOSE",
                    "EACH", "FILM", "COATED", "CONTAINS", "INDIA", "MADE",
                }:
                    fields["medicine_name"] = cand.title()

    if not fields["medicine_name"]:
        notes.append(
            "Medicine name could not be verified automatically from the OCR text. Please enter or confirm it manually."
        )

    # Batch / Lot number
    batch_pattern = re.search(
        r"(?:BATCH\s*(?:NO\.?|NUMBER|#)?|B\.?\s*NO\.?|LOT\s*(?:NO\.?|NUMBER|#)?)\s*[:.\-]?\s*([A-Z0-9][A-Z0-9\-/]{2,20})",
        raw_text,
        re.IGNORECASE,
    )
    if batch_pattern:
        fields["batch_number"] = batch_pattern.group(1).strip()
    else:
        notes.append("Batch/Lot number was not clearly detected.")

    sep = r"(?:[ \t]*[-/.][ \t]*|[ \t]+)"
    date_expr = (
        rf"(\d{{4}}{sep}\d{{1,2}}{sep}\d{{1,2}}"
        rf"|\d{{1,2}}{sep}\d{{1,2}}{sep}\d{{2,4}}"
        rf"|\d{{1,2}}{sep}\d{{2,4}}"
        r"|\d{1,2}[-/. \t]+[A-Za-z]{3,9}[-/. \t]+\d{2,4}"
        r"|[A-Za-z]{3,9}[-/. \t]+\d{2,4})"
    )

    # Manufacturing date
    mfg_pattern = re.search(
        rf"(?:MFG[\s,.:;\-]*(?:DATE|DT\.?)?|MFD[\s,.:;\-]*|MANUFACTURING\s*DATE)\s*[:.\-]?\s*{date_expr}",
        raw_text,
        re.IGNORECASE,
    )
    if mfg_pattern:
        parsed_mfg, mfg_note = parse_date_string(mfg_pattern.group(1), is_expiry=False)
        if parsed_mfg:
            fields["manufacturing_date"] = parsed_mfg
            if mfg_note:
                notes.append(f"MFG date: {mfg_note}")
        else:
            notes.append("Manufacturing date text was ambiguous and left blank.")
    else:
        notes.append("Manufacturing date was not detected.")

    # Expiry date
    exp_pattern = re.search(
        rf"(?:EXP[\s,.:;\-]*(?:DATE|DT\.?)?|EXPIRY\s*(?:DATE)?|USE\s*BEFORE|BEST\s*BEFORE)\s*[:.\-]?\s*{date_expr}",
        raw_text,
        re.IGNORECASE,
    )
    if exp_pattern:
        parsed_exp, exp_note = parse_date_string(exp_pattern.group(1), is_expiry=True)
        if parsed_exp:
            fields["expiry_date"] = parsed_exp
            if exp_note:
                notes.append(f"EXP date: {exp_note}")
        else:
            notes.append("Expiry date text was ambiguous and left blank.")
    else:
        notes.append(
            "Expiry date was not clearly detected—never assume an unreadable expiry date."
        )

    # Manufacturer
    mfg_by_pattern = re.search(
        r"(?:MFG\.?\s*BY|MANUFACTURED\s*BY|MARKETED\s*BY)\s*[:.\-]?\s*([^\n\r]{3,80})",
        raw_text,
        re.IGNORECASE,
    )
    if mfg_by_pattern:
        fields["manufacturer"] = mfg_by_pattern.group(1).strip(" .,-:")

    return fields, notes


def extract_medicine_details(image_path, known_medicines=None):
    """
    Preprocess packaging image with OpenCV and run Tesseract OCR via pytesseract.
    Returns a dictionary containing ocr_available, raw_text, fields, notes, and error.
    """
    tesseract_cmd = find_tesseract_cmd()
    if not tesseract_cmd:
        return {
            "ocr_available": False,
            "raw_text": "",
            "fields": {
                "medicine_name": "",
                "manufacturer": "",
                "batch_number": "",
                "manufacturing_date": "",
                "expiry_date": "",
            },
            "notes": [
                "Tesseract OCR engine was not found on this machine. "
                "OpenCV image preprocessing ran, but automatic text extraction requires Tesseract OCR installed. "
                "You can still enter the label details manually below and save this scan."
            ],
            "error": "Tesseract OCR executable not found.",
        }

    pytesseract.pytesseract.tesseract_cmd = tesseract_cmd

    try:
        variants = preprocess_image_opencv(image_path)
    except Exception as exc:
        return {
            "ocr_available": True,
            "raw_text": "",
            "fields": {
                "medicine_name": "",
                "manufacturer": "",
                "batch_number": "",
                "manufacturing_date": "",
                "expiry_date": "",
            },
            "notes": ["Image could not be processed by OpenCV."],
            "error": str(exc),
        }

    best_text = ""
    try:
        for img_variant in variants:
            text = pytesseract.image_to_string(
                img_variant, config="--oem 3 --psm 6"
            )
            cleaned = (text or "").strip()
            if len(cleaned) > len(best_text):
                best_text = cleaned
            # If we already captured rich text with batch or expiry keywords, stop early
            if len(cleaned) > 30 and re.search(
                r"(EXP|MFG|BATCH|LOT)", cleaned, re.IGNORECASE
            ):
                best_text = cleaned
                break
    except pytesseract.TesseractNotFoundError:
        return {
            "ocr_available": False,
            "raw_text": "",
            "fields": {
                "medicine_name": "",
                "manufacturer": "",
                "batch_number": "",
                "manufacturing_date": "",
                "expiry_date": "",
            },
            "notes": [
                "Tesseract OCR executable could not be invoked. Please enter details manually."
            ],
            "error": "Tesseract OCR executable not found.",
        }
    except Exception as exc:
        return {
            "ocr_available": True,
            "raw_text": "",
            "fields": {
                "medicine_name": "",
                "manufacturer": "",
                "batch_number": "",
                "manufacturing_date": "",
                "expiry_date": "",
            },
            "notes": ["OCR failed to read this image. Please enter details manually."],
            "error": str(exc),
        }

    fields, notes = parse_ocr_fields(best_text, known_medicines=known_medicines)

    if not best_text:
        return {
            "ocr_available": True,
            "raw_text": "",
            "fields": fields,
            "notes": [
                "No readable text could be extracted from the uploaded image. "
                "Try a clearer, well-lit photo or enter the label information manually."
            ],
            "error": None,
        }

    return {
        "ocr_available": True,
        "raw_text": best_text,
        "fields": fields,
        "notes": notes,
        "error": None,
    }
