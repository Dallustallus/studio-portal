"""Studio-wide manuals (Cubase, mastering, …) for producer-chat RAG.

Upload one PDF, or point at a docs folder (recursive). Category comes from
subfolder names (Cubase / Mastering / …); you can retag afterwards. Filenames
do not need a special scheme unless you want them to match later.
"""
from __future__ import annotations

import json
import logging
import shutil
import threading
import uuid
from pathlib import Path

from flask import current_app

from ..db import get_db, get_setting, one, rows, set_setting
from . import assistant as asst
from . import manuals as man

log = logging.getLogger(__name__)

CATEGORIES = ("cubase", "mastering", "mixing", "general")
CATEGORY_LABELS = {
    "cubase": "Cubase",
    "mastering": "Mastering",
    "mixing": "Mixing",
    "general": "General",
}
# Subfolder / path tokens → category
_CATEGORY_ALIASES = {
    "cubase": "cubase",
    "steinberg": "cubase",
    "nuendo": "cubase",
    "mastering": "mastering",
    "master": "mastering",
    "masters": "mastering",
    "mixing": "mixing",
    "mix": "mixing",
    "general": "general",
    "docs": "general",
    "manuals": "general",
}

DOCS_DEFAULTS = {
    "folder": "",
    "watch": True,
}


def docs_settings() -> dict:
    raw = get_setting("studio_docs", {}) or {}
    return {**DOCS_DEFAULTS, **raw}


def save_docs_settings(raw: dict | None) -> dict:
    prev = docs_settings()
    d = raw or {}
    folder = str(d.get("folder", prev.get("folder") or "")).strip()
    if folder:
        p = Path(folder).expanduser()
        if p.exists() and not p.is_dir():
            raise ValueError("That path is a file, not a folder.")
        folder = str(p)
    out = {
        "folder": folder,
        "watch": bool(d["watch"]) if "watch" in d else bool(prev.get("watch")),
    }
    set_setting("studio_docs", out)
    return out


def list_manuals(category: str | None = None) -> list[dict]:
    if category:
        cat = _norm_category(category)
        ms = rows(
            "SELECT * FROM studio_manuals WHERE category = ? ORDER BY id",
            (cat,),
        )
    else:
        ms = rows("SELECT * FROM studio_manuals ORDER BY category, id")
    return [_public(m) for m in ms]


def _public(m: dict) -> dict:
    return {
        "id": m["id"],
        "category": m["category"],
        "category_label": CATEGORY_LABELS.get(m["category"], m["category"]),
        "original_name": m["original_name"],
        "source_path": m.get("source_path") or "",
        "pages": m["pages"],
        "chunk_count": m["chunk_count"],
        "index_done": int(m.get("index_done") or 0),
        "status": m["status"],
        "error": m["error"] or "",
        "created_at": m["created_at"],
        "watched": bool(m.get("source_path")),
    }


def _norm_category(raw: str | None) -> str:
    c = (raw or "general").strip().lower()
    return c if c in CATEGORIES else "general"


def infer_category(root: Path, pdf: Path) -> str:
    """Category from path segments under the watched root (subfolders), else general."""
    try:
        rel = pdf.resolve().relative_to(root.resolve())
    except ValueError:
        return "general"
    parts = [p.lower() for p in rel.parts[:-1]]  # folders only
    # Prefer the deepest matching folder
    for part in reversed(parts):
        key = part.strip().replace(" ", "").replace("-", "").replace("_", "")
        # try raw then stripped aliases
        for candidate in (part, key):
            if candidate in _CATEGORY_ALIASES:
                return _CATEGORY_ALIASES[candidate]
            for alias, cat in _CATEGORY_ALIASES.items():
                if alias in candidate:
                    return cat
    return "general"


def set_category(manual_id: int, category: str) -> dict:
    m = one("SELECT * FROM studio_manuals WHERE id = ?", (manual_id,))
    if not m:
        raise LookupError("Manual not found.")
    cat = _norm_category(category)
    db = get_db()
    db.execute("UPDATE studio_manuals SET category = ? WHERE id = ?", (cat, manual_id))
    db.commit()
    return _public(one("SELECT * FROM studio_manuals WHERE id = ?", (manual_id,)))


