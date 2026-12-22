import io
import json
import mimetypes
import re
import shutil
import uuid
from datetime import date
from pathlib import Path

from flask import (Blueprint, abort, current_app, jsonify, render_template, request,
                   send_file, send_from_directory)

from ..db import get_db, get_setting, one, rows, set_setting
from ..services import activity, secrets, trash
from ..services.local_only import require_loopback
from ..services.cubase import decode_report, import_report, retag_all

bp = Blueprint("plugins", __name__)

ALLOWED_IMG = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
KINDS = ["Effect", "Instrument", "Other"]


KEEP = ["", "keep", "retire"]
LICENCES = ["", "Owned", "Subscription", "Free", "Bundle", "Trial"]
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _date(v, current=""):
    """A valid YYYY-MM-DD, '' to clear, or the current value if the input is junk."""
    if v is None:
        return current
    v = str(v).strip()
    return v if v == "" or _DATE.match(v) else current


def _decorate(plugins: list[dict]) -> list[dict]:
    """Add usage counts, preset names and collection membership to plug-in dicts."""
    usage = {r["plugin_id"]: r for r in rows(
        "SELECT plugin_id, COUNT(*) AS n, MAX(created_at) AS last FROM plugin_usage GROUP BY plugin_id")}
    presets: dict[int, list[str]] = {}
    for r in rows("SELECT plugin_id, name FROM plugin_presets ORDER BY name COLLATE NOCASE"):
        presets.setdefault(r["plugin_id"], []).append(r["name"])
    colls: dict[int, list[int]] = {}
    for r in rows("SELECT plugin_id, collection_id FROM collection_plugins"):
        colls.setdefault(r["plugin_id"], []).append(r["collection_id"])
    for p in plugins:
        u = usage.get(p["id"])
        p["use_count"] = u["n"] if u else 0
        p["last_used"] = (u["last"] or "")[:10] if u else ""
        p["presets"] = presets.get(p["id"], [])
        p["collections"] = colls.get(p["id"], [])
    return plugins


def _plugin(r: dict, images: list[dict] | None = None) -> dict:
    for k in ("categories", "tags", "formats", "channels"):
        r[k] = json.loads(r[k] or "[]")
    r["favourite"] = bool(r["favourite"])
    r["enabled"] = bool(r.get("enabled", 1))
    r["missing"] = bool(r.get("missing", 0))
    r["has_serial"] = bool(r.pop("licence_serial", ""))   # the serial itself is fetched on demand
    r["images"] = images if images is not None else []
    r["cover"] = r["images"][0]["url"] if r["images"] else None
    return r


def _img(r: dict) -> dict:
    return {"id": r["id"], "url": f"/media/plugins/{r['filename']}"}


def _list_clean(v):
    if isinstance(v, str):
        v = v.split(",")
    out, seen = [], set()
    for x in v or []:
        x = str(x).strip()
        if x and x.lower() not in seen:
            seen.add(x.lower())
            out.append(x[:60])
    return out


# ------------------------------------------------------------------ pages
@bp.get("/plugins/")
def catalogue():
    return render_template("plugins/catalogue.html", kinds=KINDS)


@bp.get("/media/<path:filename>")
def media(filename):
    return send_from_directory(current_app.config["UPLOAD_DIR"], filename)


# -------------------------------------------------------------------- API
@bp.get("/api/plugins")
def plugins_list():
    imgs: dict[int, list] = {}
    for r in rows("SELECT * FROM plugin_images ORDER BY position, id"):
        imgs.setdefault(r["plugin_id"], []).append(_img(r))
    data = [_plugin(p, imgs.get(p["id"], [])) for p in rows("SELECT * FROM plugins ORDER BY name COLLATE NOCASE")]
    return jsonify(_decorate(data))


def _get(pid):
    p = one("SELECT * FROM plugins WHERE id = ?", (pid,))
    if not p:
        abort(404)
    images = [_img(r) for r in rows("SELECT * FROM plugin_images WHERE plugin_id = ? ORDER BY position, id", (pid,))]
    return _decorate([_plugin(p, images)])[0]


@bp.post("/api/plugins")
def plugins_create():
    d = request.get_json(silent=True) or {}
    name = (d.get("name") or "").strip()
    if not name:
        return jsonify(error="Name required"), 400
    vendor = (d.get("vendor") or "").strip()
    kind = d.get("kind") if d.get("kind") in KINDS else "Effect"
    db = get_db()
    if db.execute(
        "SELECT 1 FROM plugins WHERE name = ? COLLATE NOCASE AND vendor = ? COLLATE NOCASE", (name, vendor)
    ).fetchone():
        return jsonify(error="That plug-in already exists."), 409
    cur = db.execute(
        "INSERT INTO plugins (name, vendor, kind, categories, tags, formats, source) "
        "VALUES (?, ?, ?, ?, ?, ?, 'manual')",
        (name[:120], vendor[:100], kind, json.dumps(_list_clean(d.get("categories"))),
         json.dumps(_list_clean(d.get("tags"))), json.dumps(_list_clean(d.get("formats")))),
    )
    activity.log("plugin", "Added plug-in", name, vendor, f"/plugins/?open={cur.lastrowid}")
    db.commit()
    return jsonify(_get(cur.lastrowid)), 201


