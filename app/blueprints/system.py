"""Platform features: activity log, recycle bin / undo, scheduled backups, global search, export, print view."""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime
from pathlib import Path

from flask import (Blueprint, Response, abort, current_app, jsonify, render_template, request, send_file)

from ..db import get_db, get_setting, one, rows
from ..services import autobackup, trash

bp = Blueprint("system", __name__)


# ================================================================== activity
@bp.get("/activity")
def activity_page():
    return render_template("activity.html")


@bp.get("/api/activity")
def activity_list():
    """?kind=track&before=<id>&limit=100, newest first."""
    kind = (request.args.get("kind") or "").strip()
    try:
        before = int(request.args.get("before") or 0)
    except ValueError:
        before = 0
    limit = max(1, min(300, int(request.args.get("limit") or 100)))
    where, params = [], []
    if kind:
        where.append("kind = ?"); params.append(kind)
    if before:
        where.append("id < ?"); params.append(before)
    sql = "SELECT * FROM activity" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY id DESC LIMIT ?"
    return jsonify(rows(sql, (*params, limit + 1)))


# ============================================================= recycle bin / undo
@bp.get("/api/trash")
def trash_list():
    return jsonify(trash.listing(get_db()))


@bp.post("/api/undo/<int:tid>")
def undo(tid):
    from ..services import activity
    try:
        r = trash.restore(get_db(), tid)
    except trash.RestoreError as e:
        return jsonify(error=str(e)), 409
    activity.log("system", "Restored", r["label"], f"undo of a deleted {r['kind']}")
    get_db().commit()
    return jsonify(ok=True, **r)


@bp.delete("/api/trash/<int:tid>")
def trash_discard(tid):
    trash.discard(get_db(), tid)
    return jsonify(ok=True)


# =============================================================== auto backups
def _auto_state():
    s = autobackup.settings()
    folder = autobackup.folder_for(current_app, s)
    return {
        "settings": s,
        "folder": str(folder),
        "status": get_setting("autobackup_status", None),
        "files": autobackup.listing(folder),
        "next": None,
    }


@bp.get("/api/backup/auto")
def auto_get():
    return jsonify(_auto_state())


@bp.put("/api/backup/auto")
def auto_put():
    from ..db import set_setting
    d = request.get_json(silent=True) or {}
    s = autobackup.clean(d, autobackup.settings())
    if s["folder"]:
        p = Path(s["folder"]).expanduser()
        if not p.is_absolute():
            return jsonify(error="Use a full folder path, e.g. /mnt/backup or D:\\Backups."), 400
        try:
            p.mkdir(parents=True, exist_ok=True)
            probe = p / ".write-test"
            probe.write_text("ok")
            probe.unlink()
        except OSError:
            return jsonify(error="That folder can't be written to."), 400
    set_setting("autobackup", s)
    return jsonify(_auto_state())


@bp.post("/api/backup/auto/run")
def auto_run():
    status = autobackup.run_backup(current_app._get_current_object(), "manual")
    if not status["ok"]:
        return jsonify(error=status.get("error", "Backup failed.")), 500
    return jsonify(_auto_state())


def _auto_file(name: str) -> Path:
    if not autobackup.NAME_RE.match(name):
        abort(404)
    p = autobackup.folder_for(current_app, autobackup.settings()) / name
    if not p.is_file():
        abort(404)
    return p


@bp.get("/api/backup/auto/<name>")
def auto_download(name):
    p = _auto_file(name)
    return send_file(p, as_attachment=True, download_name=p.name, mimetype="application/zip")


@bp.delete("/api/backup/auto/<name>")
def auto_delete(name):
    _auto_file(name).unlink()
    return jsonify(_auto_state())


# ================================================================== search
def _like(tok: str) -> str:
    return "%" + tok.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _match(cols: list[str], toks: list[str]) -> tuple[str, list]:
    """Every word must appear in at least one of the columns."""
    parts, params = [], []
    for t in toks:
        parts.append("(" + " OR ".join(f"{c} LIKE ? ESCAPE '\\'" for c in cols) + ")")
        params += [_like(t)] * len(cols)
    return " AND ".join(parts), params