def save_upload(file_storage, category: str = "general") -> dict:
    if not man.pypdf_available():
        raise ValueError(
            "PDF support isn’t installed. Run: pip install -r requirements-assistant.txt"
        )
    name = (file_storage.filename or "manual.pdf").strip()
    if not name.lower().endswith(".pdf"):
        raise ValueError("Only PDF manuals are supported.")
    data = file_storage.read(man.MAX_PDF_BYTES + 1)
    if len(data) > man.MAX_PDF_BYTES:
        raise ValueError("PDF is too large (max 80 MB).")
    if not data:
        raise ValueError("Empty file.")

    cat = _norm_category(category)
    stored = f"studio-{uuid.uuid4().hex}.pdf"
    path = man.manuals_dir() / stored
    path.write_bytes(data)

    db = get_db()
    cur = db.execute(
        "INSERT INTO studio_manuals (category, filename, original_name, status) "
        "VALUES (?, ?, ?, 'pending')",
        (cat, stored, name[:200]),
    )
    mid = cur.lastrowid
    db.commit()
    schedule_index(current_app._get_current_object(), mid)
    return _public(one("SELECT * FROM studio_manuals WHERE id = ?", (mid,)))


def schedule_index(app, manual_id: int) -> None:
    def run():
        with app.app_context():
            try:
                index_manual(manual_id)
            except Exception as e:
                log.exception("studio manual index failed id=%s", manual_id)
                db = get_db()
                db.execute(
                    "UPDATE studio_manuals SET status='error', error=? WHERE id=?",
                    (str(e)[:500], manual_id),
                )
                db.commit()

    threading.Thread(target=run, name=f"studio-index-{manual_id}", daemon=True).start()


def index_manual(manual_id: int) -> None:
    m = one("SELECT * FROM studio_manuals WHERE id = ?", (manual_id,))
    if not m:
        return
    settings = asst.embed_settings(asst.load_settings(get_setting("assistant", asst.DEFAULTS)))
    if not (settings.get("embedding_model") or "").strip():
        raise ValueError("Set an embedding model in Settings → Assistant.")
    if not (settings.get("base_url") or "").strip():
        raise ValueError("Set the assistant base URL in Settings → Assistant.")

    path = man.manuals_dir() / m["filename"]
    if not path.is_file():
        raise ValueError("Manual file missing on disk.")

    man._set_index_progress("studio_manuals", manual_id, pages=0, chunk_count=0, index_done=0)
    pages = man._extract_pages(path)
    chunks = man._chunk_pages(pages)
    if not chunks:
        raise ValueError("No extractable text in that PDF (it may be scanned images only).")

    man._set_index_progress(
        "studio_manuals", manual_id, pages=len(pages), chunk_count=len(chunks), index_done=0
    )

    def on_prog(done: int, total: int) -> None:
        man._set_index_progress(
            "studio_manuals", manual_id, pages=len(pages), chunk_count=total, index_done=done
        )

    embeddings = man._embed_texts(settings, [c["text"] for c in chunks], on_progress=on_prog)

    db = get_db()
    db.execute("DELETE FROM studio_chunks WHERE manual_id = ?", (manual_id,))
    for i, (ch, emb) in enumerate(zip(chunks, embeddings)):
        db.execute(
            "INSERT INTO studio_chunks (manual_id, page, ord, text, embedding) "
            "VALUES (?, ?, ?, ?, ?)",
            (manual_id, ch["page"], i, ch["text"], json.dumps(emb)),
        )
    db.execute(
        "UPDATE studio_manuals SET status='ready', error='', pages=?, chunk_count=?, index_done=? WHERE id=?",
        (len(pages), len(chunks), len(chunks), manual_id),
    )
    db.commit()


def delete_manual(manual_id: int) -> dict:
    from . import activity, trash

    m = one("SELECT * FROM studio_manuals WHERE id = ?", (manual_id,))
    if not m:
        raise LookupError("Manual not found.")
    db = get_db()
    u = trash.stash(
        db,
        "studio-manual",
        m["original_name"] or "Studio manual",
        [
            ("studio_manuals", "id = ?", (manual_id,)),
            ("studio_chunks", "manual_id = ?", (manual_id,)),
        ],
        [("manuals", m["filename"])],
    )
    db.execute("DELETE FROM studio_manuals WHERE id = ?", (manual_id,))
    activity.log(
        "system",
        "Removed studio manual",
        m["original_name"],
        CATEGORY_LABELS.get(m["category"], m["category"]),
        "/settings#assistant",
    )
    db.commit()
    return {"ok": True, "undo": u}


