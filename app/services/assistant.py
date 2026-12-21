"""Producer assistant: settings + connection test for OpenAI-compatible and Anthropic servers."""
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
    # Embeddings stay on one provider so the manuals index keeps the same vector space.
    # nomic-embed-text is a common local default (Ollama / LM Studio); change if your host uses another id.
    "embedding_model": "nomic-embed-text",
    "api_key": "",
    "web_search": False,
    "embedding_provider_id": "local",
    "active_chat_id": "local",
    "providers": [],
}

PRESETS = (
    {"id": "local", "name": "Local LLM", "kind": "local", "api": "openai", "base_url": "http://127.0.0.1:8888/v1"},
    {"id": "openai", "name": "OpenAI", "kind": "cloud", "api": "openai", "base_url": "https://api.openai.com/v1"},
    {"id": "anthropic", "name": "Anthropic", "kind": "cloud", "api": "anthropic", "base_url": "https://api.anthropic.com/v1"},
    {"id": "openrouter", "name": "OpenRouter", "kind": "cloud", "api": "openai", "base_url": "https://openrouter.ai/api/v1"},
    {"id": "groq", "name": "Groq", "kind": "cloud", "api": "openai", "base_url": "https://api.groq.com/openai/v1"},
)
ANTHROPIC_VERSION = "2023-06-01"
ANTHROPIC_MAX_TOKENS = 4096

_MAX_URL = 300
_MAX_MODEL = 120
_MAX_KEY = 500
_MAX_NAME = 60
_MAX_PROVIDERS = 12
_KEY_MASK_CHARS = set("•●∙*·.")


def _new_id() -> str:
    import secrets as pysecrets

    return pysecrets.token_hex(4)


def _clean_url(url: str) -> str:
    return str(url or "").strip().rstrip("/")[:_MAX_URL]


def _clean_provider(raw: dict | None, previous: dict | None = None) -> dict:
    prev = previous or {}
    d = raw or {}
    kind = str(d.get("kind", prev.get("kind") or "local")).strip().lower()
    if kind not in ("local", "cloud"):
        kind = "local"
    pid = str(d.get("id") or prev.get("id") or _new_id()).strip()[:40] or _new_id()
    name = str(d.get("name", prev.get("name") or "")).strip()[:_MAX_NAME] or ("Cloud" if kind == "cloud" else "Local LLM")
    out = {
        "id": pid,
        "name": name,
        "kind": kind,
        "api": _api_style(
            d.get("api", prev.get("api") or ""),
            d.get("base_url", prev.get("base_url") or DEFAULTS["base_url"]),
        ),
        "base_url": _clean_url(d.get("base_url", prev.get("base_url") or DEFAULTS["base_url"])),
        "model": str(d.get("model", prev.get("model") or "")).strip()[:_MAX_MODEL],
        "embedding_model": str(
            d.get("embedding_model", prev.get("embedding_model") or "")
        ).strip()[:_MAX_MODEL],
        "api_key": str(prev.get("api_key") or ""),
    }
    if "api_key" in d:
        key = str(d.get("api_key") or "").strip()
        if key and not is_key_mask(key):
            out["api_key"] = key[:_MAX_KEY]
        elif key == "":
            out["api_key"] = ""
    if is_key_mask(out.get("api_key") or ""):
        out["api_key"] = ""
    return out


def _legacy_provider(settings: dict) -> dict:
    return {
        "id": "local",
        "name": "Local LLM",
        "kind": "local",
        "api": "openai",
        "base_url": _clean_url(settings.get("base_url") or DEFAULTS["base_url"]),
        "model": str(settings.get("model") or "").strip()[:_MAX_MODEL],
        "embedding_model": str(settings.get("embedding_model") or DEFAULTS["embedding_model"]).strip()[:_MAX_MODEL],
        "api_key": str(settings.get("api_key") or ""),
    }