@bp.put("/api/plugins/<int:pid>")
def plugins_update(pid):
    cur = _get(pid)
    d = request.get_json(silent=True) or {}
    name = (d.get("name", cur["name"]) or "").strip() or cur["name"]
    kind = d.get("kind") if d.get("kind") in KINDS else cur["kind"]
    try:
        rating = max(0, min(5, int(d.get("rating", cur["rating"]))))
    except (TypeError, ValueError):
        rating = cur["rating"]
    enabled = 1 if d.get("enabled", cur["enabled"]) else 0
    failed_at = cur["failed_at"]
    if not enabled and cur["enabled"]:
        failed_at = date.today().isoformat()      # just marked failed
    elif enabled:
        failed_at = ""
    keep = d.get("keep_status", cur["keep_status"])
    keep = keep if keep in KEEP else cur["keep_status"]
    price = d.get("licence_price", cur["licence_price"])
    try:
        price = None if price in (None, "") else max(0.0, round(float(price), 2))
    except (TypeError, ValueError):
        price = cur["licence_price"]
    lic_type = d.get("licence_type", cur["licence_type"])
    lic_type = lic_type if lic_type in LICENCES else cur["licence_type"]
    db = get_db()
    try:
        db.execute(
            "UPDATE plugins SET name=?, vendor=?, kind=?, categories=?, tags=?, formats=?, version=?, "
            "website=?, description=?, notes=?, rating=?, favourite=?, enabled=?, "
            "fail_note=?, failed_at=?, keep_status=?, licence_type=?, licence_serial=COALESCE(?, licence_serial), licence_source=?, "
            "licence_price=?, licence_currency=?, licence_date=?, licence_renewal=?, licence_notes=?, "
            "updated_at=datetime('now') WHERE id=?",
            (
                name[:120],
                (d.get("vendor", cur["vendor"]) or "").strip()[:100],
                kind,
                json.dumps(_list_clean(d.get("categories", cur["categories"]))),
                json.dumps(_list_clean(d.get("tags", cur["tags"]))),
                json.dumps(_list_clean(d.get("formats", cur["formats"]))),
                (d.get("version", cur["version"]) or "")[:40],
                (d.get("website", cur["website"]) or "")[:300],
                d.get("description", cur["description"]) or "",
                d.get("notes", cur["notes"]) or "",
                rating,
                1 if d.get("favourite", cur["favourite"]) else 0,
                enabled,
                (d.get("fail_note", cur["fail_note"]) or "")[:1000] if not enabled else "",
                failed_at,
                keep,
                lic_type,
                (secrets.protect((d["licence_serial"] or "")[:300]) if "licence_serial" in d else None),
                (d.get("licence_source", cur["licence_source"]) or "")[:200],
                price,
                (d.get("licence_currency", cur["licence_currency"]) or "£")[:4],
                _date(d.get("licence_date"), cur["licence_date"]),
                _date(d.get("licence_renewal"), cur["licence_renewal"]),
                (d.get("licence_notes", cur["licence_notes"]) or "")[:2000],
                pid,
            ),
        )
    except Exception:  # unique (name, vendor) clash
        return jsonify(error="Another plug-in already has that name and vendor."), 409
    if bool(enabled) != bool(cur["enabled"]):
        activity.log("plugin", "Marked plug-in as working" if enabled else "Marked plug-in as failed", name,
                     "" if enabled else (d.get("fail_note", cur["fail_note"]) or ""), f"/plugins/?open={pid}")
    if keep != cur["keep_status"] and keep:
        activity.log("plugin", f"Marked plug-in “{keep}”", name, url=f"/plugins/?open={pid}")
    db.commit()
    return jsonify(_get(pid))


