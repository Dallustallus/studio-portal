"""Plug-in catalogue extras: collections, usage log, presets, bulk image matching,
website auto-fetch and the reports (failed, duplicates, usage, licences)."""
from __future__ import annotations

import csv
import io
import json
import re
import uuid
from datetime import date, timedelta
from difflib import SequenceMatcher
from pathlib import Path

from flask import (Blueprint, Response, abort, current_app, jsonify, render_template, request)

from ..db import get_db, one, rows
from ..services import activity, cpr, matching, trash, webfetch
from .plugins import ALLOWED_IMG, _get

bp = Blueprint("plugintools", __name__)

SUMMARY_SELECT = """
SELECT p.id, p.name, p.vendor, p.kind, p.version, p.tags, p.formats, p.rating, p.favourite, p.enabled,
       p.missing, p.keep_status, p.fail_note, p.failed_at, p.website,
       p.licence_type, p.licence_source, p.licence_price, p.licence_currency, p.licence_date,
       p.licence_renewal, p.licence_notes, (p.licence_serial != '') AS has_serial,
       (SELECT COUNT(*) FROM plugin_usage u WHERE u.plugin_id = p.id) AS use_count,
       (SELECT MAX(u.created_at) FROM plugin_usage u WHERE u.plugin_id = p.id) AS last_used,
       (SELECT i.filename FROM plugin_images i WHERE i.plugin_id = p.id ORDER BY i.position, i.id LIMIT 1) AS cover
FROM plugins p
"""


def _summ(r: dict) -> dict:
    r["tags"] = json.loads(r["tags"] or "[]")
    r["formats"] = json.loads(r["formats"] or "[]")
    r["favourite"] = bool(r["favourite"])
    r["enabled"] = bool(r["enabled"])
    r["missing"] = bool(r["missing"])
    r["has_serial"] = bool(r["has_serial"])
    r["last_used"] = (r["last_used"] or "")[:10]
    r["cover"] = f"/media/plugins/{r['cover']}" if r["cover"] else None
    return r


def _summaries(where: str = "", params: tuple = (), order: str = "p.name COLLATE NOCASE") -> list[dict]:
    return [_summ(r) for r in rows(f"{SUMMARY_SELECT} {where} ORDER BY {order}", params)]


# ================================================================== pages
@bp.get("/plugins/collections")
@bp.get("/plugins/collections/<int:cid>")
def collections_page(cid=None):
    if cid is not None and not one("SELECT 1 FROM collections WHERE id = ?", (cid,)):
        abort(404)
    return render_template("plugins/collections.html", active_id=cid)


@bp.get("/plugins/reports")
def reports_page():
    return render_template("plugins/reports.html")


def sidebar_collections():
    try:
        return rows(
            "SELECT c.id, c.name, COUNT(cp.id) AS n FROM collections c "
            "LEFT JOIN collection_plugins cp ON cp.collection_id = c.id "
            "GROUP BY c.id ORDER BY c.position, c.name COLLATE NOCASE"
        )
    except Exception:
        return []


def attention_counts() -> dict:
    """Numbers for the home page: things worth a look in the catalogue."""
    soon = (date.today() + timedelta(days=60)).isoformat()
    return one(
        "SELECT (SELECT COUNT(*) FROM plugins WHERE enabled = 0) AS failed, "
        "(SELECT COUNT(*) FROM plugins WHERE licence_renewal != '' AND licence_renewal <= ?) AS renewals, "
        "(SELECT COUNT(*) FROM plugins WHERE missing = 1) AS missing",
        (soon,),
    )


# ============================================================ small lookups
@bp.get("/api/plugins/names")
def plugin_names():
    return jsonify(rows("SELECT id, name, vendor, kind FROM plugins ORDER BY name COLLATE NOCASE"))


@bp.get("/api/tracks-lite")
def tracks_lite():
    return jsonify(rows(
        "SELECT t.id, t.title, t.project_id, COALESCE(p.name, '') AS project, COALESCE(p.archived, 0) AS archived "
        "FROM tracks t LEFT JOIN projects p ON p.id = t.project_id "
        "ORDER BY archived, project COLLATE NOCASE, t.title COLLATE NOCASE"
    ))


