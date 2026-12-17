"""Activity log: a short, human-readable line for each meaningful change."""
from __future__ import annotations

from ..db import get_db

KEEP_DAYS = 365


def log(kind: str, action: str, label: str = "", detail: str = "", url: str = "") -> None:
    """Record an event. Does not commit: call it before the endpoint's own db.commit()."""
    try:
        get_db().execute(
            "INSERT INTO activity (kind, action, label, detail, url) VALUES (?, ?, ?, ?, ?)",
            (kind, action[:80], (label or "")[:160], (detail or "")[:300], url[:200]),
        )
    except Exception:  # logging must never break the real action
        pass


def prune(db) -> None:
    db.execute("DELETE FROM activity WHERE at < datetime('now', ?)", (f"-{KEEP_DAYS} days",))