def normalize(raw: dict | None) -> dict:
    """Fill defaults and migrate a single-server config into a providers list."""
    s = {**DEFAULTS, **(raw or {})}
    providers_in = s.get("providers") if isinstance(s.get("providers"), list) else []
    providers = []
    seen = set()
    for item in providers_in[:_MAX_PROVIDERS]:
        if not isinstance(item, dict):
            continue
        p = _clean_provider(item)
        if p["id"] in seen:
            p["id"] = _new_id()
        seen.add(p["id"])
        providers.append(p)
    if not providers:
        providers = [_legacy_provider(s)]
    ids = {p["id"] for p in providers}
    embed_id = str(s.get("embedding_provider_id") or "").strip()
    if embed_id not in ids:
        embed_id = providers[0]["id"]
    chat_id = str(s.get("active_chat_id") or "").strip()
    if chat_id not in ids:
        chat_id = embed_id
    embed = next(p for p in providers if p["id"] == embed_id)
    chat = next(p for p in providers if p["id"] == chat_id)
    if not embed.get("embedding_model"):
        embed["embedding_model"] = str(s.get("embedding_model") or DEFAULTS["embedding_model"])
    s.update(
        {
            "enabled": bool(s.get("enabled")),
            "web_search": bool(s.get("web_search")),
            "providers": providers,
            "embedding_provider_id": embed_id,
            "active_chat_id": chat_id,
            # Flat fields stay in sync for older call sites: embeddings + the active chat model.
            "base_url": embed["base_url"],
            "embedding_model": embed.get("embedding_model") or DEFAULTS["embedding_model"],
            "api_key": embed.get("api_key") or "",
            "model": chat.get("model") or "",
        }
    )
    return s


def provider_by_id(settings: dict, provider_id: str | None) -> dict:
    s = normalize(settings)
    wanted = (provider_id or "").strip()
    for p in s["providers"]:
        if p["id"] == wanted:
            return p
    return s["providers"][0]


def embed_settings(settings: dict) -> dict:
    """URL/key/embedding model for manuals indexing and RAG queries."""
    s = normalize(settings)
    p = provider_by_id(s, s.get("embedding_provider_id"))
    out = dict(s)
    out["base_url"] = p["base_url"]
    out["api_key"] = p.get("api_key") or ""
    out["embedding_model"] = p.get("embedding_model") or s.get("embedding_model") or DEFAULTS["embedding_model"]
    return out


def chat_settings(settings: dict, provider_id: str | None = None) -> dict:
    """Chat URL/key/model from the chosen provider; embeddings stay on the embedding provider."""
    s = embed_settings(settings)
    p = provider_by_id(s, provider_id or s.get("active_chat_id"))
    s["base_url"] = p["base_url"]
    s["api_key"] = p.get("api_key") or ""
    s["model"] = p.get("model") or ""
    s["chat_provider_id"] = p["id"]
    s["chat_provider_name"] = p.get("name") or p["id"]
    s["api"] = api_style(p)
    return s