# =============================================================== collections
def _collection(cid: int) -> dict:
    c = one("SELECT * FROM collections WHERE id = ?", (cid,))
    if not c:
        abort(404)
    c["items"] = []
    ids = rows("SELECT plugin_id, note, position FROM collection_plugins WHERE collection_id = ? ORDER BY position, id", (cid,))
    if ids:
        by_id = {p["id"]: p for p in _summaries(f"WHERE p.id IN ({','.join('?' * len(ids))})", tuple(i["plugin_id"] for i in ids))}
        for i in ids:
            if i["plugin_id"] in by_id:
                c["items"].append({"note": i["note"], "plugin": by_id[i["plugin_id"]]})
    return c


@bp.get("/api/collections")
def collections_list():
    return jsonify(rows(
        "SELECT c.id, c.name, c.description, COUNT(cp.id) AS n FROM collections c "
        "LEFT JOIN collection_plugins cp ON cp.collection_id = c.id "
        "GROUP BY c.id ORDER BY c.position, c.name COLLATE NOCASE"
    ))


@bp.post("/api/collections")
def collections_create():
    d = request.get_json(silent=True) or {}
    name = (d.get("name") or "").strip()
    if not name:
        return jsonify(error="Give the collection a name."), 400
    db = get_db()
    pos = db.execute("SELECT COALESCE(MAX(position) + 1, 0) FROM collections").fetchone()[0]
    cur = db.execute("INSERT INTO collections (name, description, position) VALUES (?, ?, ?)",
                     (name[:80], (d.get("description") or "")[:500], pos))
    activity.log("collection", "Created collection", name[:80], url=f"/plugins/collections/{cur.lastrowid}")
    db.commit()
    return jsonify(_collection(cur.lastrowid)), 201


@bp.get("/api/collections/<int:cid>")
def collections_get(cid):
    return jsonify(_collection(cid))


@bp.put("/api/collections/<int:cid>")
def collections_update(cid):
    c = _collection(cid)
    d = request.get_json(silent=True) or {}
    name = (d.get("name", c["name"]) or "").strip() or c["name"]
    db = get_db()
    db.execute("UPDATE collections SET name=?, description=? WHERE id=?",
               (name[:80], (d.get("description", c["description"]) or "")[:500], cid))
    db.commit()
    return jsonify(_collection(cid))


@bp.delete("/api/collections/<int:cid>")
def collections_delete(cid):
    c = _collection(cid)
    db = get_db()
    u = trash.stash(db, "collection", c["name"], [("collections", "id = ?", (cid,)), ("collection_plugins", "collection_id = ?", (cid,))])
    db.execute("DELETE FROM collections WHERE id = ?", (cid,))
    activity.log("collection", "Deleted collection", c["name"])
    db.commit()
    return jsonify(ok=True, undo=u)


@bp.post("/api/collections/<int:cid>/plugins")
def collections_add(cid):
    _collection(cid)
    d = request.get_json(silent=True) or {}
    ids = d.get("plugin_ids") or ([d["plugin_id"]] if d.get("plugin_id") else [])
    db = get_db()
    pos = db.execute("SELECT COALESCE(MAX(position) + 1, 0) FROM collection_plugins WHERE collection_id = ?", (cid,)).fetchone()[0]
    added = 0
    for pid in ids:
        try:
            pid = int(pid)
        except (TypeError, ValueError):
            continue
        if not db.execute("SELECT 1 FROM plugins WHERE id = ?", (pid,)).fetchone():
            continue
        cur = db.execute("INSERT OR IGNORE INTO collection_plugins (collection_id, plugin_id, position) VALUES (?, ?, ?)",
                         (cid, pid, pos))
        if cur.rowcount:
            pos += 1
            added += 1
    db.commit()
    return jsonify(added=added)


@bp.put("/api/collections/<int:cid>/plugins/<int:pid>")
def collections_note(cid, pid):
    d = request.get_json(silent=True) or {}
    db = get_db()
    db.execute("UPDATE collection_plugins SET note = ? WHERE collection_id = ? AND plugin_id = ?",
               ((d.get("note") or "")[:500], cid, pid))
    db.commit()
    return jsonify(ok=True)


