import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

import mimetypes

from flask import Blueprint, abort, current_app, jsonify, render_template, request, send_file

from ..services import activity, audio_store, trash
from ..services.local_only import require_loopback
from ..db import get_db, one, rows

bp = Blueprint("projects", __name__)

# Bump together with Loudness.VERSION in static/js/loudness.js when the loudness measurement changes.
ANALYSIS_VERSION = 3


def _log_move(title, from_stage, to_stage, tid, project_id):
    names = {r["id"]: r["name"] for r in rows("SELECT id, name FROM stages")}
    activity.log("track", "Moved track", title, f"{names.get(from_stage, '?')} → {names.get(to_stage, '?')}",
                 f"/projects/{project_id or ''}?track={tid}")

PROJECT_TYPES = ["Album", "EP", "Single", "Collection", "Other"]
COLOUR = re.compile(r"^#[0-9a-fA-F]{6}$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".aiff", ".aif", ".webm"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif"}


# ----------------------------------------------------------------- helpers
def _now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def _final_stage_id():
    r = one("SELECT id FROM stages ORDER BY position DESC LIMIT 1")
    return r["id"] if r else None


def _upload_sub(name: str) -> Path:
    d = Path(current_app.config["UPLOAD_DIR"], name)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _unlink(sub: str, filename: str) -> None:
    if filename:
        (_upload_sub(sub) / filename).unlink(missing_ok=True)


def _int_or_none(v):
    try:
        return int(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _float_or_none(v):
    try:
        f = float(v)
        return f if f == f and abs(f) != float("inf") else None
    except (TypeError, ValueError):
        return None


def _date_or_empty(v) -> str:
    v = (v or "").strip()
    return v if DATE.match(v) else ""


def _project(r: dict) -> dict:
    r["archived"] = bool(r.get("archived"))
    r["cover_url"] = f"/media/covers/{r['cover_file']}" if r.get("cover_file") else None
    return r


def sidebar_projects(archived: bool = False):
    """Projects for the side menu, with done/total counts (done = in last stage)."""
    try:
        return [
            _project(p)
            for p in rows(
                "SELECT p.*, COUNT(t.id) AS total, "
                "COALESCE(SUM(t.stage_id = ?), 0) AS done "
                "FROM projects p LEFT JOIN tracks t ON t.project_id = p.id "
                "WHERE p.archived = ? "
                "GROUP BY p.id ORDER BY p.name COLLATE NOCASE",
                (_final_stage_id(), 1 if archived else 0),
            )
        ]
    except Exception:  # first request before tables exist, etc.
        return []


def _clean_checklist(items):
    out = []
    for i in items or []:
        text = str(i.get("text", "")).strip()
        if text:
            out.append({"text": text[:200], "done": bool(i.get("done"))})
    return out


def _clean_credits(items):
    out = []
    for i in (items or [])[:40]:
        if not isinstance(i, dict):
            continue
        name = str(i.get("name", "")).strip()[:100]
        role = str(i.get("role", "")).strip()[:40]
        split = _float_or_none(i.get("split"))
        if split is not None:
            split = round(max(0.0, min(100.0, split)), 2)
        if name or role:
            out.append({"name": name, "role": role, "split": split})
    return out


def _clean_isrc(v) -> str:
    return re.sub(r"[\s-]", "", str(v or "")).upper()[:15]


def _clean_genre(v) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:40]


def _cubase_info(r: dict) -> None:
    """If the .cpr path is visible to this server, read its modified date from disk."""
    r["cubase_auto"] = False
    path = (r.get("cubase_path") or "").strip()
    if not path:
        return
    try:
        p = Path(path).expanduser()
        if p.is_file():
            r["cubase_modified"] = datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d")
            r["cubase_auto"] = True
    except (OSError, ValueError):
        pass


@bp.get("/api/cubase-mtime")
def cubase_mtime():
    """Re-read a .cpr (or any file) modified date from a path on this machine."""
    require_loopback()
    path = (request.args.get("path") or "").strip()
    if not path:
        return jsonify(exists=False, modified="")
    try:
        p = Path(path).expanduser()
        if not p.is_file():
            return jsonify(exists=False, modified="")
        modified = datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d")
        payload = {"exists": True, "modified": modified}
        if p.suffix.lower() == ".cpr":
            from ..services import cpr
            bpm = cpr.read_tempo(p)
            if bpm is not None:
                payload["bpm"] = bpm
        return jsonify(payload)
    except (OSError, ValueError):
        return jsonify(exists=False, modified="")


def _track(r: dict) -> dict:
    r["checklist"] = json.loads(r.get("checklist") or "[]")
    r["credits"] = json.loads(r.get("credits") or "[]")
    r["time_seconds"] = int(r.get("time_seconds") or 0)
    r["running"] = bool(r.get("running_since"))
    r.pop("audio_file", None)
    r.pop("audio_name", None)
    sp = {}
    raw = (r.get("bounce_spectral") or "").strip()
    if raw:
        try:
            sp = json.loads(raw)
        except json.JSONDecodeError:
            sp = {}
    r["bounce_spectral"] = sp if isinstance(sp, dict) else {}
    _cubase_info(r)
    return r