def sanitise(raw: dict | None, previous: dict | None = None) -> dict:
    """Merge UI input with previous settings. The Settings key placeholder keeps the previous key; a blank field removes it."""
    prev = normalize(previous)
    d = raw or {}
    out = dict(prev)
    if "enabled" in d:
        out["enabled"] = bool(d["enabled"])
    if "web_search" in d:
        out["web_search"] = bool(d["web_search"])
    if "embedding_provider_id" in d:
        out["embedding_provider_id"] = str(d.get("embedding_provider_id") or "").strip()
    if "active_chat_id" in d:
        out["active_chat_id"] = str(d.get("active_chat_id") or "").strip()

    prev_by_id = {p["id"]: p for p in prev["providers"]}
    if isinstance(d.get("providers"), list):
        providers = []
        seen = set()
        for item in d["providers"][:_MAX_PROVIDERS]:
            if not isinstance(item, dict):
                continue
            pid = str(item.get("id") or "").strip()
            cleaned = _clean_provider(item, prev_by_id.get(pid))
            if cleaned["id"] in seen:
                cleaned["id"] = _new_id()
            seen.add(cleaned["id"])
            providers.append(cleaned)
        if providers:
            out["providers"] = providers
    else:
        # Legacy single-server form updates the embedding provider (and chat model on that same card).
        target_id = out.get("embedding_provider_id") or prev["providers"][0]["id"]
        updated = []
        for p in out["providers"]:
            if p["id"] != target_id:
                updated.append(p)
                continue
            patch = dict(p)
            if "base_url" in d:
                patch["base_url"] = d.get("base_url")
            if "model" in d:
                patch["model"] = d.get("model")
            if "embedding_model" in d:
                patch["embedding_model"] = d.get("embedding_model")
            if "api_key" in d:
                patch["api_key"] = d.get("api_key")
            updated.append(_clean_provider(patch, p))
        out["providers"] = updated
        if "embedding_model" in d:
            # keep top-level for normalize()
            out["embedding_model"] = str(d.get("embedding_model") or "").strip()[:_MAX_MODEL]
    return normalize(out)


def is_key_mask(key: str) -> bool:
    """True for the Settings placeholder (••••••••) and similar filled masks."""
    s = (key or "").strip()
    return bool(s) and all(ch in _KEY_MASK_CHARS for ch in s)


def auth_error_message(err: urllib.error.HTTPError, api_key: str = "") -> str:
    """Short message for 401/403 from the configured LLM server."""
    detail = ""
    try:
        raw = err.read().decode("utf-8", errors="replace") if err.fp else ""
        payload = json.loads(raw) if raw else {}
        if isinstance(payload, dict):
            inner = payload.get("error")
            if isinstance(inner, dict):
                detail = str(inner.get("message") or "")
            elif inner:
                detail = str(inner)
        if not detail:
            detail = raw[:180]
    except Exception:
        detail = ""
    tip = (
        "Open Settings → Assistant, paste a current API key for that server, Save, then Test connection."
        if api_key
        else "Open Settings → Assistant, paste the API key for that server, Save, then Test connection."
    )
    extra = f" Server said: {detail}." if detail else ""
    return f"The assistant server rejected the request (HTTP {err.code}).{extra} {tip}"


def public_view(settings: dict) -> dict:
    """Safe for the browser: never return the raw API key."""
    s = normalize(settings)
    key = s.get("api_key") or ""
    providers = []
    for p in s["providers"]:
        pk = p.get("api_key") or ""
        providers.append(
            {
                "id": p["id"],
                "name": p["name"],
                "kind": p["kind"],
                "api": api_style(p),
                "base_url": p["base_url"],
                "model": p.get("model") or "",
                "embedding_model": p.get("embedding_model") or "",
                "has_key": bool(pk),
                "api_key": "••••••••" if pk else "",
            }
        )
    return {
        "enabled": bool(s.get("enabled")),
        "base_url": s.get("base_url") or DEFAULTS["base_url"],
        "model": s.get("model") or "",
        "embedding_model": s.get("embedding_model") or DEFAULTS["embedding_model"],
        "has_key": bool(key),
        "api_key": "••••••••" if key else "",
        "web_search": bool(s.get("web_search")),
        "providers": providers,
        "embedding_provider_id": s.get("embedding_provider_id"),
        "active_chat_id": s.get("active_chat_id"),
        "presets": [dict(p) for p in PRESETS],
    }