@bp.delete("/api/collections/<int:cid>/plugins/<int:pid>")
def collections_remove(cid, pid):
    db = get_db()
    db.execute("DELETE FROM collection_plugins WHERE collection_id = ? AND plugin_id = ?", (cid, pid))
    db.commit()
    return jsonify(ok=True)


@bp.post("/api/collections/<int:cid>/reorder")
def collections_reorder(cid):
    ids = (request.get_json(silent=True) or {}).get("ids") or []
    db = get_db()
    for pos, pid in enumerate(ids):
        db.execute("UPDATE collection_plugins SET position = ? WHERE collection_id = ? AND plugin_id = ?", (pos, cid, pid))
    db.commit()
    return jsonify(ok=True)


# ================================================================ usage log
def _usage_rows(where: str, params: tuple) -> list[dict]:
    return rows(
        "SELECT u.id, u.plugin_id, u.track_id, u.note, u.created_at, "
        "pl.name AS plugin, pl.vendor, pl.kind, t.title AS track, t.project_id, COALESCE(p.name, '') AS project, "
        "(SELECT i.filename FROM plugin_images i WHERE i.plugin_id = pl.id ORDER BY i.position, i.id LIMIT 1) AS cover "
        "FROM plugin_usage u JOIN plugins pl ON pl.id = u.plugin_id JOIN tracks t ON t.id = u.track_id "
        f"LEFT JOIN projects p ON p.id = t.project_id {where} ORDER BY u.created_at DESC, u.id DESC", params)


def _fix_cover(lst):
    for r in lst:
        r["cover"] = f"/media/plugins/{r['cover']}" if r.get("cover") else None
    return lst


@bp.get("/api/plugins/<int:pid>/usage")
def usage_for_plugin(pid):
    _get(pid)
    return jsonify(_usage_rows("WHERE u.plugin_id = ?", (pid,)))


@bp.get("/api/tracks/<int:tid>/plugins")
def usage_for_track(tid):
    return jsonify(_fix_cover(_usage_rows("WHERE u.track_id = ?", (tid,))))


@bp.post("/api/tracks/<int:tid>/suggest-plugins")
def suggest_plugins_from_cpr(tid):
    """Scan a Cubase .cpr and suggest catalogue plug-ins. Nothing is saved until the client POSTs /api/usage."""
    tr = one("SELECT id, cubase_path FROM tracks WHERE id = ?", (tid,))
    if not tr:
        abort(404)
    d = request.get_json(silent=True) or {}
    path = Path(str(d.get("path") or tr.get("cubase_path") or "").strip()).expanduser()
    if not path.is_file():
        return jsonify(error="Cubase project file not found. Set the .cpr path on the Details tab first."), 400
    if path.suffix.lower() != ".cpr":
        return jsonify(error="That doesn’t look like a .cpr file."), 400
    try:
        # size guard — a few hundred MB projects are fine to string-scan; refuse absurd files
        if path.stat().st_size > 80 * 1024 * 1024:
            return jsonify(error="That .cpr is too large to scan here."), 400
    except OSError as e:
        return jsonify(error=str(e)), 400

    plugins = rows("SELECT id, name, vendor FROM plugins")
    used = {r["plugin_id"] for r in rows("SELECT plugin_id FROM plugin_usage WHERE track_id = ?", (tid,))}
    try:
        suggestions = cpr.suggest_from_path(path, plugins, exclude_ids=used)
    except OSError as e:
        return jsonify(error=str(e)), 400
    return jsonify(path=str(path), suggestions=suggestions, already_logged=len(used))