@bp.delete("/api/plugins/<int:pid>")
def plugins_delete(pid):
    cur = one("SELECT name FROM plugins WHERE id = ?", (pid,))
    if not cur:
        abort(404)
    db = get_db()
    from ..services import manuals as manuals_svc

    files = [("plugins", r["filename"]) for r in rows("SELECT filename FROM plugin_images WHERE plugin_id = ?", (pid,))]
    files.extend(manuals_svc.plugin_files_for_trash(pid))
    u = trash.stash(db, "plug-in", cur["name"], [
        ("plugins", "id = ?", (pid,)), ("plugin_images", "plugin_id = ?", (pid,)), ("plugin_presets", "plugin_id = ?", (pid,)),
        ("plugin_usage", "plugin_id = ?", (pid,)), ("collection_plugins", "plugin_id = ?", (pid,)),
        ("plugin_manuals", "plugin_id = ?", (pid,)), ("manual_chunks", "plugin_id = ?", (pid,)),
    ], files)
    db.execute("DELETE FROM plugins WHERE id = ?", (pid,))
    activity.log("plugin", "Deleted plug-in", cur["name"])
    db.commit()
    return jsonify(ok=True, undo=u)


# ---- images
@bp.post("/api/plugins/<int:pid>/images")
def images_upload(pid):
    _get(pid)
    db = get_db()
    pos = db.execute(
        "SELECT COALESCE(MAX(position) + 1, 0) FROM plugin_images WHERE plugin_id = ?", (pid,)
    ).fetchone()[0]
    saved = 0
    for f in request.files.getlist("files"):
        ext = Path(f.filename or "").suffix.lower()
        if ext not in ALLOWED_IMG:
            continue
        name = f"{uuid.uuid4().hex}{ext}"
        f.save(Path(current_app.config["UPLOAD_DIR"], "plugins", name))
        db.execute(
            "INSERT INTO plugin_images (plugin_id, filename, position) VALUES (?, ?, ?)", (pid, name, pos)
        )
        pos += 1
        saved += 1
    if saved:
        p = one("SELECT name FROM plugins WHERE id = ?", (pid,))
        activity.log("plugin", f"Added {saved} image{'s' if saved > 1 else ''}", p["name"], url=f"/plugins/?open={pid}")
    db.commit()
    if not saved:
        return jsonify(error="No valid images (png, jpg, webp, gif)."), 400
    return jsonify(_get(pid))


@bp.delete("/api/plugin-images/<int:iid>")
def images_delete(iid):
    r = one("SELECT * FROM plugin_images WHERE id = ?", (iid,))
    if not r:
        abort(404)
    Path(current_app.config["UPLOAD_DIR"], "plugins", r["filename"]).unlink(missing_ok=True)
    db = get_db()
    db.execute("DELETE FROM plugin_images WHERE id = ?", (iid,))
    db.commit()
    return jsonify(_get(r["plugin_id"]))


@bp.post("/api/plugin-images/<int:iid>/cover")
def images_cover(iid):
    r = one("SELECT * FROM plugin_images WHERE id = ?", (iid,))
    if not r:
        abort(404)
    db = get_db()
    first = db.execute(
        "SELECT COALESCE(MIN(position), 0) FROM plugin_images WHERE plugin_id = ?", (r["plugin_id"],)
    ).fetchone()[0]
    db.execute("UPDATE plugin_images SET position = ? WHERE id = ?", (first - 1, iid))
    db.commit()
    return jsonify(_get(r["plugin_id"]))


# ---- import / maintenance (used by Settings)
def _run_plugin_import(text: str, filename: str):
    if "VST3 Plug-ins" not in text and "VST2 Plug-ins" not in text:
        return jsonify(error="That doesn't look like a Cubase plug-in report."), 400
    return jsonify(import_report(text, apply=request.args.get("mode") != "preview", filename=filename))


@bp.post("/api/plugins/import")
def plugins_import():
    """?mode=preview shows what would change; ?mode=apply (default) does it."""
    f = request.files.get("file")
    if not f:
        return jsonify(error="Choose a Cubase 'Plug-in report.txt' file."), 400
    return _run_plugin_import(decode_report(f.read()), f.filename or "")


@bp.post("/api/plugins/import-from-path")
def plugins_import_from_path():
    """Desktop app: import a Cubase report by absolute path on this machine."""
    require_loopback()
    path = Path(str((request.get_json(silent=True) or {}).get("path") or "")).expanduser()
    if not path.is_file():
        return jsonify(error="File not found."), 400
    try:
        raw = path.read_bytes()
    except OSError as e:
        return jsonify(error=str(e)), 400
    result = _run_plugin_import(decode_report(raw), path.name)
    status = result[1] if isinstance(result, tuple) else 200
    if status == 200 and request.args.get("mode") != "preview":
        set_setting("cubase_report_path", str(path))
    return result


@bp.get("/api/plugins/last-report")
def plugins_last_report():
    """Remembered Cubase report path, if that file is still readable."""
    path = str(get_setting("cubase_report_path", "") or "").strip()
    p = Path(path).expanduser() if path else None
    exists = bool(p and p.is_file())
    return jsonify(
        path=str(p) if exists else "",
        filename=p.name if exists else "",
        exists=exists,
    )


