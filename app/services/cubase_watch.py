"""Keep linked Cubase projects in step with the files on disk.

Only paths already stored on tracks are checked. The scan stats those files and,
when a track has no BPM yet, reads the project tempo. It does not walk the disk.
"""
from __future__ import annotations

import threading
import time
from datetime import datetime
from pathlib import Path

from . import cpr

_STABLE_SECONDS = 2.0


def _modified(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d")


def sync_track(db, track_id: int, *, fill_bpm: bool = True, settle: bool = False) -> dict:
    """Update last-saved, and fill an empty BPM, from the linked .cpr. Never overwrites BPM or key."""
    row = db.execute(
        "SELECT id, bpm, cubase_path, cubase_modified FROM tracks WHERE id = ?", (track_id,)
    ).fetchone()
    if not row:
        return {"changed": False}
    path_text = (row["cubase_path"] or "").strip()
    if not path_text:
        return {"changed": False}
    path = Path(path_text).expanduser()
    try:
        if not path.is_file():
            return {"changed": False, "exists": False}
        st = path.stat()
    except OSError:
        return {"changed": False, "exists": False}
    if settle and (time.time() - st.st_mtime) < _STABLE_SECONDS:
        return {"changed": False, "exists": True, "pending": True}

    changed = False
    modified = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d")
    if modified != (row["cubase_modified"] or ""):
        db.execute("UPDATE tracks SET cubase_modified = ? WHERE id = ?", (modified, track_id))
        changed = True

    bpm = row["bpm"]
    filled = None
    if fill_bpm and bpm is None:
        filled = cpr.read_tempo(path)
        if filled is not None:
            cur = db.execute(
                "UPDATE tracks SET bpm = ? WHERE id = ? AND bpm IS NULL", (filled, track_id)
            )
            if cur.rowcount:
                bpm = filled
                changed = True
    if changed:
        db.commit()
    return {"changed": changed, "exists": True, "modified": modified, "bpm": bpm, "filled_bpm": filled}


def sync_known(app) -> int:
    """One pass over tracks that already have a Cubase path. Returns how many rows changed."""
    changed = 0
    with app.app_context():
        from ..db import get_db

        db = get_db()
        ids = [r["id"] for r in db.execute("SELECT id FROM tracks WHERE cubase_path != ''")]
        for tid in ids:
            try:
                if sync_track(db, tid, settle=True).get("changed"):
                    changed += 1
            except Exception:
                app.logger.exception("cubase watch failed for track %s", tid)
    return changed


def start(app, interval: int = 20) -> None:
    """Poll known .cpr paths. Started with the backup scheduler, so tests stay quiet."""
    if app.extensions.get("cubase_watch_started"):
        return
    app.extensions["cubase_watch_started"] = True
    stop = app.extensions.get("autobackup_stop") or threading.Event()
    app.extensions["cubase_watch_stop"] = stop

    def loop():
        stop.wait(8)
        while not stop.is_set():
            try:
                sync_known(app)
            except Exception:
                app.logger.exception("cubase watch failed")
            stop.wait(interval)

    threading.Thread(target=loop, name="cubase-watch", daemon=True).start()