@bp.post("/api/usage")
def usage_add():
    d = request.get_json(silent=True) or {}
    try:
        pid, tid = int(d.get("plugin_id")), int(d.get("track_id"))
    except (TypeError, ValueError):
        return jsonify(error="Choose a plug-in and a track."), 400
    if not one("SELECT 1 AS x FROM plugins WHERE id = ?", (pid,)) or not one("SELECT 1 AS x FROM tracks WHERE id = ?", (tid,)):
        return jsonify(error="Plug-in or track not found."), 404
    db = get_db()
    cur = db.execute("INSERT OR IGNORE INTO plugin_usage (plugin_id, track_id, note) VALUES (?, ?, ?)",
                     (pid, tid, (d.get("note") or "")[:300]))
    if cur.rowcount:
        pl = one("SELECT name FROM plugins WHERE id = ?", (pid,))
        tr = one("SELECT title FROM tracks WHERE id = ?", (tid,))
        activity.log("plugin", "Logged plug-in use", pl["name"], f"on {tr['title']}", f"/plugins/?open={pid}")
    db.commit()
    return jsonify(ok=True), 201


@bp.put("/api/usage/<int:uid>")
def usage_update(uid):
    d = request.get_json(silent=True) or {}
    db = get_db()
    db.execute("UPDATE plugin_usage SET note = ? WHERE id = ?", ((d.get("note") or "")[:300], uid))
    db.commit()
    return jsonify(ok=True)


@bp.delete("/api/usage/<int:uid>")
def usage_delete(uid):
    db = get_db()
    db.execute("DELETE FROM plugin_usage WHERE id = ?", (uid,))
    db.commit()
    return jsonify(ok=True)


# ================================================================== presets
@bp.get("/api/plugins/<int:pid>/presets")
def presets_list(pid):
    _get(pid)
    return jsonify(rows("SELECT * FROM plugin_presets WHERE plugin_id = ? ORDER BY name COLLATE NOCASE", (pid,)))


@bp.post("/api/plugins/<int:pid>/presets")
def presets_add(pid):
    _get(pid)
    d = request.get_json(silent=True) or {}
    name = (d.get("name") or "").strip()
    if not name:
        return jsonify(error="Give the preset a name."), 400
    db = get_db()
    cur = db.execute("INSERT INTO plugin_presets (plugin_id, name, details) VALUES (?, ?, ?)",
                     (pid, name[:120], (d.get("details") or "")[:2000]))
    db.commit()
    return jsonify(one("SELECT * FROM plugin_presets WHERE id = ?", (cur.lastrowid,))), 201


@bp.put("/api/presets/<int:rid>")
def presets_update(rid):
    r = one("SELECT * FROM plugin_presets WHERE id = ?", (rid,))
    if not r:
        abort(404)
    d = request.get_json(silent=True) or {}
    db = get_db()
    db.execute("UPDATE plugin_presets SET name = ?, details = ? WHERE id = ?",
               (((d.get("name", r["name"]) or "").strip() or r["name"])[:120],
                (d.get("details", r["details"]) or "")[:2000], rid))
    db.commit()
    return jsonify(one("SELECT * FROM plugin_presets WHERE id = ?", (rid,)))


@bp.delete("/api/presets/<int:rid>")
def presets_delete(rid):
    db = get_db()
    r = one("SELECT name FROM plugin_presets WHERE id = ?", (rid,))
    u = trash.stash(db, "preset", r["name"], [("plugin_presets", "id = ?", (rid,))]) if r else None
    db.execute("DELETE FROM plugin_presets WHERE id = ?", (rid,))
    db.commit()
    return jsonify(ok=True, undo=u)


# =========================================================== bulk image match
@bp.post("/api/plugins/match-images")
def match_images():
    names = (request.get_json(silent=True) or {}).get("files") or []
    names = [str(n)[:260] for n in names[:600]]
    prepared = matching.prepare(rows("SELECT id, name, vendor FROM plugins"))
    return jsonify(matching.match_files(names, prepared))


# ============================================================ website fetch
def _allow_private() -> bool:
    return bool(current_app.config.get("ALLOW_PRIVATE_FETCH"))


@bp.post("/api/plugins/<int:pid>/fetch-info")
def fetch_info(pid):
    """Look at the plug-in's web page and propose a description + image. Nothing is saved."""
    p = _get(pid)
    url = ((request.get_json(silent=True) or {}).get("url") or p["website"] or "").strip()
    if not url:
        return jsonify(error="Add the plug-in's website first."), 400
    try:
        info = webfetch.page_info(url, _allow_private())
    except webfetch.FetchError as e:
        return jsonify(error=str(e)), 502
    if not info["description"] and not info["image"]:
        return jsonify(error="That page has no description or preview image to use."), 404
    return jsonify(info)