# SELECT used for board cards: the track plus a few cheap counters.
_TRACK_SELECT = (
    "SELECT t.*, p.name AS project_name, p.colour AS project_colour, p.archived AS project_archived, "
    "(SELECT COUNT(*) FROM track_audio a WHERE a.track_id = t.id) AS audio_count, "
    "(SELECT COUNT(*) FROM track_comments c WHERE c.track_id = t.id AND c.done = 0) AS open_comments, "
    "(SELECT COALESCE(SUM(seconds), 0) FROM time_entries e "
    "   WHERE e.track_id = t.id AND e.ended_at IS NOT NULL) AS time_seconds, "
    "(SELECT started_at FROM time_entries e WHERE e.track_id = t.id AND e.ended_at IS NULL LIMIT 1) AS running_since, "
    "(SELECT a.lufs FROM track_audio a WHERE a.track_id = t.id ORDER BY a.id DESC LIMIT 1) AS latest_lufs, "
    "(SELECT a.stereo_width FROM track_audio a WHERE a.track_id = t.id AND a.bounce_status = 'ready' "
    " ORDER BY a.id DESC LIMIT 1) AS bounce_width, "
    "(SELECT a.spectral_json FROM track_audio a WHERE a.track_id = t.id AND a.bounce_status = 'ready' "
    " ORDER BY a.id DESC LIMIT 1) AS bounce_spectral "
    "FROM tracks t LEFT JOIN projects p ON p.id = t.project_id "
)


def _version(r: dict, with_peaks: bool = True) -> dict:
    stored_peaks = json.loads(r.get("peaks") or "[]")
    peaks = stored_peaks if with_peaks else []
    spectral = {}
    raw_sp = (r.get("spectral_json") or "").strip()
    if raw_sp:
        try:
            spectral = json.loads(raw_sp)
        except json.JSONDecodeError:
            spectral = {}
    bands = {}
    raw_bands = (r.get("bands_json") or "").strip()
    if raw_bands:
        try:
            bands = json.loads(raw_bands)
        except json.JSONDecodeError:
            bands = {}
    curve = {}
    raw_curve = (r.get("curve_json") or "").strip()
    if raw_curve:
        try:
            curve = json.loads(raw_curve)
        except json.JSONDecodeError:
            curve = {}
    sections = []
    raw_sections = (r.get("sections_json") or "").strip()
    if raw_sections:
        try:
            parsed = json.loads(raw_sections)
            if isinstance(parsed, list):
                sections = parsed
        except json.JSONDecodeError:
            sections = []
    out = {
        "id": r["id"],
        "track_id": r["track_id"],
        "label": r["label"],
        "url": f"/media/versions/{r['id']}",
        "original_name": r["original_name"],
        "size": r["size"],
        **audio_store.status(r),
        "duration": r["duration"],
        "lufs": r["lufs"],
        "peak_db": r["peak_db"],
        "short_term_max": r.get("short_term_max"),
        "lra": r.get("lra"),
        "peaks": peaks,
        # older measurements (approximate method) count as not analysed, so they are re-measured once
        # Use stored peaks even for lite polls — empty `peaks` in the payload must not mean "not analysed".
        "analysed": bool(stored_peaks) and r["duration"] is not None and (r.get("analysis_ver") or 0) >= ANALYSIS_VERSION,
        "stereo_width": r.get("stereo_width"),
        "stereo_corr": r.get("stereo_corr"),
        "spectral": spectral if isinstance(spectral, dict) else {},
        "bands": bands if isinstance(bands, dict) else {},
        "curve": curve if isinstance(curve, dict) else {},
        "sections": sections,
        "clip_count": r.get("clip_count"),
        "clip_pct": r.get("clip_pct"),
        "est_bpm": r.get("est_bpm"),
        "est_key": r.get("est_key") or "",
        "bounce_status": r.get("bounce_status") or "",
        "bounce_error": r.get("bounce_error") or "",
        "bounce_progress": r.get("bounce_progress") or "",
        "bounce_pct": int(r.get("bounce_pct") or 0),
        "bounce_analysed_at": r.get("bounce_analysed_at") or "",
        "created_at": r["created_at"],
    }
    # So the open track modal can refresh Details BPM/key after Analyse bounce
    tr = one("SELECT bpm, musical_key FROM tracks WHERE id = ?", (r["track_id"],))
    if tr:
        out["track_bpm"] = tr["bpm"]
        out["track_musical_key"] = tr.get("musical_key") or ""
    return out


def _track_detail(tid: int) -> dict:
    t = one(_TRACK_SELECT + "WHERE t.id = ?", (tid,))
    if not t:
        abort(404)
    t = _track(t)
    t["versions"] = [
        _version(v) for v in rows("SELECT * FROM track_audio WHERE track_id = ? ORDER BY id", (tid,))
    ]
    t["comments"] = rows(
        "SELECT * FROM track_comments WHERE track_id = ? ORDER BY at_seconds, id", (tid,)
    )
    for c in t["comments"]:
        c["done"] = bool(c["done"])
    t["time_entries"] = rows(
        "SELECT * FROM time_entries WHERE track_id = ? ORDER BY started_at DESC, id DESC LIMIT 60", (tid,)
    )
    return t


# ------------------------------------------------------------------ pages
@bp.get("/projects/")
@bp.get("/projects/<int:project_id>")
def board(project_id=None):
    project = None
    if project_id is not None:
        project = one("SELECT * FROM projects WHERE id = ?", (project_id,))
        if not project:
            abort(404)
        project = _project(project)
    return render_template("projects/board.html", project=project, types=PROJECT_TYPES)


# -------------------------------------------------------------------- API
@bp.get("/api/board")
def api_board():
    project_id = request.args.get("project_id", type=int)
    stages = rows("SELECT * FROM stages ORDER BY position")
    sql = _TRACK_SELECT
    args = ()
    if project_id:
        sql += "WHERE t.project_id = ? "
        args = (project_id,)
    else:
        # the combined board hides archived projects
        sql += "WHERE (t.project_id IS NULL OR p.archived = 0) "
    tracks = [_track(t) for t in rows(sql + "ORDER BY t.position, t.id", args)]
    by_stage = {s["id"]: [] for s in stages}
    for t in tracks:
        by_stage.setdefault(t["stage_id"], []).append(t)
    for s in stages:
        s["tracks"] = by_stage[s["id"]]
    projects = [
        _project(p)
        for p in rows(
            "SELECT id, name, artist, colour, archived, cover_file FROM projects ORDER BY name COLLATE NOCASE"
        )
    ]
    return jsonify(
        {
            "stages": stages,
            "projects": projects,
            "total": len(tracks),
            "time_total": sum(t["time_seconds"] for t in tracks),
        }
    )


