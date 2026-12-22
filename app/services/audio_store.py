"""Resolve audio-version files: a portal copy, or a linked original on disk.

A version is frozen when `filename` points at a copy under uploads/tracks/.
A linked version stores `source_path` and plays that file until it is frozen.
Delete and undo move only the portal copy. The original stays where it is.
"""
from __future__ import annotations

import shutil
import time
import uuid
from pathlib import Path

from flask import current_app

AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".aiff", ".aif", ".webm"}


def uploads_tracks() -> Path:
    d = Path(current_app.config["UPLOAD_DIR"], "tracks")
    d.mkdir(parents=True, exist_ok=True)
    return d


def copy_path(filename: str | None) -> Path | None:
    name = (filename or "").strip()
    if not name or "/" in name or "\\" in name or name in {".", ".."}:
        return None
    path = uploads_tracks() / name
    return path if path.is_file() else None


def linked_path(source_path: str | None) -> Path | None:
    raw = (source_path or "").strip()
    if not raw:
        return None
    path = Path(raw)
    if not path.is_absolute():
        return None
    try:
        path = path.resolve()
    except OSError:
        return None
    if path.is_file() and path.suffix.lower() in AUDIO_EXT:
        return path
    return None


def playback_path(row: dict) -> Path | None:
    """Frozen copy if it is still on disk, otherwise the linked original."""
    copied = copy_path(row.get("filename"))
    if copied:
        return copied
    return linked_path(row.get("source_path"))


def file_stat(path: Path) -> tuple[float, int]:
    st = path.stat()
    return float(st.st_mtime), int(st.st_size)


def status(row: dict) -> dict:
    copied = copy_path(row.get("filename"))
    linked = linked_path(row.get("source_path"))
    frozen = bool((row.get("filename") or "").strip())
    playable = playback_path(row)
    changed = False
    if linked and not copied:
        mtime, size = file_stat(linked)
        stored_m = float(row.get("source_mtime") or 0)
        stored_s = int(row.get("source_size") or 0)
        changed = (stored_s and size != stored_s) or (stored_m and abs(mtime - stored_m) > 1.0)
    return {
        "frozen": frozen,
        "linked": bool((row.get("source_path") or "").strip()),
        "missing": playable is None,
        "changed": bool(changed),
        "can_freeze": (not frozen) and linked is not None,
        "can_unfreeze": frozen and linked is not None,
        "source_path": (row.get("source_path") or "").strip(),
    }


def check_source(raw: str) -> Path:
    path = Path(str(raw or "")).expanduser()
    if not path.is_absolute():
        raise ValueError("Choose an audio file with its full path.")
    try:
        path = path.resolve()
    except OSError as e:
        raise ValueError(str(e)) from e
    if path.suffix.lower() not in AUDIO_EXT:
        raise ValueError("Use mp3, wav, m4a, ogg, flac or aiff.")
    if not path.is_file():
        raise ValueError("File not found: " + str(path))
    if path.stat().st_size <= 0:
        raise ValueError("That audio file is empty.")
    return path


def freeze_copy(source: Path) -> tuple[str, int]:
    stored = f"{uuid.uuid4().hex}{source.suffix.lower()}"
    dest = uploads_tracks() / stored
    shutil.copy2(source, dest)
    return stored, dest.stat().st_size


def remove_copy(filename: str | None) -> None:
    name = (filename or "").strip()
    if not name or "/" in name or "\\" in name:
        return
    path = uploads_tracks() / name
    last = None
    for _ in range(10):
        try:
            path.unlink(missing_ok=True)
            return
        except OSError as e:
            last = e
            time.sleep(0.15)
    raise OSError("Stop playback, then try again. Windows cannot remove an audio file while it is open.") from last