@bp.get("/api/search")
def search():
    q = (request.args.get("q") or "").strip()
    toks = [t for t in re.split(r"\s+", q.lower()) if t][:6]
    if not toks:
        return jsonify([])
    out = []
    first = _like(toks[0])[1:]          # "word%" for "starts with" ranking

    w, p = _match(["name", "artist", "notes", "upc"], toks)
    for r in rows(f"SELECT id, name, artist, type, archived FROM projects WHERE {w} "
                  "ORDER BY archived, CASE WHEN lower(name) LIKE ? ESCAPE '\\' THEN 0 ELSE 1 END, name COLLATE NOCASE LIMIT 6",
                  (*p, first)):
        out.append({"kind": "Project", "title": r["name"], "sub": " · ".join(x for x in (r["type"], r["artist"], "archived" if r["archived"] else "") if x),
                    "url": f"/projects/{r['id']}"})

    w, p = _match(["t.title", "t.artist", "t.notes", "t.isrc", "t.genre", "COALESCE(pr.name, '')"], toks)
    for r in rows(f"SELECT t.id, t.title, t.project_id, COALESCE(pr.name, '') AS project, s.name AS stage "
                  "FROM tracks t LEFT JOIN projects pr ON pr.id = t.project_id JOIN stages s ON s.id = t.stage_id "
                  f"WHERE {w} ORDER BY CASE WHEN lower(t.title) LIKE ? ESCAPE '\\' THEN 0 ELSE 1 END, t.title COLLATE NOCASE LIMIT 8",
                  (*p, first)):
        out.append({"kind": "Track", "title": r["title"], "sub": " · ".join(x for x in (r["project"], r["stage"]) if x),
                    "url": f"/projects/{r['project_id'] or ''}?track={r['id']}"})

    w, p = _match(["pl.name", "pl.vendor", "pl.tags", "pl.categories", "pl.description", "pl.notes",
                   "COALESCE((SELECT group_concat(name, ' ') FROM plugin_presets x WHERE x.plugin_id = pl.id), '')"], toks)
    for r in rows(f"SELECT pl.id, pl.name, pl.vendor, pl.kind, pl.enabled FROM plugins pl WHERE {w} "
                  "ORDER BY CASE WHEN lower(pl.name) LIKE ? ESCAPE '\\' THEN 0 ELSE 1 END, pl.name COLLATE NOCASE LIMIT 10",
                  (*p, first)):
        out.append({"kind": "Plug-in", "title": r["name"],
                    "sub": " · ".join(x for x in (r["vendor"], r["kind"], "" if r["enabled"] else "failed") if x),
                    "url": f"/plugins/?open={r['id']}"})

    w, p = _match(["name", "description"], toks)
    for r in rows(f"SELECT id, name FROM collections WHERE {w} ORDER BY name COLLATE NOCASE LIMIT 5", p):
        out.append({"kind": "Collection", "title": r["name"], "sub": "", "url": f"/plugins/collections/{r['id']}"})
    return jsonify(out)