# ---- stages (the board columns, managed in Settings)
@bp.get("/api/stages")
def stages_list():
    return jsonify(rows("SELECT * FROM stages ORDER BY position"))


@bp.post("/api/stages")
def stages_create():
    d = request.get_json(silent=True) or {}
    name = (d.get("name") or "").strip()
    if not name:
        return jsonify(error="Name required"), 400
    colour = d.get("colour") if COLOUR.match(d.get("colour") or "") else "#8a8a90"
    db = get_db()
    pos = db.execute("SELECT COALESCE(MAX(position) + 1, 0) FROM stages").fetchone()[0]
    cur = db.execute(
        "INSERT INTO stages (name, colour, position) VALUES (?, ?, ?)", (name[:40], colour, pos)
    )
    db.commit()
    return jsonify(one("SELECT * FROM stages WHERE id = ?", (cur.lastrowid,))), 201


@bp.put("/api/stages/<int:sid>")
def stages_update(sid):
    d = request.get_json(silent=True) or {}
    cur = one("SELECT * FROM stages WHERE id = ?", (sid,))
    if not cur:
        abort(404)
    name = (d.get("name", cur["name"]) or "").strip() or cur["name"]
    colour = d.get("colour") if COLOUR.match(d.get("colour") or "") else cur["colour"]
    db = get_db()
    db.execute("UPDATE stages SET name = ?, colour = ? WHERE id = ?", (name[:40], colour, sid))
    db.commit()
    return jsonify(one("SELECT * FROM stages WHERE id = ?", (sid,)))


@bp.post("/api/stages/reorder")
def stages_reorder():
    ids = (request.get_json(silent=True) or {}).get("ids", [])
    db = get_db()
    for pos, sid in enumerate(ids):
        db.execute("UPDATE stages SET position = ? WHERE id = ?", (pos, sid))
    db.commit()
    return jsonify(ok=True)


@bp.delete("/api/stages/<int:sid>")
def stages_delete(sid):
    db = get_db()
    others = db.execute(
        "SELECT id FROM stages WHERE id != ? ORDER BY position", (sid,)
    ).fetchall()
    if not others:
        return jsonify(error="You need at least one stage."), 400
    # tracks in the deleted stage move to the first remaining stage
    target = others[0]["id"]
    end = db.execute(
        "SELECT COALESCE(MAX(position) + 1, 0) FROM tracks WHERE stage_id = ?", (target,)
    ).fetchone()[0]
    for t in db.execute(
        "SELECT id FROM tracks WHERE stage_id = ? ORDER BY position", (sid,)
    ).fetchall():
        db.execute("UPDATE tracks SET stage_id = ?, position = ? WHERE id = ?", (target, end, t["id"]))
        end += 1
    db.execute("DELETE FROM stages WHERE id = ?", (sid,))
    db.commit()
    return jsonify(ok=True, moved_to=target)


# ---- projects (albums / EPs / singles)
def _project_fields(d, cur=None):
    cur = cur or {}
    colour = d.get("colour") if COLOUR.match(d.get("colour") or "") else cur.get("colour", "#c8402f")
    ptype = d.get("type") if d.get("type") in PROJECT_TYPES else cur.get("type", "Album")
    upc = re.sub(r"\D", "", str(d.get("upc", cur.get("upc", "")) or ""))[:14]
    return {
        "name": (d.get("name", cur.get("name")) or "").strip()[:100],
        "artist": (d.get("artist", cur.get("artist", "")) or "").strip()[:100],
        "type": ptype,
        "colour": colour,
        "notes": d.get("notes", cur.get("notes", "")) or "",
        "upc": upc,
        "release_date": _date_or_empty(d.get("release_date", cur.get("release_date", ""))),
        "archived": 1 if d.get("archived", cur.get("archived", 0)) else 0,
    }


@bp.post("/api/projects")
def projects_create():
    f = _project_fields(request.get_json(silent=True) or {})
    if not f["name"]:
        return jsonify(error="Name required"), 400
    db = get_db()
    cur = db.execute(
        "INSERT INTO projects (name, artist, type, colour, notes, upc, release_date, archived) "
        "VALUES (:name, :artist, :type, :colour, :notes, :upc, :release_date, :archived)",
        f,
    )
    activity.log("project", "Created project", f["name"], url=f"/projects/{cur.lastrowid}")
    db.commit()
    return jsonify(_project(one("SELECT * FROM projects WHERE id = ?", (cur.lastrowid,)))), 201


@bp.put("/api/projects/<int:pid>")
def projects_update(pid):
    cur = one("SELECT * FROM projects WHERE id = ?", (pid,))
    if not cur:
        abort(404)
    f = _project_fields(request.get_json(silent=True) or {}, cur)
    if not f["name"]:
        return jsonify(error="Name required"), 400
    db = get_db()
    db.execute(
        "UPDATE projects SET name=:name, artist=:artist, type=:type, colour=:colour, notes=:notes, "
        "upc=:upc, release_date=:release_date, archived=:archived WHERE id=:id",
        {**f, "id": pid},
    )
    if bool(cur["archived"]) != bool(f["archived"]):
        activity.log("project", "Archived project" if f["archived"] else "Restored project from archive", f["name"], url=f"/projects/{pid}")
    elif cur["name"] != f["name"]:
        activity.log("project", "Renamed project", f["name"], f"was “{cur['name']}”", f"/projects/{pid}")
    db.commit()
    return jsonify(_project(one("SELECT * FROM projects WHERE id = ?", (pid,))))


