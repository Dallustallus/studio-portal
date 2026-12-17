import tempfile
from pathlib import Path

from flask import (Blueprint, current_app, g, jsonify, render_template, request,
                   send_file)

from .. import themes
from ..db import close_db, get_db, get_setting, init_db, one, rows, set_setting
from ..services.backup import build_backup_zip, restore_backup_zip

bp = Blueprint("core", __name__)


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