@bp.post("/api/plugins/scan-image-folder")
def scan_image_folder():
    """Desktop app: list image files under a folder (for bulk match + import)."""
    require_loopback()
    folder = Path(str((request.get_json(silent=True) or {}).get("folder") or "")).expanduser()
    if not folder.is_dir():
        return jsonify(error="Folder not found."), 400
    files = []
    try:
        for p in sorted(folder.rglob("*")):
            if not p.is_file() or p.suffix.lower() not in ALLOWED_IMG:
                continue
            rel = str(p.relative_to(folder)).replace("\\", "/")
            files.append({"name": rel, "path": str(p)})
            if len(files) >= 600:
                break
    except OSError as e:
        return jsonify(error=str(e)), 400
    return jsonify(files=files)


@bp.get("/api/local-media")
def local_media():
    """Serve a local image by absolute path (desktop bulk-import thumbnails)."""
    require_loopback()
    path = Path(str(request.args.get("path") or "")).expanduser()
    if not path.is_file() or path.suffix.lower() not in ALLOWED_IMG:
        abort(404)
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return send_file(io.BytesIO(path.read_bytes()), mimetype=mime, download_name=path.name)


@bp.post("/api/plugins/<int:pid>/images/from-paths")
def images_from_paths(pid):
    """Desktop app: copy local image files into the plug-in's gallery."""
    require_loopback()
    _get(pid)
    paths = (request.get_json(silent=True) or {}).get("paths") or []
    db = get_db()
    pos = db.execute(
        "SELECT COALESCE(MAX(position) + 1, 0) FROM plugin_images WHERE plugin_id = ?", (pid,)
    ).fetchone()[0]
    saved = 0
    dest_dir = Path(current_app.config["UPLOAD_DIR"], "plugins")
    for raw in paths:
        p = Path(str(raw or "")).expanduser()
        ext = p.suffix.lower()
        if ext not in ALLOWED_IMG or not p.is_file():
            continue
        name = f"{uuid.uuid4().hex}{ext}"
        try:
            shutil.copy2(p, dest_dir / name)
        except OSError:
            continue
        db.execute(
            "INSERT INTO plugin_images (plugin_id, filename, position) VALUES (?, ?, ?)", (pid, name, pos)
        )
        pos += 1
        saved += 1
    if saved:
        p = one("SELECT name FROM plugins WHERE id = ?", (pid,))
        activity.log("plugin", f"Added {saved} image{'s' if saved > 1 else ''}", p["name"], url=f"/plugins/?open={pid}")
    db.commit()
    if not saved:
        return jsonify(error="No valid images (png, jpg, webp, gif)."), 400
    return jsonify(_get(pid))


# ---- manuals (Phase 6)
@bp.get("/api/plugins/<int:pid>/manuals")
def manuals_list(pid):
    from ..services import manuals as manuals_svc

    _get(pid)
    return jsonify(manuals_svc.list_manuals(pid))


@bp.post("/api/plugins/<int:pid>/manuals")
def manuals_upload(pid):
    from ..services import activity, manuals as manuals_svc

    _get(pid)
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify(error="Choose a PDF file."), 400
    try:
        m = manuals_svc.save_upload(pid, f)
    except ValueError as e:
        return jsonify(error=str(e)), 400
    activity.log("plugin", "Attached plug-in manual", m["original_name"], url=f"/plugins/?open={pid}")
    get_db().commit()
    return jsonify(m), 201


@bp.delete("/api/plugin-manuals/<int:mid>")
def manuals_delete(mid):
    from ..services import manuals as manuals_svc

    try:
        return jsonify(manuals_svc.delete_manual(mid))
    except LookupError:
        abort(404)


@bp.post("/api/plugins/<int:pid>/ask")
def plugins_ask(pid):
    from ..services import manuals as manuals_svc

    _get(pid)
    d = request.get_json(silent=True) or {}
    try:
        return jsonify(manuals_svc.ask_plugin(pid, d.get("question") or ""))
    except LookupError:
        abort(404)
    except ValueError as e:
        return jsonify(error=str(e)), 400
    except Exception as e:
        current_app.logger.exception("ask failed")
        return jsonify(error=str(e) or "Ask failed."), 502


@bp.get("/api/import-log")
def import_history():
    out = []
    for r in rows("SELECT * FROM import_log ORDER BY id DESC LIMIT 30"):
        r["details"] = json.loads(r["details"] or "{}")
        out.append(r)
    return jsonify(out)


@bp.post("/api/plugins/retag")
def plugins_retag():
    return jsonify(retag_all(rebuild=True))