@bp.delete("/api/projects/<int:pid>")
def projects_delete(pid):
    """Tracks are kept (they become 'no project'); only the project is removed."""
    cur = one("SELECT name, cover_file FROM projects WHERE id = ?", (pid,))
    if not cur:
        abort(404)
    db = get_db()
    relink = [{"table": "tracks", "id": t["id"], "col": "project_id", "value": pid}
              for t in rows("SELECT id FROM tracks WHERE project_id = ?", (pid,))]
    u = trash.stash(db, "project", cur["name"], [("projects", "id = ?", (pid,))], [("covers", cur["cover_file"])], relink)
    db.execute("DELETE FROM projects WHERE id = ?", (pid,))
    activity.log("project", "Deleted project", cur["name"], "its tracks were kept")
    db.commit()
    return jsonify(ok=True, undo=u)


@bp.post("/api/projects/<int:pid>/cover")
def projects_cover_upload(pid):
    cur = one("SELECT * FROM projects WHERE id = ?", (pid,))
    if not cur:
        abort(404)
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify(error="Choose an image."), 400
    ext = Path(f.filename).suffix.lower()
    if ext not in IMAGE_EXT:
        return jsonify(error="Use a jpg, png, webp or gif image."), 400
    _unlink("covers", cur["cover_file"])
    stored = f"{uuid.uuid4().hex}{ext}"
    f.save(_upload_sub("covers") / stored)
    db = get_db()
    db.execute("UPDATE projects SET cover_file = ? WHERE id = ?", (stored, pid))
    db.commit()
    return jsonify(_project(one("SELECT * FROM projects WHERE id = ?", (pid,))))


@bp.delete("/api/projects/<int:pid>/cover")
def projects_cover_delete(pid):
    cur = one("SELECT * FROM projects WHERE id = ?", (pid,))
    if not cur:
        abort(404)
    _unlink("covers", cur["cover_file"])
    db = get_db()
    db.execute("UPDATE projects SET cover_file = '' WHERE id = ?", (pid,))
    db.commit()
    return jsonify(_project(one("SELECT * FROM projects WHERE id = ?", (pid,))))


# ---- tracks
def _track_fields(d, cur=None):
    cur = cur or {}
    project_id = _int_or_none(d["project_id"]) if "project_id" in d else cur.get("project_id")
    if project_id and not one("SELECT id FROM projects WHERE id = ?", (project_id,)):
        project_id = None
    checklist = (
        _clean_checklist(d["checklist"]) if "checklist" in d else json.loads(cur.get("checklist") or "[]")
    )
    credits = (
        _clean_credits(d["credits"]) if "credits" in d else json.loads(cur.get("credits") or "[]")
    )
    return {
        "project_id": project_id,
        "title": (d.get("title", cur.get("title", "")) or "").strip()[:150],
        "artist": (d.get("artist", cur.get("artist", "")) or "").strip()[:100],
        "bpm": _int_or_none(d["bpm"]) if "bpm" in d else cur.get("bpm"),
        "musical_key": (d.get("musical_key", cur.get("musical_key", "")) or "").strip()[:12],
        "genre": _clean_genre(d.get("genre", cur.get("genre", ""))),
        "due_date": _date_or_empty(d.get("due_date", cur.get("due_date", ""))),
        "notes": d.get("notes", cur.get("notes", "")) or "",
        "checklist": json.dumps(checklist),
        "credits": json.dumps(credits),
        "isrc": _clean_isrc(d.get("isrc", cur.get("isrc", ""))),
        "cubase_path": (d.get("cubase_path", cur.get("cubase_path", "")) or "").strip()[:500],
        "cubase_modified": _date_or_empty(d.get("cubase_modified", cur.get("cubase_modified", ""))),
    }


@bp.get("/api/tracks/recent")
def tracks_recent():
    """Track list for producer-chat context (updated first, then newest). All non-archived tracks."""
    out = rows(
        "SELECT t.id, t.title, t.artist, p.name AS project FROM tracks t "
        "LEFT JOIN projects p ON p.id = t.project_id "
        "WHERE (p.archived IS NULL OR p.archived = 0) "
        "ORDER BY t.updated_at DESC, t.id DESC"
    )
    return jsonify(out)


@bp.get("/api/tracks/<int:tid>")
def tracks_get(tid):
    from ..services import cubase_watch
    cubase_watch.sync_track(get_db(), tid)
    return jsonify(_track_detail(tid))


@bp.post("/api/tracks")
def tracks_create():
    d = request.get_json(silent=True) or {}
    f = _track_fields(d)
    if not f["title"]:
        return jsonify(error="Title required"), 400
    db = get_db()
    stage_id = _int_or_none(d.get("stage_id"))
    if not stage_id or not one("SELECT id FROM stages WHERE id = ?", (stage_id,)):
        first = one("SELECT id FROM stages ORDER BY position LIMIT 1")
        stage_id = first["id"]
    if not f["artist"] and f["project_id"]:
        f["artist"] = one("SELECT artist FROM projects WHERE id = ?", (f["project_id"],))["artist"]
    pos = db.execute(
        "SELECT COALESCE(MAX(position) + 1, 0) FROM tracks WHERE stage_id = ?", (stage_id,)
    ).fetchone()[0]
    cur = db.execute(
        "INSERT INTO tracks (project_id, stage_id, position, title, artist, bpm, musical_key, genre, "
        "due_date, notes, checklist, credits, isrc, cubase_path, cubase_modified) "
        "VALUES (:project_id, :stage_id, :position, :title, :artist, :bpm, :musical_key, :genre, "
        ":due_date, :notes, :checklist, :credits, :isrc, :cubase_path, :cubase_modified)",
        {**f, "stage_id": stage_id, "position": pos},
    )
    activity.log("track", "Created track", f["title"], url=f"/projects/{f['project_id'] or ''}?track={cur.lastrowid}")
    db.commit()
    return jsonify(_track_detail(cur.lastrowid)), 201