def load_settings(raw: dict | None) -> dict:
    """Settings from the DB with api_key decrypted for in-process use."""
    from . import secrets

    s = dict(raw or {})
    s["api_key"] = secrets.unprotect(s.get("api_key") or "")
    if is_key_mask(s["api_key"]):
        s["api_key"] = ""
    providers = []
    for item in s.get("providers") or []:
        if not isinstance(item, dict):
            continue
        p = dict(item)
        p["api_key"] = secrets.unprotect(p.get("api_key") or "")
        if is_key_mask(p["api_key"]):
            p["api_key"] = ""
        providers.append(p)
    if providers:
        s["providers"] = providers
        # Prefer the provider keys; a leftover top-level mask must not wipe them.
        embed_id = str(s.get("embedding_provider_id") or "")
        embed = next((p for p in providers if p.get("id") == embed_id), providers[0])
        if embed.get("api_key"):
            s["api_key"] = embed["api_key"]
    return normalize(s)


def store_settings(settings: dict) -> dict:
    """Copy of settings with api_key encrypted for app_settings storage."""
    from . import secrets

    out = normalize(settings)
    providers = []
    for p in out["providers"]:
        item = dict(p)
        item["api_key"] = secrets.protect(item.get("api_key") or "")
        providers.append(item)
    out["providers"] = providers
    embed = next((p for p in providers if p["id"] == out["embedding_provider_id"]), providers[0])
    out["api_key"] = embed.get("api_key") or ""
    return out


def _api_style(api: str, base_url: str = "") -> str:
    host = (urlparse(str(base_url or "")).hostname or "").lower()
    if host == "api.anthropic.com":
        return "anthropic"
    style = str(api or "").strip().lower()
    if style in ("openai", "anthropic"):
        return style
    return "openai"


def api_style(settings: dict | None) -> str:
    s = settings or {}
    return _api_style(s.get("api") or "", s.get("base_url") or "")


def request_headers(api_key: str = "", api: str = "openai", accept: str = "application/json") -> dict:
    headers = {"Accept": accept, "User-Agent": "StudioPortal/assistant"}
    if api == "anthropic":
        headers["anthropic-version"] = ANTHROPIC_VERSION
        if api_key:
            headers["x-api-key"] = api_key
    elif api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


def anthropic_text(payload: dict | None) -> str:
    parts = []
    for block in (payload or {}).get("content") or []:
        if isinstance(block, dict) and block.get("type") == "text":
            parts.append(str(block.get("text") or ""))
    return "".join(parts).strip()


def _api_root(base_url: str) -> str:
    base = (base_url or "").strip().rstrip("/")
    if not base:
        raise ValueError("Base URL is empty.")
    parsed = urlparse(base)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Base URL must be http(s)://host[:port]/v1")
    return base


def _request_json(
    method: str,
    url: str,
    api_key: str = "",
    body: dict | None = None,
    timeout: float = 8.0,
    api: str = "openai",
) -> Any:
    data = None
    headers = request_headers(api_key, api)
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 — user-configured local LLM URL
        raw = resp.read()
        if not raw:
            return None
        return json.loads(raw.decode("utf-8", errors="replace"))


def _models_url(settings: dict) -> str:
    root = _api_root(settings.get("base_url") or "")
    url = urljoin(root + "/", "models")
    if api_style(settings) == "anthropic":
        url += "?limit=100"
    return url


def fetch_model_ids(settings: dict) -> list[str]:
    """Model ids from the provider's /models list. Raises on HTTP/network errors."""
    payload = _request_json(
        "GET",
        _models_url(settings),
        api_key=settings.get("api_key") or "",
        api=api_style(settings),
    )
    ids = []
    if isinstance(payload, dict):
        for m in payload.get("data") or []:
            mid = m.get("id") if isinstance(m, dict) else None
            if mid:
                ids.append(str(mid))
    return ids


