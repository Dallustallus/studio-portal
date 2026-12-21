"""Encrypt small secrets at rest with Windows DPAPI (stdlib / ctypes only).

Stored form: ``dpapi:v1:`` + base64(CryptProtectData blob). Tied to the current
Windows user — same machine/user restores work; another PC or account cannot
decrypt until the user re-enters the secret.

On non-Windows, protect/unprotect are pass-throughs (legacy plaintext). Values
without the prefix are treated as plaintext for migration.
"""
from __future__ import annotations

import base64
import json
import logging
import sqlite3
import sys
from typing import Any

log = logging.getLogger(__name__)

PREFIX = "dpapi:v1:"
_failed_logged = False


def is_protected(value: str | None) -> bool:
    return bool(value) and str(value).startswith(PREFIX)


def protect(text: str | None) -> str:
    """Encrypt plaintext for storage. Empty stays empty. Already-protected values are left alone."""
    raw = text or ""
    if not raw:
        return ""
    if is_protected(raw):
        return raw
    if sys.platform != "win32":
        return raw
    blob = _dpapi_protect(raw.encode("utf-8"))
    return PREFIX + base64.b64encode(blob).decode("ascii")


def unprotect(stored: str | None) -> str:
    """Decrypt a stored value. Legacy plaintext (no prefix) is returned as-is."""
    raw = stored or ""
    if not raw:
        return ""
    if not is_protected(raw):
        return raw
    if sys.platform != "win32":
        _log_unprotect_fail("DPAPI ciphertext on non-Windows")
        return ""
    try:
        blob = base64.b64decode(raw[len(PREFIX) :])
        return _dpapi_unprotect(blob).decode("utf-8")
    except Exception as e:
        _log_unprotect_fail(str(e))
        return ""


def _log_unprotect_fail(detail: str) -> None:
    global _failed_logged
    if _failed_logged:
        return
    _failed_logged = True
    log.warning(
        "Could not decrypt a stored secret (%s). "
        "Restoring a backup on another Windows user/PC leaves API keys and licence serials blank until re-entered.",
        detail,
    )


# ------------------------------------------------------------------ Windows DPAPI
def _dpapi_protect(data: bytes) -> bytes:
    import ctypes
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = DATA_BLOB()
    crypt32 = ctypes.windll.crypt32
    if not crypt32.CryptProtectData(
        ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)
    ):
        raise OSError(f"CryptProtectData failed ({ctypes.get_last_error()})")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


def _dpapi_unprotect(blob: bytes) -> bytes:
    import ctypes
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(blob, len(blob))
    blob_in = DATA_BLOB(len(blob), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = DATA_BLOB()
    crypt32 = ctypes.windll.crypt32
    if not crypt32.CryptUnprotectData(
        ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)
    ):
        raise OSError(f"CryptUnprotectData failed ({ctypes.get_last_error()})")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


# ------------------------------------------------------------------ migration
def migrate_db(db: sqlite3.Connection) -> int:
    """Re-encrypt any plaintext assistant api_key / licence_serial. Idempotent. Returns rows touched."""
    n = 0
    row = db.execute("SELECT value FROM app_settings WHERE key = ?", ("assistant",)).fetchone()
    if row:
        try:
            data: dict[str, Any] = json.loads(row[0])
        except (TypeError, json.JSONDecodeError):
            data = {}
        changed = False
        key = data.get("api_key") or ""
        if key and not is_protected(key):
            data["api_key"] = protect(key)
            changed = True
        providers = data.get("providers")
        if isinstance(providers, list):
            for item in providers:
                if not isinstance(item, dict):
                    continue
                pk = item.get("api_key") or ""
                if pk and not is_protected(pk):
                    item["api_key"] = protect(pk)
                    changed = True
        if changed:
            db.execute(
                "UPDATE app_settings SET value = ? WHERE key = ?",
                (json.dumps(data), "assistant"),
            )
            n += 1
    try:
        rows = db.execute(
            "SELECT id, licence_serial FROM plugins WHERE licence_serial != ''"
        ).fetchall()
    except sqlite3.OperationalError:
        return n
    for pid, serial in rows:
        if serial and not is_protected(serial):
            db.execute("UPDATE plugins SET licence_serial = ? WHERE id = ?", (protect(serial), pid))
            n += 1
    return n