@bp.put("/api/tracks/<int:tid>")
def tracks_update(tid):
    cur = one("SELECT * FROM tracks WHERE id = ?", (tid,))
    if not cur:
        abort(404)
    d = request.get_json(silent=True) or {}
    f = _track_fields(d, cur)
    if not f["title"]:
        return jsonify(error="Title required"), 400
    stage_id = cur["stage_id"]
    pos = cur["position"]
    new_stage = _int_or_none(d.get("stage_id"))
    db = get_db()
    if new_stage and new_stage != stage_id and one("SELECT id FROM stages WHERE id = ?", (new_stage,)):
        stage_id = new_stage
        pos = db.execute(
            "SELECT COALESCE(MAX(position) + 1, 0) FROM tracks WHERE stage_id = ?", (stage_id,)
        ).fetchone()[0]
    db.execute(
        "UPDATE tracks SET project_id=:project_id, stage_id=:stage_id, position=:position, title=:title, "
        "artist=:artist, bpm=:bpm, musical_key=:musical_key, genre=:genre, due_date=:due_date, notes=:notes, "
        "checklist=:checklist, credits=:credits, isrc=:isrc, cubase_path=:cubase_path, "
        "cubase_modified=:cubase_modified, updated_at=datetime('now') WHERE id=:id",
        {**f, "stage_id": stage_id, "position": pos, "id": tid},
    )
    if stage_id != cur["stage_id"]:
        _log_move(cur["title"], cur["stage_id"], stage_id, tid, cur["project_id"])
    db.commit()
    return jsonify(_track_detail(tid))


@bp.delete("/api/tracks/<int:tid>")
def tracks_delete(tid):
    cur = one("SELECT title FROM tracks WHERE id = ?", (tid,))
    if not cur:
        abort(404)
    db = get_db()
    files = [("tracks", v["filename"]) for v in rows("SELECT filename FROM track_audio WHERE track_id = ?", (tid,)) if v["filename"]]
    u = trash.stash(db, "track", cur["title"], [
        ("tracks", "id = ?", (tid,)), ("track_audio", "track_id = ?", (tid,)), ("track_comments", "track_id = ?", (tid,)),
        ("time_entries", "track_id = ? AND ended_at IS NOT NULL", (tid,)), ("plugin_usage", "track_id = ?", (tid,)),
    ], files)
    db.execute("DELETE FROM tracks WHERE id = ?", (tid,))
    activity.log("track", "Deleted track", cur["title"])
    db.commit()
    return jsonify(ok=True, undo=u)


@bp.post("/api/tracks/reorder")
def tracks_reorder():
    """Body: {"columns": {"<stage_id>": [track_id, ...], ...}} — only the columns
    touched by a drag. Each track gets its stage + position from the list."""
    cols = (request.get_json(silent=True) or {}).get("columns", {})
    db = get_db()
    for stage_id, ids in cols.items():
        for pos, tid in enumerate(ids):
            before = one("SELECT title, stage_id, project_id FROM tracks WHERE id = ?", (int(tid),))
            if before and before["stage_id"] != int(stage_id):
                _log_move(before["title"], before["stage_id"], int(stage_id), int(tid), before["project_id"])
            db.execute(
                "UPDATE tracks SET stage_id = ?, position = ? WHERE id = ?",
                (int(stage_id), pos, int(tid)),
            )
    db.commit()
    return jsonify(ok=True)


# ---- audio versions
@bp.post("/api/tracks/<int:tid>/versions")
def versions_create(tid):
    if not one("SELECT id FROM tracks WHERE id = ?", (tid,)):
        abort(404)
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify(error="Choose an audio file."), 400
    ext = Path(f.filename).suffix.lower()
    if ext not in AUDIO_EXT:
        return jsonify(error="Use mp3, wav, m4a, ogg, flac or aiff."), 400
    stored = f"{uuid.uuid4().hex}{ext}"
    path = _upload_sub("tracks") / stored
    f.save(path)
    label = (request.form.get("label") or "").strip() or Path(f.filename).stem
    db = get_db()
    cur = db.execute(
        "INSERT INTO track_audio (track_id, label, filename, original_name, size) VALUES (?, ?, ?, ?, ?)",
        (tid, label[:60], stored, Path(f.filename).name[:180], path.stat().st_size),
    )
    db.execute("UPDATE tracks SET updated_at = datetime('now') WHERE id = ?", (tid,))
    t = one("SELECT title, project_id FROM tracks WHERE id = ?", (tid,))
    activity.log("audio", "Uploaded audio version", label or Path(f.filename).name, f"on {t['title']}", f"/projects/{t['project_id'] or ''}?track={tid}")
    db.commit()
    return jsonify(_version(one("SELECT * FROM track_audio WHERE id = ?", (cur.lastrowid,)))), 201


