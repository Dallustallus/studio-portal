"""Scheduled backups, run by a small background thread inside the app.

Living inside the app (instead of a systemd timer) means it works the same when the portal is run as a
service, from a terminal, or later as a desktop app. If the computer was off at the scheduled time the
backup simply runs the next time the app is up.
"""
from __future__ import annotations

import re
import shutil
import threading
from datetime import datetime, timedelta
from pathlib import Path

from ..db import get_setting, set_setting
from . import activity, trash
from .backup import build_backup_zip

DEFAULTS = {"enabled": True, "every": "daily", "hour": 3, "weekday": 0, "keep": 7, "folder": ""}
NAME_RE = re.compile(r"^auto-\d{8}-\d{6}\.zip$")
_lock = threading.Lock()


def settings() -> dict:
    s = {**DEFAULTS, **(get_setting("autobackup", {}) or {})}
    return s


def clean(d: dict, cur: dict) -> dict:
    s = dict(cur)
    if "enabled" in d:
        s["enabled"] = bool(d["enabled"])
    if d.get("every") in ("daily", "weekly"):
        s["every"] = d["every"]
    for key, lo, hi in (("hour", 0, 23), ("weekday", 0, 6), ("keep", 1, 60)):
        if key in d:
            try:
                s[key] = max(lo, min(hi, int(d[key])))
            except (TypeError, ValueError):
                pass
    if "folder" in d:
        s["folder"] = (d["folder"] or "").strip()[:300]
    return s


def folder_for(app, s: dict) -> Path:
    if s["folder"]:
        return Path(s["folder"]).expanduser()
    return Path(app.config["DATABASE"]).parent / "backups" / "auto"


def listing(folder: Path) -> list[dict]:
    if not folder.is_dir():
        return []
    out = []
    for p in sorted(folder.iterdir(), reverse=True):
        if NAME_RE.match(p.name) and p.is_file():
            out.append({"name": p.name, "size": p.stat().st_size,
                        "at": datetime.strptime(p.name[5:-4], "%Y%m%d-%H%M%S").strftime("%Y-%m-%d %H:%M")})
    return out


def last_slot(now: datetime, s: dict) -> datetime:
    """The most recent moment a backup was scheduled for."""
    slot = now.replace(hour=s["hour"], minute=0, second=0, microsecond=0)
    if s["every"] == "weekly":
        slot -= timedelta(days=(slot.weekday() - s["weekday"]) % 7)
    if slot > now:
        slot -= timedelta(days=7 if s["every"] == "weekly" else 1)
    return slot


def is_due(now: datetime, s: dict, last: datetime | None) -> bool:
    return bool(s["enabled"]) and (last is None or last < last_slot(now, s))


def run_backup(app, reason: str = "scheduled") -> dict:
    """Make one backup now and prune old ones. Returns the status dict that is also stored in settings."""
    with _lock, app.app_context():
        s = settings()
        folder = folder_for(app, s)
        status = {"at": datetime.now().strftime("%Y-%m-%d %H:%M"), "ok": False, "reason": reason}
        try:
            folder.mkdir(parents=True, exist_ok=True)
            tmp = build_backup_zip(app)
            try:
                dest = folder / f"auto-{datetime.now().strftime('%Y%m%d-%H%M%S')}.zip"
                shutil.move(str(tmp), str(dest))
            finally:
                shutil.rmtree(tmp.parent, ignore_errors=True)
            for old in listing(folder)[s["keep"]:]:
                (folder / old["name"]).unlink(missing_ok=True)
            status.update(ok=True, file=dest.name, size=dest.stat().st_size)
            activity.log("system", "Backup created", dest.name, f"{reason}, {dest.stat().st_size // 1024 // 1024} MB")
        except Exception as e:
            status["error"] = f"{type(e).__name__}: {e}"[:300]
            app.logger.exception("backup failed")
            activity.log("system", "Backup failed", "", status["error"])
        set_setting("autobackup_status", status)
        from ..db import get_db
        get_db().commit()
        return status


def _last_backup(app) -> datetime | None:
    items = listing(folder_for(app, settings()))
    return datetime.strptime(items[0]["at"], "%Y-%m-%d %H:%M") if items else None


def tick(app, now: datetime | None = None) -> bool:
    """One scheduler pass: back up if due, tidy the recycle bin and log. Returns True if a backup ran."""
    now = now or datetime.now()
    with app.app_context():
        from ..db import get_db
        try:
            trash.purge(get_db())
            activity.prune(get_db())
            get_db().commit()
        except Exception:
            app.logger.exception("housekeeping failed")
        s = settings()
        due = is_due(now, s, _last_backup(app))
        try:
            from . import studio_manuals

            studio_manuals.maybe_scan(app)
        except Exception:
            app.logger.exception("studio docs scan failed")
    if due:
        run_backup(app, "scheduled")
    return due


def start(app, interval: int = 300) -> None:
    """Start the background thread (once per process)."""
    if app.extensions.get("autobackup_started"):
        return
    app.extensions["autobackup_started"] = True
    stop = threading.Event()
    app.extensions["autobackup_stop"] = stop

    def loop():
        stop.wait(20)                       # let the app finish starting
        while not stop.is_set():
            try:
                tick(app)
            except Exception:
                app.logger.exception("scheduler tick failed")
            stop.wait(interval)

    threading.Thread(target=loop, name="autobackup", daemon=True).start()
    from . import cubase_watch
    cubase_watch.start(app)
