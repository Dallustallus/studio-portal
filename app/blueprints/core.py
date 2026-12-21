import tempfile
from pathlib import Path

import json

from flask import (Blueprint, Response, abort, current_app, g, jsonify, render_template, request,
                   send_file, stream_with_context)

from .. import themes
from ..db import close_db, get_db, get_setting, init_db, one, rows, set_setting
from ..services.backup import build_backup_zip, restore_backup_zip

bp = Blueprint("core", __name__)


@bp.get("/chat")
def chat_page():
    return render_template("chat.html")


@bp.get("/")
def home():
    stages = rows(
        "SELECT s.id, s.name, s.colour, COUNT(t.id) AS n FROM stages s "
        "LEFT JOIN tracks t ON t.stage_id = s.id GROUP BY s.id ORDER BY s.position"
    )
    due = rows(
        "SELECT t.id, t.title, t.due_date, t.project_id, p.name AS project FROM tracks t "
        "LEFT JOIN projects p ON p.id = t.project_id "
        "WHERE t.due_date != '' AND (p.archived IS NULL OR p.archived = 0) AND t.stage_id != (SELECT id FROM stages ORDER BY position DESC LIMIT 1) "
        "ORDER BY t.due_date LIMIT 6"
    )
    plugin_counts = one(
        "SELECT COUNT(*) AS total, "
        "SUM(kind = 'Effect') AS effects, SUM(kind = 'Instrument') AS instruments, "
        "SUM(favourite) AS favourites FROM plugins"
    )
    from .plugin_tools import attention_counts

    return render_template("home.html", stages=stages, due=due, plugin_counts=plugin_counts,
                           attention=attention_counts())


@bp.get("/settings")
def settings():
    stages = rows("SELECT * FROM stages ORDER BY position")
    return render_template(
        "settings.html",
        stages=stages,
        presets=themes.PRESETS,
        colour_keys=themes.COLOUR_KEYS,
        appearance=themes.resolve(get_setting("appearance", themes.DEFAULT_APPEARANCE)),
        plugin_total=one("SELECT COUNT(*) AS n FROM plugins")["n"],
    )


# ------------------------------------------------------------- appearance API
@bp.get("/api/appearance")
def appearance_get():
    return jsonify(
        themes.resolve(get_setting("appearance", themes.DEFAULT_APPEARANCE))
        | {"presets": themes.PRESETS}
    )


@bp.put("/api/appearance")
def appearance_put():
    clean = themes.sanitise(request.get_json(silent=True))
    set_setting("appearance", clean)
    return jsonify(themes.resolve(clean))


@bp.delete("/api/appearance")
def appearance_reset():
    set_setting("appearance", themes.DEFAULT_APPEARANCE)
    return jsonify(themes.resolve(themes.DEFAULT_APPEARANCE))


# ----------------------------------------------------------- assistant API
@bp.get("/api/assistant")
def assistant_get():
    from ..services import assistant as asst

    return jsonify(asst.public_view(asst.load_settings(get_setting("assistant", asst.DEFAULTS))))


@bp.put("/api/assistant")
def assistant_put():
    from ..services import assistant as asst

    prev = asst.load_settings(get_setting("assistant", asst.DEFAULTS))
    clean = asst.sanitise(request.get_json(silent=True), previous=prev)
    set_setting("assistant", asst.store_settings(clean))
    return jsonify(asst.public_view(clean))


@bp.get("/api/assistant/providers/<pid>/models")
def assistant_provider_models(pid):
    """Model ids for one saved chat server. The API key never leaves the server."""
    from ..services import assistant as asst

    saved = asst.load_settings(get_setting("assistant", asst.DEFAULTS))
    if not any(p["id"] == pid for p in saved["providers"]):
        return jsonify(error="Chat server not found."), 404
    trial = asst.chat_settings(saved, pid)
    return jsonify(asst.list_models(trial))


@bp.post("/api/assistant/select")
def assistant_select():
    """Pick the chat server and model from Producer chat."""
    from ..services import assistant as asst

    d = request.get_json(silent=True) or {}
    prev = asst.load_settings(get_setting("assistant", asst.DEFAULTS))
    try:
        clean = asst.select_chat(prev, str(d.get("provider_id") or ""), d.get("model"))
    except LookupError as e:
        return jsonify(error=str(e)), 404
    except ValueError as e:
        return jsonify(error=str(e)), 400
    set_setting("assistant", asst.store_settings(clean))
    return jsonify(asst.public_view(clean))