def ready_chunks() -> list[dict]:
    """Chunks for producer-chat RAG (ready manuals only)."""
    return rows(
        "SELECT c.*, m.original_name AS manual_name, m.category "
        "FROM studio_chunks c "
        "JOIN studio_manuals m ON m.id = c.manual_id "
        "WHERE m.status = 'ready'"
    )


# ------------------------------------------------------------------ folder watch / scan
def scan_docs_folder(folder: str | None = None, *, remove_missing: bool = True) -> dict:
    """Recursive PDF sync from a docs folder. Category from subfolder names."""
    if not man.pypdf_available():
        raise ValueError(
            "PDF support isn’t installed. Run: pip install -r requirements-assistant.txt"
        )
    cfg = docs_settings()
    root_s = (folder if folder is not None else cfg.get("folder") or "").strip()
    if not root_s:
        raise ValueError("Choose a studio docs folder first.")
    root = Path(root_s).expanduser()
    if not root.is_dir():
        raise ValueError(f"Folder not found: {root}")

    found: dict[str, Path] = {}
    for p in root.rglob("*.pdf"):
        if p.is_file():
            found[str(p.resolve())] = p
    for p in root.rglob("*.PDF"):
        if p.is_file():
            found[str(p.resolve())] = p

    existing = {
        (r["source_path"] or ""): r
        for r in rows("SELECT * FROM studio_manuals WHERE source_path != ''")
    }

    added = updated = unchanged = 0
    removed = 0
    errors: list[str] = []
    to_index: list[int] = []
    db = get_db()

    for spath, pdf in found.items():
        try:
            mtime = pdf.stat().st_mtime
        except OSError as e:
            errors.append(f"{pdf.name}: {e}")
            continue
        cat = infer_category(root, pdf)
        name = pdf.name[:200]
        prev = existing.pop(spath, None)
        if prev and abs(float(prev["source_mtime"] or 0) - mtime) < 0.001:
            # Still there and unchanged — allow category drift from folder rename? keep manual retag
            unchanged += 1
            continue
        try:
            data = pdf.read_bytes()
        except OSError as e:
            errors.append(f"{pdf.name}: {e}")
            continue
        if len(data) > man.MAX_PDF_BYTES:
            errors.append(f"{pdf.name}: too large (max 80 MB)")
            continue
        if not data:
            errors.append(f"{pdf.name}: empty file")
            continue

        if prev:
            dest = man.manuals_dir() / prev["filename"]
            dest.write_bytes(data)
            db.execute(
                "UPDATE studio_manuals SET original_name=?, source_mtime=?, category=?, "
                "status='pending', error='' WHERE id=?",
                (name, mtime, cat, prev["id"]),
            )
            to_index.append(prev["id"])
            updated += 1
        else:
            stored = f"studio-{uuid.uuid4().hex}.pdf"
            dest = man.manuals_dir() / stored
            dest.write_bytes(data)
            cur = db.execute(
                "INSERT INTO studio_manuals "
                "(category, filename, original_name, source_path, source_mtime, status) "
                "VALUES (?, ?, ?, ?, ?, 'pending')",
                (cat, stored, name, spath, mtime),
            )
            to_index.append(cur.lastrowid)
            added += 1

    if remove_missing:
        for spath, prev in existing.items():
            # Only remove watched rows that vanished from the folder
            try:
                delete_manual(prev["id"])
                removed += 1
            except Exception as e:
                errors.append(f"remove {prev.get('original_name')}: {e}")

    db.commit()
    app = current_app._get_current_object()
    for mid in to_index:
        schedule_index(app, mid)

    return {
        "ok": True,
        "folder": str(root),
        "added": added,
        "updated": updated,
        "unchanged": unchanged,
        "removed": removed,
        "queued": len(to_index),
        "errors": errors[:20],
        "manuals": list_manuals(),
    }


def maybe_scan(app) -> None:
    """Called from the in-app scheduler when watch is on."""
    with app.app_context():
        cfg = docs_settings()
        if not cfg.get("watch") or not (cfg.get("folder") or "").strip():
            return
        try:
            scan_docs_folder(remove_missing=True)
        except Exception:
            log.exception("studio docs folder scan failed")
