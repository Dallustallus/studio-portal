"""Producer assistant: settings + OpenAI-compatible connection test."""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urljoin, urlparse

DEFAULTS = {
    "enabled": False,
    "base_url": "http://127.0.0.1:8888/v1",
    "model": "",
    # Same OpenAI-compatible server for now; used when manuals RAG lands.
    # nomic-embed-text is a common local default (Ollama / LM Studio); change if your host uses another id.
    "embedding_model": "nomic-embed-text",
    "api_key": "",
    "web_search": False,
}

_MAX_URL = 300
_MAX_MODEL = 120
_MAX_KEY = 500


def sanitise(raw: dict | None, previous: dict | None = None) -> dict:
    """Merge UI input with previous settings. Empty api_key keeps the previous key."""
    prev = {**DEFAULTS, **(previous or {})}
    d = raw or {}
    out = {
        "enabled": bool(d["enabled"]) if "enabled" in d else bool(prev.get("enabled")),
        "base_url": str(d.get("base_url", prev.get("base_url") or DEFAULTS["base_url"])).strip()[:_MAX_URL],
        "model": str(d.get("model", prev.get("model") or "")).strip()[:_MAX_MODEL],
        "api_key": str(prev.get("api_key") or ""),
        "web_search": bool(d["web_search"]) if "web_search" in d else bool(prev.get("web_search")),
    }
    emb = str(
        d.get("embedding_model", prev.get("embedding_model") or DEFAULTS["embedding_model"])
    ).strip()[:_MAX_MODEL]
    out["embedding_model"] = emb or DEFAULTS["embedding_model"]
    if "api_key" in d:
        key = str(d.get("api_key") or "").strip()
        if key and key != "••••••••":
            out["api_key"] = key[:_MAX_KEY]
        elif key == "":
            out["api_key"] = ""
    # Normalise base URL: strip trailing slash; ensure it looks like http(s)
    out["base_url"] = out["base_url"].rstrip("/")
    return out


def public_view(settings: dict) -> dict:
    """Safe for the browser: never return the raw API key."""
    s = {**DEFAULTS, **(settings or {})}
    key = s.get("api_key") or ""
    return {
        "enabled": bool(s.get("enabled")),
        "base_url": s.get("base_url") or DEFAULTS["base_url"],
        "model": s.get("model") or "",
        "embedding_model": s.get("embedding_model") or DEFAULTS["embedding_model"],
        "has_key": bool(key),
        "api_key": "••••••••" if key else "",
        "web_search": bool(s.get("web_search")),
    }


def load_settings(raw: dict | None) -> dict:
    """Settings from the DB with api_key decrypted for in-process use."""
    from . import secrets

    s = {**DEFAULTS, **(raw or {})}
    s["api_key"] = secrets.unprotect(s.get("api_key") or "")
    return s


def store_settings(settings: dict) -> dict:
    """Copy of settings with api_key encrypted for app_settings storage."""
    from . import secrets

    out = dict(settings)
    out["api_key"] = secrets.protect(out.get("api_key") or "")
    return out


def _api_root(base_url: str) -> str:
    base = (base_url or "").strip().rstrip("/")
    if not base:
        raise ValueError("Base URL is empty.")
    parsed = urlparse(base)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Base URL must be http(s)://host[:port]/v1")
    return base


def _request_json(method: str, url: str, api_key: str = "", body: dict | None = None, timeout: float = 8.0) -> Any:
    data = None
    headers = {"Accept": "application/json", "User-Agent": "StudioPortal/assistant"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 — user-configured local LLM URL
        raw = resp.read()
        if not raw:
            return None
        return json.loads(raw.decode("utf-8", errors="replace"))


def test_connection(settings: dict) -> dict:
    """Hit /models (preferred) or a tiny chat completion. Returns {ok, message, models?}."""
    s = {**DEFAULTS, **(settings or {})}
    try:
        root = _api_root(s.get("base_url") or "")
    except ValueError as e:
        return {"ok": False, "message": str(e)}

    models_url = urljoin(root + "/", "models")
    try:
        payload = _request_json("GET", models_url, api_key=s.get("api_key") or "")
        ids = []
        if isinstance(payload, dict):
            for m in payload.get("data") or []:
                mid = m.get("id") if isinstance(m, dict) else None
                if mid:
                    ids.append(str(mid))
        chosen = (s.get("model") or "").strip()
        if chosen and ids and chosen not in ids:
            return {
                "ok": True,
                "message": f"Connected — {len(ids)} model(s). “{chosen}” is not in the list; pick one from the server or keep it if the server accepts custom ids.",
                "models": ids[:40],
            }
        if chosen:
            msg = (
                f"Connected — model “{chosen}” is available."
                if (not ids or chosen in ids)
                else "Connected — server answered /models."
            )
        else:
            msg = f"Connected — {len(ids)} model(s). Set a model name to use the assistant."
            if ids:
                msg += f" e.g. {ids[0]}"
        return {"ok": True, "message": msg, "models": ids[:40]}
    except urllib.error.HTTPError as e:
        # Some servers skip /models — try a minimal chat call if a model is set
        if e.code in (404, 405) and (s.get("model") or "").strip():
            return _test_chat(root, s)
        detail = e.read().decode("utf-8", errors="replace")[:200] if e.fp else ""
        if e.code in (401, 403):
            tip = " — add the API key from the Unsloth / server UI and save, then test again."
            if s.get("api_key"):
                tip = " — the saved API key was rejected; check it and save again."
            return {"ok": False, "message": f"HTTP {e.code} (auth required){tip}"}
        return {"ok": False, "message": f"HTTP {e.code} from {models_url}" + (f": {detail}" if detail else "")}
    except TimeoutError:
        return {
            "ok": False,
            "message": f"Timed out after {8:.0f}s reaching {models_url}. Check the host is up, the port is open, and the URL includes /v1.",
        }
    except urllib.error.URLError as e:
        reason = e.reason
        if isinstance(reason, TimeoutError) or "timed out" in str(reason).lower():
            return {
                "ok": False,
                "message": f"Timed out reaching {models_url}. Check host/port/firewall, and that the URL ends with /v1.",
            }
        return {"ok": False, "message": f"Could not reach {models_url}: {reason}"}
    except Exception as e:
        return {"ok": False, "message": str(e)}


def _test_chat(root: str, s: dict) -> dict:
    chat_url = urljoin(root + "/", "chat/completions")
    body = {
        "model": s["model"],
        "messages": [{"role": "user", "content": "ping"}],
        "max_tokens": 1,
    }
    try:
        _request_json("POST", chat_url, api_key=s.get("api_key") or "", body=body, timeout=20.0)
        return {"ok": True, "message": f"Connected — chat works with model “{s['model']}”.", "models": []}
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")[:200] if e.fp else ""
        return {"ok": False, "message": f"HTTP {e.code} from chat/completions" + (f": {detail}" if detail else "")}
    except urllib.error.URLError as e:
        return {"ok": False, "message": f"Could not reach chat API: {e.reason}"}
    except Exception as e:
        return {"ok": False, "message": str(e)}