@bp.post("/api/tracks/<int:tid>/versions/from-paths")
def versions_from_paths(tid):
    """Desktop: link audio files in place. The portal stores the path, not a copy."""
    require_loopback()
    t = one("SELECT title, project_id FROM tracks WHERE id = ?", (tid,))
    if not t:
        abort(404)
    paths = (request.get_json(silent=True) or {}).get("paths") or []
    if not isinstance(paths, list) or not paths:
        return jsonify(error="Choose an audio file."), 400
    db = get_db()
    created = []
    errors = []
    for raw in paths:
        try:
            path = audio_store.check_source(raw)
        except ValueError as e:
            errors.append(str(e))
            continue
        mtime, size = audio_store.file_stat(path)
        label = path.stem[:60]
        cur = db.execute(
            "INSERT INTO track_audio (track_id, label, filename, original_name, size, source_path, source_mtime, source_size) "
            "VALUES (?, ?, '', ?, ?, ?, ?, ?)",
            (tid, label, path.name[:180], size, str(path), mtime, size),
        )
        created.append(cur.lastrowid)
        activity.log("audio", "Linked audio version", label, f"on {t['title']}", f"/projects/{t['project_id'] or ''}?track={tid}")
    if created:
        db.execute("UPDATE tracks SET updated_at = datetime('now') WHERE id = ?", (tid,))
        db.commit()
    if not created:
        return jsonify(error=errors[0] if errors else "Choose an audio file."), 400
    versions = [_version(one("SELECT * FROM track_audio WHERE id = ?", (vid,))) for vid in created]
    return jsonify(versions=versions, errors=errors), 201


@bp.get("/media/versions/<int:vid>")
def version_media(vid):
    cur = one("SELECT * FROM track_audio WHERE id = ?", (vid,))
    if not cur:
        abort(404)
    path = audio_store.playback_path(cur)
    if not path:
        abort(404)
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return send_file(path, mimetype=mime, conditional=True, download_name=cur["original_name"] or path.name)


@bp.put("/api/versions/<int:vid>/link")
def versions_link(vid):
    """Remember the original bounce for a version that was copied into the portal."""
    require_loopback()
    cur = one("SELECT * FROM track_audio WHERE id = ?", (vid,))
    if not cur:
        abort(404)
    raw = (request.get_json(silent=True) or {}).get("path") or ""
    try:
        path = audio_store.check_source(raw)
    except ValueError as e:
        return jsonify(error=str(e)), 400
    mtime, size = audio_store.file_stat(path)
    db = get_db()
    db.execute(
        "UPDATE track_audio SET source_path=?, source_mtime=?, source_size=? WHERE id=?",
        (str(path), mtime, size, vid),
    )
    t = one("SELECT title, project_id FROM tracks WHERE id = ?", (cur["track_id"],))
    label = cur["label"] or cur["original_name"]
    activity.log(
        "audio",
        "Linked audio version",
        label,
        f"on {t['title']}" if t else "",
        f"/projects/{(t or {}).get('project_id') or ''}?track={cur['track_id']}",
    )
    db.execute("UPDATE tracks SET updated_at = datetime('now') WHERE id = ?", (cur["track_id"],))
    db.commit()
    return jsonify(_version(one("SELECT * FROM track_audio WHERE id = ?", (vid,))))


@bp.put("/api/versions/<int:vid>/freeze")
def versions_freeze(vid):
    """Freeze copies the linked original into the portal. Unfreeze removes that copy."""
    cur = one("SELECT * FROM track_audio WHERE id = ?", (vid,))
    if not cur:
        abort(404)
    want = bool((request.get_json(silent=True) or {}).get("frozen"))
    info = audio_store.status(cur)
    db = get_db()
    t = one("SELECT title, project_id FROM tracks WHERE id = ?", (cur["track_id"],))
    label = cur["label"] or cur["original_name"]
    if want:
        if info["frozen"] and audio_store.copy_path(cur["filename"]):
            return jsonify(_version(cur))
        source = audio_store.linked_path(cur.get("source_path"))
        if not source:
            return jsonify(error="The original file is missing, so this version cannot be frozen."), 400
        try:
            stored, size = audio_store.freeze_copy(source)
        except OSError as e:
            return jsonify(error=str(e)), 400
        mtime, src_size = audio_store.file_stat(source)
        db.execute(
            "UPDATE track_audio SET filename=?, size=?, source_mtime=?, source_size=? WHERE id=?",
            (stored, size, mtime, src_size, vid),
        )
        activity.log("audio", "Froze audio version", label, f"on {t['title']}" if t else "", f"/projects/{(t or {}).get('project_id') or ''}?track={cur['track_id']}")
    else:
        if not info["frozen"]:
            return jsonify(_version(cur))
        source = audio_store.linked_path(cur.get("source_path"))
        if not source:
            return jsonify(error="The original file is missing. Keep the frozen copy, or the version cannot play."), 400
        try:
            audio_store.remove_copy(cur["filename"])
        except OSError as e:
            return jsonify(error=str(e)), 400
        mtime, size = audio_store.file_stat(source)
        db.execute(
            "UPDATE track_audio SET filename='', size=?, source_mtime=?, source_size=? WHERE id=?",
            (size, mtime, size, vid),
        )
        activity.log("audio", "Unfroze audio version", label, f"on {t['title']}" if t else "", f"/projects/{(t or {}).get('project_id') or ''}?track={cur['track_id']}")
    db.execute("UPDATE tracks SET updated_at = datetime('now') WHERE id = ?", (cur["track_id"],))
    db.commit()
    return jsonify(_version(one("SELECT * FROM track_audio WHERE id = ?", (vid,))))