@bp.post("/api/assistant/test")
def assistant_test():
    """Test using the JSON body if sent, otherwise the saved settings."""
    from ..services import assistant as asst

    saved = asst.load_settings(get_setting("assistant", asst.DEFAULTS))
    body = request.get_json(silent=True)
    if body:
        # Allow testing unsaved form values; empty key keeps saved key
        trial = asst.sanitise(body, previous=saved)
    else:
        trial = saved
    pid = (body or {}).get("provider_id") if body else None
    trial = asst.chat_settings(trial, str(pid) if pid else trial.get("active_chat_id"))
    return jsonify(asst.test_connection(trial))


@bp.post("/api/assistant/chat")
def assistant_chat():
    """Global producer chat: catalogue + optional track + manuals RAG."""
    from ..services import producer_chat

    d = request.get_json(silent=True) or {}
    tid = d.get("track_id")
    try:
        tid = int(tid) if tid not in (None, "") else None
    except (TypeError, ValueError):
        tid = None
    vid = d.get("version_id")
    try:
        vid = int(vid) if vid not in (None, "") else None
    except (TypeError, ValueError):
        vid = None
    cid = d.get("compare_id")
    try:
        cid = int(cid) if cid not in (None, "") else None
    except (TypeError, ValueError):
        cid = None
    question = d.get("question") or ""
    provider_id = str(d.get("provider_id") or "").strip() or None
    history = d.get("history")
    if d.get("stream"):
        def events():
            try:
                for ev in producer_chat.chat_stream(
                    question, track_id=tid, version_id=vid, provider_id=provider_id, history=history,
                    compare_id=cid,
                ):
                    yield f"data: {json.dumps(ev)}\n\n"
            except ValueError as e:
                yield f"data: {json.dumps({'error': str(e)})}\n\n"
            except Exception as e:
                current_app.logger.exception("producer chat stream failed")
                yield f"data: {json.dumps({'error': str(e) or 'Chat failed.'})}\n\n"

        return Response(
            stream_with_context(events()),
            mimetype="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
    try:
        return jsonify(
            producer_chat.chat(
                question, track_id=tid, version_id=vid, provider_id=provider_id, history=history,
                compare_id=cid,
            )
        )
    except ValueError as e:
        return jsonify(error=str(e)), 400
    except Exception as e:
        current_app.logger.exception("producer chat failed")
        return jsonify(error=str(e) or "Chat failed."), 502


@bp.get("/api/studio-manuals")
def studio_manuals_list():
    from ..services import studio_manuals as sm

    return jsonify({
        "manuals": sm.list_manuals(),
        "categories": list(sm.CATEGORIES),
        "docs": sm.docs_settings(),
    })


@bp.put("/api/studio-docs")
def studio_docs_put():
    from ..services import studio_manuals as sm

    try:
        return jsonify(sm.save_docs_settings(request.get_json(silent=True)))
    except ValueError as e:
        return jsonify(error=str(e)), 400


@bp.post("/api/studio-docs/scan")
def studio_docs_scan():
    from ..services import activity, studio_manuals as sm

    try:
        result = sm.scan_docs_folder()
    except ValueError as e:
        return jsonify(error=str(e)), 400
    activity.log(
        "system",
        "Scanned studio docs folder",
        result.get("folder") or "",
        f"+{result['added']} ~{result['updated']} -{result['removed']}",
        "/settings#assistant",
    )
    get_db().commit()
    return jsonify(result)


@bp.post("/api/studio-manuals")
def studio_manuals_upload():
    from ..services import activity, studio_manuals as sm

    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify(error="Choose a PDF file."), 400
    category = request.form.get("category") or request.args.get("category") or "general"
    try:
        m = sm.save_upload(f, category=category)
    except ValueError as e:
        return jsonify(error=str(e)), 400
    activity.log(
        "system",
        "Attached studio manual",
        m["original_name"],
        m.get("category_label") or m["category"],
        "/settings#assistant",
    )
    get_db().commit()
    return jsonify(m), 201


@bp.put("/api/studio-manuals/<int:mid>")
def studio_manuals_put(mid):
    from ..services import studio_manuals as sm

    d = request.get_json(silent=True) or {}
    if "category" not in d:
        return jsonify(error="Send {category: \"…\"}."), 400
    try:
        return jsonify(sm.set_category(mid, d.get("category")))
    except LookupError:
        abort(404)


@bp.delete("/api/studio-manuals/<int:mid>")
def studio_manuals_delete(mid):
    from ..services import studio_manuals as sm

    try:
        return jsonify(sm.delete_manual(mid))
    except LookupError:
        abort(404)


# ------------------------------------------------------------- data folder
@bp.get("/api/data-folder")
def data_folder_get():
    from .. import launcher

    return jsonify(launcher.data_folder_status(Path(current_app.instance_path)))


@bp.put("/api/data-folder")
def data_folder_put():
    """Remember a data folder for the *next* launch. Does not switch the live database."""
    from .. import launcher

    d = request.get_json(silent=True) or {}
    if "path" not in d:
        return jsonify(error="Send {path: \"...\"} or {path: null} to clear."), 400
    raw = d.get("path")
    if raw is None or str(raw).strip() == "":
        launcher.write_preferred_instance(None)
    else:
        path = Path(str(raw).strip()).expanduser()
        # Allow a new empty folder; require an existing directory otherwise.
        if path.exists() and not path.is_dir():
            return jsonify(error="That path is a file, not a folder."), 400
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            return jsonify(error=str(e)), 400
        launcher.write_preferred_instance(str(path))
    return jsonify(launcher.data_folder_status(Path(current_app.instance_path)) | {"ok": True})


def _request_port() -> int | None:
    host = request.host or ""
    if host.startswith("["):
        return None
    if ":" in host:
        try:
            return int(host.rsplit(":", 1)[-1])
        except ValueError:
            return None
    raw = request.environ.get("SERVER_PORT")
    try:
        return int(raw) if raw else None
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------- network bind
@bp.get("/api/bind")
def bind_get():
    from .. import launcher

    return jsonify(launcher.bind_status(_request_port(), current_app.config.get("BOUND_HOST")))


@bp.put("/api/bind")
def bind_put():
    """Remember a listen address for the *next* launch. Does not rebind the live server."""
    from .. import launcher

    d = request.get_json(silent=True) or {}
    if "bind" not in d:
        return jsonify(error="Send {bind: \"127.0.0.1\"} or another listed address."), 400
    host = launcher.normalise_bind(str(d.get("bind") or ""))
    allowed = set(launcher.allowed_binds())
    preferred = launcher.read_preferred_bind()
    if preferred:
        allowed.add(preferred)
    if not host or host not in allowed:
        return jsonify(error="Choose this PC only, all interfaces, or an address on this machine."), 400
    launcher.write_preferred_bind(host)
    return jsonify(launcher.bind_status(_request_port(), current_app.config.get("BOUND_HOST")) | {"ok": True})


# --------------------------------------------------------------- backup API
@bp.get("/api/backup")
def backup_download():
    path = build_backup_zip(current_app)
    return send_file(
        path,
        as_attachment=True,
        download_name=path.name,
        mimetype="application/zip",
    )


@bp.post("/api/backup/restore")
def backup_restore():
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify(error="Choose a Studio Portal backup zip."), 400
    if not f.filename.lower().endswith(".zip"):
        return jsonify(error="Backup must be a .zip file."), 400

    tmp = Path(tempfile.mkdtemp(prefix="studio-up-")) / "backup.zip"
    try:
        f.save(tmp)
        # Drop the request's DB handle before replacing the file on disk
        close_db()
        g.pop("db", None)
        result = restore_backup_zip(current_app, tmp)
        init_db(current_app)  # bring an older backup up to the current schema
        from ..services import activity
        activity.log("system", "Restored from backup", f.filename, f"{result.get('files', 0)} files")
        get_db().commit()
        return jsonify(result)
    except ValueError as e:
        return jsonify(error=str(e)), 400
    except Exception:
        current_app.logger.exception("restore failed")
        return jsonify(error="Restore failed. Your previous database was copied to instance/backups/."), 500
    finally:
        try:
            tmp.unlink(missing_ok=True)
            tmp.parent.rmdir()
        except OSError:
            pass
