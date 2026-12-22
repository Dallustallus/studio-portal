"""Paths the desktop bridge may open or reveal. Arbitrary disk locations are refused."""
from __future__ import annotations

from pathlib import Path

from flask import current_app

from ..db import get_setting, rows
from . import autobackup
from .studio_manuals import docs_settings

OPENABLE = {".cpr", ".pdf"}


def _resolve(path: str | Path) -> Path | None:
    try:
        return Path(str(path or "")).expanduser().resolve()
    except (OSError, RuntimeError, ValueError):
        return None


def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _known_files() -> set[Path]:
    found: set[Path] = set()
    for row in rows("SELECT cubase_path FROM tracks WHERE cubase_path != ''"):
        resolved = _resolve(row["cubase_path"])
        if resolved:
            found.add(resolved)
    for row in rows("SELECT source_path FROM track_audio WHERE source_path != ''"):
        resolved = _resolve(row["source_path"])
        if resolved:
            found.add(resolved)
    report = str(get_setting("cubase_report_path", "") or "").strip()
    if report:
        resolved = _resolve(report)
        if resolved:
            found.add(resolved)
    for row in rows("SELECT source_path FROM studio_manuals WHERE source_path != ''"):
        resolved = _resolve(row["source_path"])
        if resolved:
            found.add(resolved)
    return found


def _known_dirs() -> list[Path]:
    dirs = []
    instance = _resolve(current_app.instance_path)
    if instance:
        dirs.append(instance)
    backup = _resolve(autobackup.folder_for(current_app, autobackup.settings()))
    if backup:
        dirs.append(backup)
    docs = str(docs_settings().get("folder") or "").strip()
    if docs:
        resolved = _resolve(docs)
        if resolved:
            dirs.append(resolved)
    return dirs


def allowed_reveal(path: str) -> Path | None:
    resolved = _resolve(path)
    if not resolved or not resolved.exists():
        return None
    if resolved in _known_files():
        return resolved
    for root in _known_dirs():
        if resolved == root or _inside(resolved, root):
            return resolved
    return None


def allowed_open(path: str) -> Path | None:
    resolved = allowed_reveal(path)
    if not resolved or not resolved.is_file():
        return None
    if resolved.suffix.lower() not in OPENABLE:
        return None
    return resolved