@bp.put("/api/versions/<int:vid>")
def versions_update(vid):
    cur = one("SELECT * FROM track_audio WHERE id = ?", (vid,))
    if not cur:
        abort(404)
    d = request.get_json(silent=True) or {}
    label = (d.get("label", cur["label"]) or "").strip()[:60] or cur["label"]
    duration = _float_or_none(d["duration"]) if "duration" in d else cur["duration"]
    lufs = _float_or_none(d["lufs"]) if "lufs" in d else cur["lufs"]
    try:
        ver = max(0, min(ANALYSIS_VERSION, int(d["analysis_ver"]))) if "analysis_ver" in d else cur["analysis_ver"]
    except (TypeError, ValueError):
        ver = cur["analysis_ver"]
    peak_db = _float_or_none(d["peak_db"]) if "peak_db" in d else cur["peak_db"]
    short_term_max = _float_or_none(d["short_term_max"]) if "short_term_max" in d else cur.get("short_term_max")
    lra = _float_or_none(d["lra"]) if "lra" in d else cur.get("lra")
    peaks = cur["peaks"]
    if "peaks" in d and isinstance(d["peaks"], list):
        vals = [round(max(0.0, min(1.0, _float_or_none(p) or 0.0)), 3) for p in d["peaks"][:2000]]
        peaks = json.dumps(vals)
    db = get_db()
    db.execute(
        "UPDATE track_audio SET label=?, duration=?, lufs=?, peak_db=?, short_term_max=?, lra=?, peaks=?, analysis_ver=? WHERE id=?",
        (label, duration, lufs, peak_db, short_term_max, lra, peaks, ver, vid),
    )
    db.commit()
    return jsonify(_version(one("SELECT * FROM track_audio WHERE id = ?", (vid,))))


@bp.delete("/api/versions/<int:vid>")
def versions_delete(vid):
    cur = one("SELECT * FROM track_audio WHERE id = ?", (vid,))
    if not cur:
        abort(404)
    db = get_db()
    label = f"{cur['label'] or cur['original_name']}"
    u = trash.stash(db, "audio version", label, [("track_audio", "id = ?", (vid,)), ("track_comments", "audio_id = ?", (vid,))],
                    [("tracks", cur["filename"])] if cur["filename"] else [])
    db.execute("DELETE FROM track_audio WHERE id = ?", (vid,))
    t = one("SELECT title FROM tracks WHERE id = ?", (cur["track_id"],))
    activity.log("audio", "Deleted audio version", label, f"on {t['title']}" if t else "")
    db.commit()
    return jsonify(ok=True, undo=u)


@bp.post("/api/versions/<int:vid>/analyse")
def versions_analyse(vid):
    """On-demand Analyse bounce (spectrum / width / corr / clips / BPM / key). Optional librosa deps."""
    from ..services import bounce_analyse as ba

    cur = one("SELECT id FROM track_audio WHERE id = ?", (vid,))
    if not cur:
        abort(404)
    try:
        row = ba.start_analyse(vid)
    except LookupError:
        abort(404)
    except ValueError as e:
        return jsonify(error=str(e)), 400
    return jsonify(_version(row))


@bp.get("/api/versions/compare")
def versions_compare():
    """Measured B minus A comparison of two analysed versions on the same track."""
    from ..services import bounce_compare as bc

    try:
        a_id = int(request.args.get("a") or 0)
        b_id = int(request.args.get("b") or 0)
    except (TypeError, ValueError):
        a_id = b_id = 0
    if not a_id or not b_id or a_id == b_id:
        return jsonify(error="Choose two different versions."), 400
    a = one("SELECT * FROM track_audio WHERE id = ?", (a_id,))
    b = one("SELECT * FROM track_audio WHERE id = ?", (b_id,))
    if not a or not b:
        abort(404)
    if a["track_id"] != b["track_id"]:
        return jsonify(error="Compare versions from the same track."), 400
    return jsonify(bc.compare_rows(a, b))


@bp.get("/api/versions/<int:vid>")
def versions_get(vid):
    cur = one("SELECT * FROM track_audio WHERE id = ?", (vid,))
    if not cur:
        abort(404)
    lite = request.args.get("lite") in ("1", "true", "yes")
    return jsonify(_version(cur, with_peaks=not lite))


# ---- timestamped comments
@bp.post("/api/tracks/<int:tid>/comments")
def comments_create(tid):
    if not one("SELECT id FROM tracks WHERE id = ?", (tid,)):
        abort(404)
    d = request.get_json(silent=True) or {}
    text = (d.get("text") or "").strip()[:500]
    if not text:
        return jsonify(error="Write a comment first."), 400
    audio_id = _int_or_none(d.get("audio_id"))
    if audio_id and not one("SELECT id FROM track_audio WHERE id = ? AND track_id = ?", (audio_id, tid)):
        audio_id = None
    at = max(0.0, _float_or_none(d.get("at_seconds")) or 0.0)
    db = get_db()
    cur = db.execute(
        "INSERT INTO track_comments (track_id, audio_id, at_seconds, text) VALUES (?, ?, ?, ?)",
        (tid, audio_id, round(at, 2), text),
    )
    db.commit()
    c = one("SELECT * FROM track_comments WHERE id = ?", (cur.lastrowid,))
    c["done"] = bool(c["done"])
    return jsonify(c), 201


@bp.put("/api/comments/<int:cid>")
def comments_update(cid):
    cur = one("SELECT * FROM track_comments WHERE id = ?", (cid,))
    if not cur:
        abort(404)
    d = request.get_json(silent=True) or {}
    text = (d.get("text", cur["text"]) or "").strip()[:500] or cur["text"]
    done = 1 if d.get("done", cur["done"]) else 0
    db = get_db()
    db.execute("UPDATE track_comments SET text = ?, done = ? WHERE id = ?", (text, done, cid))
    db.commit()
    c = one("SELECT * FROM track_comments WHERE id = ?", (cid,))
    c["done"] = bool(c["done"])
    return jsonify(c)


@bp.delete("/api/comments/<int:cid>")
def comments_delete(cid):
    db = get_db()
    db.execute("DELETE FROM track_comments WHERE id = ?", (cid,))
    db.commit()
    return jsonify(ok=True)


# ---- time tracking
def _running():
    return one(
        "SELECT e.*, t.title, t.project_id FROM time_entries e JOIN tracks t ON t.id = e.track_id "
        "WHERE e.ended_at IS NULL ORDER BY e.id DESC LIMIT 1"
    )


