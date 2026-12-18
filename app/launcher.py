"""Where the data folder (instance) lives — shared by create_app, desktop.py and Settings."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def config_dir() -> Path:
    """Fixed location for launcher prefs (not inside the instance, so it survives a folder switch)."""
    return Path(os.environ.get("APPDATA") or Path.home()) / "StudioPortal"


def launcher_config_path() -> Path:
    return config_dir() / "launcher.json"


def _package_root() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent


def default_instance() -> Path:
    if getattr(sys, "frozen", False):
        return config_dir()
    return _package_root() / "instance"


def read_preferred_instance() -> str | None:
    try:
        raw = json.loads(launcher_config_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return None
    if not isinstance(raw, dict):
        return None
    path = str(raw.get("instance") or "").strip()
    return path or None


def write_preferred_instance(path: str | None) -> None:
    """Set or clear the folder used on the next launch. Does not move data."""
    cfg = launcher_config_path()
    cfg.parent.mkdir(parents=True, exist_ok=True)
    current: dict = {}
    try:
        current = json.loads(cfg.read_text(encoding="utf-8"))
        if not isinstance(current, dict):
            current = {}
    except (OSError, json.JSONDecodeError):
        current = {}
    path = (path or "").strip()
    if path:
        current["instance"] = str(Path(path).expanduser())
    else:
        current.pop("instance", None)
    if current:
        cfg.write_text(json.dumps(current, indent=2), encoding="utf-8")
    elif cfg.is_file():
        cfg.unlink(missing_ok=True)


def resolve_instance() -> tuple[Path, str]:
    """Return (path, source) where source is env | preferred | local | default."""
    env = (os.environ.get("STUDIO_INSTANCE") or "").strip()
    if env:
        return Path(env).expanduser(), "env"

    preferred = read_preferred_instance()
    if preferred:
        return Path(preferred).expanduser(), "preferred"

    if not getattr(sys, "frozen", False):
        local = _package_root() / "instance"
        if local.is_dir():
            return local, "local"

    return default_instance(), "default"


def data_folder_status(current: Path) -> dict:
    preferred = read_preferred_instance()
    env = (os.environ.get("STUDIO_INSTANCE") or "").strip()
    pending = None
    if preferred and not env:
        try:
            if Path(preferred).expanduser().resolve() != current.resolve():
                pending = preferred
        except OSError:
            pending = preferred
    elif preferred and env:
        # Env wins today; still show that a preference is waiting if it differs.
        try:
            if Path(preferred).expanduser().resolve() != Path(env).expanduser().resolve():
                pending = preferred
        except OSError:
            pending = preferred
    return {
        "current": str(current),
        "preferred": preferred,
        "pending": pending,
        "env_override": bool(env),
        "source": "env" if env else (resolve_instance()[1]),
        "default": str(default_instance()),
    }
