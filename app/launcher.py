"""Where the data folder (instance) lives — shared by create_app, desktop.py and Settings."""
from __future__ import annotations

import ipaddress
import json
import os
import socket
import sys
from pathlib import Path

BIND_LOCAL = "127.0.0.1"
BIND_ALL = "0.0.0.0"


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


def _read_cfg() -> dict:
    try:
        raw = json.loads(launcher_config_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _write_cfg(current: dict) -> None:
    cfg = launcher_config_path()
    cfg.parent.mkdir(parents=True, exist_ok=True)
    if current:
        cfg.write_text(json.dumps(current, indent=2), encoding="utf-8")
    elif cfg.is_file():
        cfg.unlink(missing_ok=True)


def read_preferred_instance() -> str | None:
    path = str(_read_cfg().get("instance") or "").strip()
    return path or None


def write_preferred_instance(path: str | None) -> None:
    """Set or clear the folder used on the next launch. Does not move data."""
    current = _read_cfg()
    path = (path or "").strip()
    if path:
        current["instance"] = str(Path(path).expanduser())
    else:
        current.pop("instance", None)
    _write_cfg(current)


def local_ipv4_addresses() -> list[str]:
    """LAN IPv4 addresses on this machine (no loopback / link-local)."""
    found: list[str] = []

    def add(raw: str) -> None:
        try:
            ip = ipaddress.ip_address(raw)
        except ValueError:
            return
        if ip.version != 4 or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified:
            return
        text = str(ip)
        if text not in found:
            found.append(text)

    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            add(info[4][0])
    except OSError:
        pass
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(("1.1.1.1", 80))
            add(probe.getsockname()[0])
        finally:
            probe.close()
    except OSError:
        pass
    return found


def allowed_binds() -> list[str]:
    return [BIND_LOCAL, BIND_ALL, *local_ipv4_addresses()]


def normalise_bind(raw: str | None) -> str | None:
    host = (raw or "").strip()
    if not host:
        return None
    if host in (BIND_LOCAL, BIND_ALL, "localhost"):
        return BIND_LOCAL if host == "localhost" else host
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return None
    if ip.version != 4:
        return None
    return str(ip)


def read_preferred_bind() -> str | None:
    return normalise_bind(str(_read_cfg().get("bind") or ""))


def write_preferred_bind(host: str | None) -> None:
    current = _read_cfg()
    host = normalise_bind(host) if host else None
    if host and host != BIND_LOCAL:
        current["bind"] = host
    else:
        current.pop("bind", None)
    _write_cfg(current)


def resolve_bind() -> tuple[str, str]:
    """Return (host, source) where source is env | preferred | default.

    HOST wins when set. A saved LAN address that is no longer on this machine falls back to localhost.
    """
    env = normalise_bind(os.environ.get("HOST") or "")
    if env:
        return env, "env"
    preferred = read_preferred_bind()
    if preferred:
        if preferred in (BIND_LOCAL, BIND_ALL) or preferred in local_ipv4_addresses():
            return preferred, "preferred"
        return BIND_LOCAL, "default"
    return BIND_LOCAL, "default"


def connect_host(bind: str) -> str:
    """Address the local window / browser should open. 0.0.0.0 is not a connect target."""
    return BIND_LOCAL if bind == BIND_ALL else bind


def bind_status(port: int | None = None, current: str | None = None) -> dict:
    current = (current or os.environ.get("STUDIO_BOUND") or "").strip() or BIND_LOCAL
    preferred = read_preferred_bind()
    env = normalise_bind(os.environ.get("HOST") or "")
    pending = None
    wanted = preferred or BIND_LOCAL
    if env:
        wanted_cmp = env
    else:
        wanted_cmp = wanted if (wanted in (BIND_LOCAL, BIND_ALL) or wanted in local_ipv4_addresses()) else BIND_LOCAL
    if wanted_cmp != current:
        pending = wanted_cmp
    addrs = local_ipv4_addresses()
    urls = []
    if port and current != BIND_LOCAL:
        hosts = addrs if current == BIND_ALL else ([current] if current in addrs or current != BIND_LOCAL else [])
        if current not in (BIND_LOCAL, BIND_ALL) and current not in hosts:
            hosts = [current, *hosts]
        for h in hosts:
            urls.append(f"http://{h}:{port}/")
    return {
        "current": current,
        "preferred": preferred or BIND_LOCAL,
        "pending": pending,
        "env_override": bool(env),
        "source": "env" if env else resolve_bind()[1],
        "addresses": addrs,
        "choices": [
            {"value": BIND_LOCAL, "label": "This PC only (127.0.0.1)"},
            {"value": BIND_ALL, "label": "LAN — all interfaces (0.0.0.0)"},
            *[{"value": ip, "label": f"LAN — {ip} only"} for ip in addrs],
        ],
        "urls": urls,
        "lan": current != BIND_LOCAL,
        "port": port,
    }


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