# ================================================================== export
def _csv(filename: str, header: list[str], data: list[list]) -> Response:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(data)
    return Response("\ufeff" + buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def _json_download(filename: str, obj) -> Response:
    return Response(json.dumps(obj, indent=2, ensure_ascii=False), mimetype="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def _plugins_export() -> list[dict]:
    """Everything about each plug-in except serial numbers and internal file names."""
    colls: dict[int, list[str]] = {}
    for r in rows("SELECT cp.plugin_id, c.name FROM collection_plugins cp JOIN collections c ON c.id = cp.collection_id ORDER BY c.name"):
        colls.setdefault(r["plugin_id"], []).append(r["name"])
    presets: dict[int, list[dict]] = {}
    for r in rows("SELECT plugin_id, name, details FROM plugin_presets ORDER BY name"):
        presets.setdefault(r["plugin_id"], []).append({"name": r["name"], "details": r["details"]})
    usage: dict[int, list[str]] = {}
    for r in rows("SELECT u.plugin_id, t.title FROM plugin_usage u JOIN tracks t ON t.id = u.track_id ORDER BY t.title"):
        usage.setdefault(r["plugin_id"], []).append(r["title"])
    out = []
    for p in rows("SELECT * FROM plugins ORDER BY name COLLATE NOCASE"):
        out.append({
            "name": p["name"], "vendor": p["vendor"], "type": p["kind"], "version": p["version"],
            "formats": json.loads(p["formats"] or "[]"), "categories": json.loads(p["categories"] or "[]"),
            "tags": json.loads(p["tags"] or "[]"), "rating": p["rating"], "favourite": bool(p["favourite"]),
            "working": bool(p["enabled"]), "fail_note": p["fail_note"], "keep_status": p["keep_status"],
            "missing_from_cubase": bool(p["missing"]), "website": p["website"], "description": p["description"],
            "notes": p["notes"], "collections": colls.get(p["id"], []), "presets": presets.get(p["id"], []),
            "used_on_tracks": usage.get(p["id"], []),
            "licence": {"type": p["licence_type"], "bought_from": p["licence_source"], "price": p["licence_price"],
                        "currency": p["licence_currency"], "purchased": p["licence_date"], "renewal": p["licence_renewal"],
                        "notes": p["licence_notes"]},
        })
    return out


@bp.get("/api/export/plugins.json")
def export_plugins_json():
    return _json_download("plugins.json", _plugins_export())


@bp.get("/api/export/plugins.csv")
def export_plugins_csv():
    data = _plugins_export()
    head = ["Name", "Vendor", "Type", "Version", "Formats", "Tags", "Cubase categories", "Rating", "Favourite", "Working",
            "What goes wrong", "Keep/retire", "Missing from Cubase", "Website", "Description", "Notes", "Collections",
            "Presets", "Used on tracks", "Licence", "Bought from", "Price", "Currency", "Purchased", "Renewal", "Licence notes"]
    return _csv("plugins.csv", head, [[
        p["name"], p["vendor"], p["type"], p["version"], " ".join(p["formats"]), ", ".join(p["tags"]), ", ".join(p["categories"]),
        p["rating"] or "", "yes" if p["favourite"] else "", "yes" if p["working"] else "no", p["fail_note"], p["keep_status"],
        "yes" if p["missing_from_cubase"] else "", p["website"], p["description"], p["notes"], "; ".join(p["collections"]),
        "; ".join(x["name"] for x in p["presets"]), "; ".join(p["used_on_tracks"]), p["licence"]["type"], p["licence"]["bought_from"],
        "" if p["licence"]["price"] is None else p["licence"]["price"], p["licence"]["currency"], p["licence"]["purchased"],
        p["licence"]["renewal"], p["licence"]["notes"]] for p in data])


def _tracks_export() -> list[dict]:
    time = {r["track_id"]: r["s"] for r in rows("SELECT track_id, SUM(seconds) AS s FROM time_entries GROUP BY track_id")}
    plugs: dict[int, list[str]] = {}
    for r in rows("SELECT u.track_id, p.name FROM plugin_usage u JOIN plugins p ON p.id = u.plugin_id ORDER BY p.name"):
        plugs.setdefault(r["track_id"], []).append(r["name"])
    versions: dict[int, list[dict]] = {}
    for r in rows("SELECT track_id, label, duration, lufs, peak_db, created_at FROM track_audio ORDER BY id"):
        versions.setdefault(r["track_id"], []).append({"label": r["label"], "duration_seconds": r["duration"], "lufs": r["lufs"],
                                                       "peak_db": r["peak_db"], "uploaded": r["created_at"][:10]})
    out = []
    for t in rows("SELECT t.*, COALESCE(p.name, '') AS project, s.name AS stage FROM tracks t "
                  "LEFT JOIN projects p ON p.id = t.project_id JOIN stages s ON s.id = t.stage_id "
                  "ORDER BY p.name COLLATE NOCASE, s.position, t.position"):
        checklist = json.loads(t["checklist"] or "[]")
        out.append({
            "project": t["project"], "title": t["title"], "artist": t["artist"], "stage": t["stage"], "bpm": t["bpm"],
            "key": t["musical_key"], "genre": t.get("genre") or "", "due": t["due_date"], "isrc": t["isrc"], "notes": t["notes"],
            "checklist": checklist, "credits": json.loads(t["credits"] or "[]"),
            "time_seconds": time.get(t["id"], 0), "plugins_used": plugs.get(t["id"], []), "versions": versions.get(t["id"], []),
            "cubase_project": t["cubase_path"], "cubase_last_saved": t["cubase_modified"],
        })
    return out


@bp.get("/api/export/tracks.json")
def export_tracks_json():
    return _json_download("tracks.json", _tracks_export())


@bp.get("/api/export/tracks.csv")
def export_tracks_csv():
    head = ["Project", "Title", "Artist", "Stage", "BPM", "Key", "Genre", "Due", "ISRC", "Checklist done", "Checklist total", "Time (hours)",
            "Versions", "Latest LUFS", "Plug-ins used", "Credits", "Cubase project", "Cubase last saved", "Notes"]
    data = []
    for t in _tracks_export():
        last = next((v["lufs"] for v in reversed(t["versions"]) if v["lufs"] is not None), "")
        data.append([t["project"], t["title"], t["artist"], t["stage"], t["bpm"] or "", t["key"], t.get("genre") or "", t["due"], t["isrc"],
                     sum(1 for c in t["checklist"] if c.get("done")), len(t["checklist"]), round(t["time_seconds"] / 3600, 2),
                     len(t["versions"]), last, "; ".join(t["plugins_used"]),
                     "; ".join(f"{c.get('name', '')} ({c.get('role', '')}{', ' + str(c['split']) + '%' if c.get('split') not in (None, '') else ''})" for c in t["credits"]),
                     t["cubase_project"], t["cubase_last_saved"], t["notes"]])
    return _csv("tracks.csv", head, data)


@bp.get("/api/export/everything.json")
def export_everything():
    """Readable copy of all your data (not a backup: audio and images aren't included, use Backup for those)."""
    projects = rows("SELECT name, artist, type, notes, upc, release_date, archived FROM projects ORDER BY name COLLATE NOCASE")
    return _json_download("studio-portal-export.json", {
        "exported": datetime.now().isoformat(timespec="seconds"),
        "projects": projects, "tracks": _tracks_export(), "plugins": _plugins_export(),
        "collections": [{"name": c["name"], "description": c["description"],
                         "plugins": [r["name"] for r in rows("SELECT p.name FROM collection_plugins cp JOIN plugins p ON p.id = cp.plugin_id "
                                                            "WHERE cp.collection_id = ? ORDER BY cp.position", (c["id"],))]}
                        for c in rows("SELECT * FROM collections ORDER BY position, name")],
    })


# ============================================================== print view
@bp.get("/plugins/print")
def plugins_print():
    """Printable catalogue. ?group=vendor|function|none &kind= &collection=<id> &fav=1 &failed=1"""
    group = request.args.get("group") if request.args.get("group") in ("vendor", "function", "none") else "vendor"
    plugins = _plugins_export()
    title = "Plug-in catalogue"
    kind = request.args.get("kind")
    if kind in ("Effect", "Instrument"):
        plugins = [p for p in plugins if p["type"] == kind]
        title += f" — {kind}s"
    if request.args.get("fav"):
        plugins = [p for p in plugins if p["favourite"]]
        title += " — favourites"
    if request.args.get("collection", "").isdigit():
        c = one("SELECT name FROM collections WHERE id = ?", (int(request.args["collection"]),))
        if not c:
            abort(404)
        plugins = [p for p in plugins if c["name"] in p["collections"]]
        title = f"Collection — {c['name']}"
    groups: dict[str, list] = {}
    for p in plugins:
        if group == "vendor":
            groups.setdefault(p["vendor"] or "Unknown vendor", []).append(p)
        elif group == "function":
            for t in (p["tags"] or ["untagged"]):
                groups.setdefault(t, []).append(p)
        else:
            groups.setdefault("", []).append(p)
    ordered = sorted(groups.items(), key=lambda kv: kv[0].lower())
    return render_template("plugins/print.html", title=title, groups=ordered, total=len(plugins),
                           today=datetime.now().strftime("%d %b %Y"), group=group,
                           details=bool(request.args.get("details")))
