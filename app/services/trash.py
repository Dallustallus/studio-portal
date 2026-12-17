"""Soft-delete support: snapshot what is about to be deleted so it can be put back ("Undo").

Rows are stored as JSON in the `trash` table. Files (audio, screenshots, artwork) are moved to
instance/trash/<id>/ instead of being deleted, and moved back on restore. Items older than
KEEP_DAYS are removed for good.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
from pathlib import Path

from flask import current_app

KEEP_DAYS = 14


class RestoreError(Exception):
    pass


def _root() -> Path:
    return Path(current_app.config["DATABASE"]).parent / "trash"


def _uploads() -> Path:
    return Path(current_app.config["UPLOAD_DIR"])


def stash(db, kind: str, label: str, parts: list[tuple], files: list[tuple] = (), relink: list[dict] = ()) -> dict:
    """Call BEFORE running the DELETE statements, then commit.

    parts:  [(table, "where clause", params), ...]; the first entry is the item itself.
    files:  [(upload sub-folder, file name), ...] moved into the trash folder.
    relink: [{"table", "id", "col", "value"}] values to set back on restore (e.g. tracks' project_id).
    """
    tables = []
    for table, where, params in parts:
        rows = [dict(r) for r in db.execute(f"SELECT * FROM {table} WHERE {where}", params).fetchall()]
        tables.append({"table": table, "rows": rows})
    cur = db.execute("INSERT INTO trash (kind, label, payload) VALUES (?, ?, '{}')", (kind, label[:160]))
    tid = cur.lastrowid
    moved = []
    for sub, name in files:
        if not name:
            continue
        src = _uploads() / sub / name
        if src.is_file():
            dest = _root() / str(tid) / sub / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dest))
            moved.append({"sub": sub, "name": name})
    db.execute("UPDATE trash SET payload = ? WHERE id = ?",
               (json.dumps({"tables": tables, "files": moved, "relink": list(relink)}), tid))
    return {"id": tid, "label": label, "kind": kind}


def _exists(db, table: str, pk) -> bool:
    return pk is not None and db.execute(f"SELECT 1 FROM {table} WHERE id = ?", (pk,)).fetchone() is not None


def _fixup(db, table: str, row: dict) -> dict:
    """Parents may have changed since the delete; point at something that still exists."""
    if table == "tracks":
        if row.get("project_id") and not _exists(db, "projects", row["project_id"]):
            row["project_id"] = None
        if not _exists(db, "stages", row.get("stage_id")):
            first = db.execute("SELECT id FROM stages ORDER BY position LIMIT 1").fetchone()
            row["stage_id"] = first["id"]
    return row


def restore(db, tid: int) -> dict:
    r = db.execute("SELECT * FROM trash WHERE id = ?", (tid,)).fetchone()
    if not r:
        raise RestoreError("That item is no longer in the recycle bin.")
    payload = json.loads(r["payload"])
    skipped = 0
    try:
        for i, part in enumerate(payload["tables"]):
            for row in part["rows"]:
                row = _fixup(db, part["table"], dict(row))
                cols = list(row)
                sql = f"INSERT INTO {part['table']} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})"
                try:
                    db.execute(sql, [row[c] for c in cols])
                except sqlite3.IntegrityError:
                    if i == 0:
                        raise RestoreError("Can't restore it: something with the same name already exists.")
                    skipped += 1        # a related row whose other side no longer exists
        for rl in payload.get("relink", []):
            if _exists(db, rl["table"], rl["id"]) and (rl["col"] != "project_id" or _exists(db, "projects", rl["value"])):
                db.execute(f"UPDATE {rl['table']} SET {rl['col']} = ? WHERE id = ?", (rl["value"], rl["id"]))
    except Exception:
        db.rollback()
        raise
    for f in payload.get("files", []):
        src = _root() / str(tid) / f["sub"] / f["name"]
        if src.is_file():
            dest = _uploads() / f["sub"] / f["name"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dest))
    db.execute("DELETE FROM trash WHERE id = ?", (tid,))
    db.commit()
    shutil.rmtree(_root() / str(tid), ignore_errors=True)
    return {"kind": r["kind"], "label": r["label"], "skipped": skipped}


def listing(db) -> list[dict]:
    return [dict(x) for x in db.execute("SELECT id, kind, label, created_at FROM trash ORDER BY id DESC LIMIT 100")]


def discard(db, tid: int) -> None:
    db.execute("DELETE FROM trash WHERE id = ?", (tid,))
    db.commit()
    shutil.rmtree(_root() / str(tid), ignore_errors=True)


def purge(db) -> int:
    old = [x["id"] for x in db.execute("SELECT id FROM trash WHERE created_at < datetime('now', ?)", (f"-{KEEP_DAYS} days",))]
    for tid in old:
        discard(db, tid)
    return len(old)