def list_models(settings: dict) -> dict:
    """Models the chat picker can offer for this provider. Keys stay on the server."""
    raw = settings or {}
    if raw.get("chat_provider_id") and raw.get("base_url"):
        s = dict(raw)
    else:
        s = normalize(raw)
    try:
        _api_root(s.get("base_url") or "")
    except ValueError as e:
        return {"ok": False, "message": str(e), "models": []}
    chosen = (s.get("model") or "").strip()
    try:
        ids = fetch_model_ids(s)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return {"ok": False, "message": auth_error_message(e, s.get("api_key") or ""), "models": [chosen] if chosen else []}
        return {
            "ok": False,
            "message": f"Could not list models (HTTP {e.code}).",
            "models": [chosen] if chosen else [],
        }
    except Exception:
        return {
            "ok": False,
            "message": "Could not list models from this server.",
            "models": [chosen] if chosen else [],
        }
    if chosen and chosen not in ids:
        ids = [chosen, *ids]
    # Chat picker: hide embedding models unless that is the saved choice.
    chat_ids = [m for m in ids if m == chosen or "embed" not in m.lower()]
    return {"ok": True, "models": chat_ids[:200], "current": chosen}


def select_chat(settings: dict, provider_id: str, model: str | None = None) -> dict:
    """Switch the active chat server and optionally set that server's model."""
    s = normalize(settings)
    pid = (provider_id or "").strip()
    match = next((p for p in s["providers"] if p["id"] == pid), None)
    if not match:
        raise LookupError("Chat server not found.")
    if model is not None:
        chosen = str(model or "").strip()[:_MAX_MODEL]
        if not chosen:
            raise ValueError("Choose a model.")
        match["model"] = chosen
    s["active_chat_id"] = pid
    return normalize(s)


def test_connection(settings: dict) -> dict:
    """Hit /models (preferred) or a tiny chat completion. Returns {ok, message, models?}."""
    raw = settings or {}
    # chat_settings() already picked the provider URL/key; normalize() would reset them to embeddings.
    if raw.get("chat_provider_id") and raw.get("base_url"):
        s = dict(raw)
    else:
        s = normalize(raw)
    try:
        root = _api_root(s.get("base_url") or "")
    except ValueError as e:
        return {"ok": False, "message": str(e)}
    models_url = _models_url(s)

    try:
        ids = fetch_model_ids(s)
        chosen = (s.get("model") or "").strip()
        if chosen and ids and chosen not in ids:
            return {
                "ok": True,
                "message": f"Connected — {len(ids)} model(s). “{chosen}” is not in the list; pick one from the server or keep it if the server accepts custom ids.",
                "models": ids[:80],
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
        return {"ok": True, "message": msg, "models": ids[:80]}
    except urllib.error.HTTPError as e:
        # Some servers skip /models — try a minimal chat call if a model is set
        if e.code in (404, 405) and (s.get("model") or "").strip():
            return _test_chat(root, s)
        detail = e.read().decode("utf-8", errors="replace")[:200] if e.fp else ""
        if e.code in (401, 403):
            tip = " — paste the API key for this server, Save, then test again."
            if s.get("api_key"):
                tip = " — the saved API key was rejected. Paste a current key and save again."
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
    style = api_style(s)
    if style == "anthropic":
        chat_url = urljoin(root + "/", "messages")
        body = {
            "model": s["model"],
            "max_tokens": 1,
            "messages": [{"role": "user", "content": "ping"}],
        }
    else:
        chat_url = urljoin(root + "/", "chat/completions")
        body = {
            "model": s["model"],
            "messages": [{"role": "user", "content": "ping"}],
            "max_tokens": 1,
        }
    try:
        _request_json("POST", chat_url, api_key=s.get("api_key") or "", body=body, timeout=20.0, api=style)
        return {"ok": True, "message": f"Connected — chat works with model “{s['model']}”.", "models": []}
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")[:200] if e.fp else ""
        where = "messages" if style == "anthropic" else "chat/completions"
        return {"ok": False, "message": f"HTTP {e.code} from {where}" + (f": {detail}" if detail else "")}
    except urllib.error.URLError as e:
        return {"ok": False, "message": f"Could not reach chat API: {e.reason}"}
    except Exception as e:
        return {"ok": False, "message": str(e)}