@bp.post("/api/plugins/<int:pid>/fetch-image")
def fetch_image(pid):
    """Download one image (chosen by the user from fetch-info) and add it to the gallery."""
    _get(pid)
    url = ((request.get_json(silent=True) or {}).get("url") or "").strip()
    try:
        data, ext = webfetch.fetch_image(url, _allow_private())
    except webfetch.FetchError as e:
        return jsonify(error=str(e)), 502
    name = f"{uuid.uuid4().hex}{ext}"
    Path(current_app.config["UPLOAD_DIR"], "plugins", name).write_bytes(data)
    db = get_db()
    pos = db.execute("SELECT COALESCE(MAX(position) + 1, 0) FROM plugin_images WHERE plugin_id = ?", (pid,)).fetchone()[0]
    db.execute("INSERT INTO plugin_images (plugin_id, filename, position) VALUES (?, ?, ?)", (pid, name, pos))
    db.commit()
    return jsonify(_get(pid))


# ================================================================== reports
def _csv(filename: str, header: list[str], data: list[list]) -> Response:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(data)
    return Response("\ufeff" + buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@bp.get("/api/reports/failed")
def report_failed():
    last = one("SELECT created_at, filename, details FROM import_log ORDER BY id DESC LIMIT 1")
    block = json.loads(last["details"]).get("blocklisted", []) if last else []
    return jsonify(plugins=_summaries("WHERE p.enabled = 0", order="p.failed_at DESC, p.name COLLATE NOCASE"),
                   blocklisted=block, blocklist_from=(last["created_at"][:10] if last else ""))


@bp.get("/api/reports/failed.csv")
def report_failed_csv():
    data = _summaries("WHERE p.enabled = 0", order="p.name COLLATE NOCASE")
    return _csv("failed-plugins.csv", ["Plug-in", "Vendor", "Type", "Version", "Formats", "Marked failed", "What goes wrong"],
                [[p["name"], p["vendor"], p["kind"], p["version"], " ".join(p["formats"]), p["failed_at"], p["fail_note"]] for p in data])


FUNCTION_TAGS: set[str] | None = None


def _function_tags() -> set[str]:
    global FUNCTION_TAGS
    if FUNCTION_TAGS is None:
        from ..services.cubase import AUTO_VOCAB
        FUNCTION_TAGS = {t.lower() for t in AUTO_VOCAB}
    return FUNCTION_TAGS


@bp.get("/api/reports/duplicates")
def report_duplicates():
    """Same-job plug-ins: ?tag=compressor lists every plug-in with that tag, best candidates first.
    Without ?tag the response is just the list of tags that have more than one plug-in."""
    tag = (request.args.get("tag") or "").strip().lower()
    allp = _summaries()
    counts: dict[str, int] = {}
    for p in allp:
        for t in p["tags"]:
            if t.lower() in _function_tags():
                counts[t.lower()] = counts.get(t.lower(), 0) + 1
    tags = sorted(({"tag": t, "n": n} for t, n in counts.items() if n > 1), key=lambda x: (-x["n"], x["tag"]))
    plugins = []
    if tag:
        plugins = [p for p in allp if tag in (t.lower() for t in p["tags"])]
        plugins.sort(key=lambda p: (-p["use_count"], -p["rating"], p["name"].lower()))
    return jsonify(tags=tags, plugins=plugins)


def _compact(name: str) -> str:
    s = re.sub(r"\b(stereo|mono|vst3?|x64|64\s*bit|plugin|plug-in)\b", " ", name.lower())
    return re.sub(r"[^a-z0-9]", "", s)


@bp.get("/api/reports/lookalikes")
def report_lookalikes():
    """Plug-ins whose names are the same or nearly the same: re-installs, old versions, near-duplicates."""
    allp = _summaries()
    keyed = [(p, _compact(p["name"])) for p in allp]
    keyed = [(p, k) for p, k in keyed if len(k) >= 4]
    parent = list(range(len(keyed)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    buckets: dict[str, list[int]] = {}
    for i, (_, k) in enumerate(keyed):
        buckets.setdefault(k[:3], []).append(i)
    for idx in buckets.values():
        for a in range(len(idx)):
            for b in range(a + 1, len(idx)):
                i, j = idx[a], idx[b]
                (p, ka), (q, kb) = keyed[i], keyed[j]
                if ka == kb:
                    ok = True
                else:
                    sm = SequenceMatcher(None, ka, kb)
                    if sm.real_quick_ratio() < 0.88 or sm.quick_ratio() < 0.88:
                        continue
                    r = sm.ratio()
                    same_vendor = (p["vendor"] or "").lower() == (q["vendor"] or "").lower()
                    ok = r >= (0.88 if same_vendor else 0.94)
                if ok:
                    parent[find(i)] = find(j)
    groups: dict[int, list[int]] = {}
    for i in range(len(keyed)):
        groups.setdefault(find(i), []).append(i)
    out = []
    for members in groups.values():
        if len(members) < 2:
            continue
        keys = [keyed[i][1] for i in members]
        stripped = {re.sub(r"\d+", "", k) for k in keys}
        if len(set(keys)) == 1:
            label = "Same name"
        elif len(stripped) == 1:
            label = "Different versions"
        else:
            label = "Similar names"
        out.append({"label": label, "plugins": [keyed[i][0] for i in members]})
    order = {"Same name": 0, "Different versions": 1, "Similar names": 2}
    out.sort(key=lambda g: (order[g["label"]], g["plugins"][0]["name"].lower()))
    return jsonify(out[:300])


@bp.get("/api/reports/usage")
def report_usage():
    allp = _summaries(order="use_count DESC, p.name COLLATE NOCASE")
    used = [p for p in allp if p["use_count"]]
    never = [p for p in allp if not p["use_count"] and not p["missing"]]
    return jsonify(most_used=used[:40], used_total=len(used), never=never, total=len(allp))


def _licensed(extra: str = "") -> list[dict]:
    return _summaries(
        "WHERE (p.licence_type != '' OR p.licence_price IS NOT NULL OR p.licence_renewal != '' "
        "OR p.licence_source != '' OR p.licence_date != '')",
        order="CASE WHEN p.licence_renewal = '' THEN 1 ELSE 0 END, p.licence_renewal, p.name COLLATE NOCASE")


@bp.get("/api/reports/licences")
def report_licences():
    data = _licensed()
    today = date.today().isoformat()
    soon = (date.today() + timedelta(days=60)).isoformat()
    totals: dict[str, dict] = {}
    for p in data:
        if p["licence_price"] is not None:
            t = totals.setdefault(p["licence_currency"] or "£", {"currency": p["licence_currency"] or "£", "total": 0.0, "count": 0})
            t["total"] = round(t["total"] + p["licence_price"], 2)
            t["count"] += 1
        r = p["licence_renewal"]
        p["renewal_state"] = "overdue" if r and r < today else "soon" if r and r <= soon else ""
    return jsonify(plugins=data, totals=list(totals.values()),
                   due=sum(1 for p in data if p["renewal_state"]), total=len(data))


@bp.get("/api/reports/licences.csv")
def report_licences_csv():
    """Serial numbers are deliberately left out of the export."""
    data = _licensed()
    return _csv("plugin-licences.csv",
                ["Plug-in", "Vendor", "Licence", "Bought from", "Price", "Currency", "Purchased", "Renewal / update due", "Notes"],
                [[p["name"], p["vendor"], p["licence_type"], p["licence_source"],
                  "" if p["licence_price"] is None else p["licence_price"], p["licence_currency"],
                  p["licence_date"], p["licence_renewal"], p["licence_notes"]] for p in data])


# ------------------------------------------------------------------- serials
@bp.get("/api/plugins/<int:pid>/serial")
def serial_get(pid):
    """Serials aren't sent with the normal plug-in list; the drawer asks for one when you open it."""
    from ..services import secrets

    r = one("SELECT licence_serial FROM plugins WHERE id = ?", (pid,))
    if not r:
        abort(404)
    return jsonify(serial=secrets.unprotect(r["licence_serial"] or ""))