def _timer_json(e):
    if not e:
        return {"running": None}
    return {
        "running": {
            "id": e["id"],
            "track_id": e["track_id"],
            "title": e["title"],
            "project_id": e["project_id"],
            "started_at": e["started_at"],
            "elapsed": max(0, int((_now() - _parse_iso(e["started_at"])).total_seconds())),
        }
    }


def _stop_running(db):
    now = _now()
    for e in db.execute("SELECT id, started_at FROM time_entries WHERE ended_at IS NULL").fetchall():
        secs = max(0, int((now - _parse_iso(e["started_at"])).total_seconds()))
        db.execute(
            "UPDATE time_entries SET ended_at = ?, seconds = ? WHERE id = ?", (_iso(now), secs, e["id"])
        )
        t = db.execute("SELECT t.title, t.project_id, t.id FROM tracks t JOIN time_entries x ON x.track_id = t.id WHERE x.id = ?", (e["id"],)).fetchone()
        if t and secs >= 60:
            activity.log("time", "Logged time", t["title"], f"{round(secs / 60)} min (timer)", f"/projects/{t['project_id'] or ''}?track={t['id']}")


@bp.get("/api/timer")
def timer_get():
    return jsonify(_timer_json(_running()))


@bp.post("/api/tracks/<int:tid>/timer/start")
def timer_start(tid):
    if not one("SELECT id FROM tracks WHERE id = ?", (tid,)):
        abort(404)
    db = get_db()
    _stop_running(db)  # only one timer at a time
    db.execute("INSERT INTO time_entries (track_id, started_at) VALUES (?, ?)", (tid, _iso(_now())))
    db.commit()
    return jsonify(_timer_json(_running()))


@bp.post("/api/timer/stop")
def timer_stop():
    db = get_db()
    _stop_running(db)
    db.commit()
    return jsonify(_timer_json(None))


@bp.post("/api/tracks/<int:tid>/time")
def time_add(tid):
    """Manual entry: {"minutes": 45, "note": "...", "date": "YYYY-MM-DD"}"""
    if not one("SELECT id FROM tracks WHERE id = ?", (tid,)):
        abort(404)
    d = request.get_json(silent=True) or {}
    minutes = _float_or_none(d.get("minutes"))
    if not minutes or minutes <= 0 or minutes > 24 * 60:
        return jsonify(error="Enter minutes between 1 and 1440."), 400
    day = _date_or_empty(d.get("date")) or _now().strftime("%Y-%m-%d")
    stamp = f"{day}T12:00:00Z"
    db = get_db()
    db.execute(
        "INSERT INTO time_entries (track_id, started_at, ended_at, seconds, note) VALUES (?, ?, ?, ?, ?)",
        (tid, stamp, stamp, int(round(minutes * 60)), (d.get("note") or "").strip()[:200]),
    )
    t = one("SELECT title, project_id FROM tracks WHERE id = ?", (tid,))
    activity.log("time", "Logged time", t["title"], f"{round(minutes)} min (added by hand)", f"/projects/{t['project_id'] or ''}?track={tid}")
    db.commit()
    return jsonify(_track_detail(tid)), 201


@bp.delete("/api/time/<int:eid>")
def time_delete(eid):
    db = get_db()
    e = one("SELECT seconds FROM time_entries WHERE id = ?", (eid,))
    u = trash.stash(db, "time entry", f"{round((e['seconds'] if e else 0) / 60)} min logged time", [("time_entries", "id = ?", (eid,))]) if e else None
    db.execute("DELETE FROM time_entries WHERE id = ?", (eid,))
    db.commit()
    return jsonify(ok=True, undo=u)


# ---- checklist templates
def _clean_items(items):
    out = []
    for i in (items or [])[:80]:
        s = str(i).strip()[:200]
        if s:
            out.append(s)
    return out


def _template(r):
    r["items"] = json.loads(r["items"] or "[]")
    return r


@bp.get("/api/templates")
def templates_list():
    return jsonify([_template(t) for t in rows("SELECT * FROM checklist_templates ORDER BY position, id")])


@bp.post("/api/templates")
def templates_create():
    d = request.get_json(silent=True) or {}
    name = (d.get("name") or "").strip()[:60]
    if not name:
        return jsonify(error="Give the template a name."), 400
    db = get_db()
    pos = db.execute("SELECT COALESCE(MAX(position) + 1, 0) FROM checklist_templates").fetchone()[0]
    cur = db.execute(
        "INSERT INTO checklist_templates (name, items, position) VALUES (?, ?, ?)",
        (name, json.dumps(_clean_items(d.get("items"))), pos),
    )
    db.commit()
    return jsonify(_template(one("SELECT * FROM checklist_templates WHERE id = ?", (cur.lastrowid,)))), 201


@bp.put("/api/templates/<int:tid>")
def templates_update(tid):
    cur = one("SELECT * FROM checklist_templates WHERE id = ?", (tid,))
    if not cur:
        abort(404)
    d = request.get_json(silent=True) or {}
    name = (d.get("name", cur["name"]) or "").strip()[:60] or cur["name"]
    items = _clean_items(d["items"]) if "items" in d else json.loads(cur["items"])
    db = get_db()
    db.execute(
        "UPDATE checklist_templates SET name = ?, items = ? WHERE id = ?", (name, json.dumps(items), tid)
    )
    db.commit()
    return jsonify(_template(one("SELECT * FROM checklist_templates WHERE id = ?", (tid,))))


@bp.delete("/api/templates/<int:tid>")
def templates_delete(tid):
    db = get_db()
    cur = one("SELECT name FROM checklist_templates WHERE id = ?", (tid,))
    u = trash.stash(db, "checklist template", cur["name"], [("checklist_templates", "id = ?", (tid,))]) if cur else None
    db.execute("DELETE FROM checklist_templates WHERE id = ?", (tid,))
    db.commit()
    return jsonify(ok=True, undo=u)
