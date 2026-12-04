import mimetypes
import os

import requests


def _supabase_storage_config():
    """Return (url, key, bucket) if Supabase Storage is configured, else None."""
    url = (os.environ.get("SUPABASE_URL") or "").strip().rstrip("/")
    key = (
        os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
        or os.environ.get("SUPABASE_KEY")
        or ""
    ).strip()
    bucket = (os.environ.get("SUPABASE_BUCKET") or "medicine-scans").strip()
    if url and key:
        return url, key, bucket
    return None


def is_supabase_storage_enabled():
    """Return True if Supabase Storage credentials are present in environment."""
    return _supabase_storage_config() is not None


def upload_scan_to_supabase(local_path, filename):
    """Upload a validated local scan image to Supabase Storage if configured."""
    cfg = _supabase_storage_config()
    if not cfg:
        return False
    base_url, key, bucket = cfg
    mime_type, _ = mimetypes.guess_type(filename)
    headers = {
        "Authorization": f"Bearer {key}",
        "apikey": key,
        "Content-Type": mime_type or "application/octet-stream",
        "x-upsert": "true",
    }
    endpoint = f"{base_url}/storage/v1/object/{bucket}/{filename}"
    try:
        with open(local_path, "rb") as fh:
            resp = requests.post(endpoint, headers=headers, data=fh, timeout=15)
        return resp.status_code in (200, 201)
    except Exception:
        return False


def download_scan_from_supabase(filename):
    """Download a scan image from Supabase Storage, returning (bytes, content_type) or (None, None)."""
    cfg = _supabase_storage_config()
    if not cfg:
        return None, None
    base_url, key, bucket = cfg
    headers = {
        "Authorization": f"Bearer {key}",
        "apikey": key,
    }
    endpoint = f"{base_url}/storage/v1/object/{bucket}/{filename}"
    try:
        resp = requests.get(endpoint, headers=headers, timeout=15)
        if resp.status_code == 200:
            ct = resp.headers.get("Content-Type") or mimetypes.guess_type(filename)[0] or "application/octet-stream"
            return resp.content, ct
    except Exception:
        pass
    return None, None


def delete_scan_from_supabase(filename):
    """Delete a scan image from Supabase Storage if configured."""
    cfg = _supabase_storage_config()
    if not cfg or not filename:
        return
    base_url, key, bucket = cfg
    headers = {
        "Authorization": f"Bearer {key}",
        "apikey": key,
    }
    endpoint = f"{base_url}/storage/v1/object/{bucket}/{filename}"
    try:
        requests.delete(endpoint, headers=headers, timeout=10)
    except Exception:
        pass
