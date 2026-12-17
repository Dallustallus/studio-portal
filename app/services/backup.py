"""Backup / restore the instance database and uploaded media as a zip."""
from __future__ import annotations

import shutil
import sqlite3
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path


MANIFEST = "studio-backup.json"


def _db_path(app) -> Path:
    return Path(app.config["DATABASE"])


def _upload_dir(app) -> Path:
    return Path(app.config["UPLOAD_DIR"])


def _safe_extract_member(zf: zipfile.ZipFile, member: str, dest: Path) -> None:
    """Extract one zip member under dest, blocking path-traversal."""
    info = zf.getinfo(member)
    # zip slips: reject absolute / parent paths
    name = info.filename.replace("\\", "/")
    if name.startswith("/") or ".." in Path(name).parts:
        raise ValueError(f"Unsafe path in backup: {name}")
    target = (dest / name).resolve()
    if not str(target).startswith(str(dest.resolve())):
        raise ValueError(f"Unsafe path in backup: {name}")
    target.parent.mkdir(parents=True, exist_ok=True)
    with zf.open(info) as src, open(target, "wb") as out:
        shutil.copyfileobj(src, out)


def build_backup_zip(app) -> Path:
    """Write a zip to a temp file and return its path. Caller must delete it."""
    db = _db_path(app)
    uploads = _upload_dir(app)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    tmp = Path(tempfile.mkdtemp(prefix="studio-bak-"))
    snap = tmp / "studio.db"

    # Consistent SQLite snapshot even while the app is running
    src = sqlite3.connect(str(db))
    try:
        dst = sqlite3.connect(str(snap))
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()

    out = tmp / f"studio-backup-{stamp}.zip"
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            MANIFEST,
            (
                '{\n'
                f'  "app": "studio-portal",\n'
                f'  "created": "{datetime.now(timezone.utc).isoformat()}",\n'
                f'  "version": 1\n'
                "}\n"
            ),
        )
        zf.write(snap, arcname="studio.db")
        if uploads.is_dir():
            for path in uploads.rglob("*"):
                if path.is_file():
                    zf.write(path, arcname=f"uploads/{path.relative_to(uploads).as_posix()}")
    snap.unlink(missing_ok=True)
    return out


def restore_backup_zip(app, zip_path: Path) -> dict:
    """Replace the live database and uploads from a backup zip.

    Returns a short summary. Raises ValueError on bad archives.
    """
    db = _db_path(app)
    uploads = _upload_dir(app)

    try:
        zf = zipfile.ZipFile(zip_path, "r")
    except zipfile.BadZipFile:
        raise ValueError("That file isn't a valid zip archive.")
    with zf:
        names = set(zf.namelist())
        if "studio.db" not in names:
            raise ValueError("This zip isn't a Studio Portal backup (missing studio.db).")

        staging = Path(tempfile.mkdtemp(prefix="studio-restore-"))
        try:
            _safe_extract_member(zf, "studio.db", staging)
            # extract uploads/* into staging/uploads
            for name in names:
                n = name.replace("\\", "/")
                if n.startswith("uploads/") and not n.endswith("/"):
                    _safe_extract_member(zf, name, staging)

            new_db = staging / "studio.db"
            # quick sanity check
            con = sqlite3.connect(str(new_db))
            try:
                tables = {
                    r[0]
                    for r in con.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    ).fetchall()
                }
            finally:
                con.close()
            needed = {"plugins", "tracks", "stages", "projects"}
            if not needed.issubset(tables):
                raise ValueError("Backup database is missing expected tables.")

            # Keep a local safety copy of whatever we're about to overwrite
            safety = db.parent / "backups"
            safety.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
            if db.exists():
                shutil.copy2(db, safety / f"pre-restore-{stamp}.db")

            # Swap database
            db.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(new_db, db)

            # Swap uploads
            if uploads.exists():
                old_uploads = safety / f"pre-restore-uploads-{stamp}"
                if old_uploads.exists():
                    shutil.rmtree(old_uploads)
                shutil.move(str(uploads), str(old_uploads))
            uploads.mkdir(parents=True, exist_ok=True)
            staged_up = staging / "uploads"
            file_count = 0
            if staged_up.is_dir():
                for path in staged_up.rglob("*"):
                    if path.is_file():
                        rel = path.relative_to(staged_up)
                        dest = uploads / rel
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(path, dest)
                        file_count += 1

            return {
                "ok": True,
                "tables": sorted(tables & needed),
                "files": file_count,
                "safety_db": f"instance/backups/pre-restore-{stamp}.db",
            }
        finally:
            shutil.rmtree(staging, ignore_errors=True)
