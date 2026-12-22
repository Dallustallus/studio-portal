"""Plug-in manuals: PDF extract → chunks → embeddings → ask-with-citations.

Optional dependency: pypdf (see requirements-assistant.txt). Embeddings use the
OpenAI-compatible embeddings server; chat uses the selected server (OpenAI-style
or native Anthropic Messages API).
"""
from __future__ import annotations

import json
import logging
import math
import re
import threading
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from flask import current_app

from ..db import get_db, get_setting, one, rows
from . import assistant as asst

log = logging.getLogger(__name__)

CHUNK_CHARS = 1100
CHUNK_OVERLAP = 150
TOP_K = 6
MAX_PDF_BYTES = 80 * 1024 * 1024
_RAG_STOP = {
    "the", "and", "for", "with", "from", "that", "this", "have", "has", "had", "which",
    "what", "who", "whom", "whose", "where", "when", "how", "can", "could", "would",
    "should", "does", "did", "doing", "into", "onto", "about", "than", "then", "them",
    "they", "their", "there", "been", "being", "are", "was", "were", "will", "just",
    "also", "using", "use", "used", "make", "made", "need", "want", "like", "difference",
    "between", "configure", "configured",
}


def manuals_dir() -> Path:
    d = Path(current_app.config["UPLOAD_DIR"]) / "manuals"
    d.mkdir(parents=True, exist_ok=True)
    return d


def list_manuals(plugin_id: int) -> list[dict]:
    return [
        _public(m)
        for m in rows(
            "SELECT * FROM plugin_manuals WHERE plugin_id = ? ORDER BY id",
            (plugin_id,),
        )
    ]


def _public(m: dict) -> dict:
    return {
        "id": m["id"],
        "original_name": m["original_name"],
        "pages": m["pages"],
        "chunk_count": m["chunk_count"],
        "index_done": int(m.get("index_done") or 0),
        "status": m["status"],
        "error": m["error"] or "",
        "created_at": m["created_at"],
    }


def pypdf_available() -> bool:
    try:
        import pypdf  # noqa: F401

        return True
    except ImportError:
        return False


def save_upload(plugin_id: int, file_storage) -> dict:
    """Store a PDF and queue indexing. Returns the manual public dict."""
    if not one("SELECT id FROM plugins WHERE id = ?", (plugin_id,)):
        raise ValueError("Plug-in not found.")
    name = (file_storage.filename or "manual.pdf").strip()
    if not name.lower().endswith(".pdf"):
        raise ValueError("Only PDF manuals are supported.")
    data = file_storage.read(MAX_PDF_BYTES + 1)
    if len(data) > MAX_PDF_BYTES:
        raise ValueError("PDF is too large (max 80 MB).")
    if not data:
        raise ValueError("Empty file.")
    if not pypdf_available():
        raise ValueError(
            "PDF support isn’t installed. Run: pip install -r requirements-assistant.txt"
        )

    stored = f"{uuid.uuid4().hex}.pdf"
    path = manuals_dir() / stored
    path.write_bytes(data)

    db = get_db()
    cur = db.execute(
        "INSERT INTO plugin_manuals (plugin_id, filename, original_name, status) VALUES (?, ?, ?, 'pending')",
        (plugin_id, stored, name[:200]),
    )
    mid = cur.lastrowid
    db.commit()
    schedule_index(current_app._get_current_object(), mid)
    return _public(one("SELECT * FROM plugin_manuals WHERE id = ?", (mid,)))


def schedule_index(app, manual_id: int) -> None:
    def run():
        with app.app_context():
            try:
                index_manual(manual_id)
            except Exception as e:
                log.exception("manual index failed id=%s", manual_id)
                db = get_db()
                db.execute(
                    "UPDATE plugin_manuals SET status='error', error=? WHERE id=?",
                    (str(e)[:500], manual_id),
                )
                db.commit()

    threading.Thread(target=run, name=f"manual-index-{manual_id}", daemon=True).start()


def _set_index_progress(
    table: str, manual_id: int, *, pages: int = 0, chunk_count: int = 0, index_done: int = 0
) -> None:
    """Commit live RAG progress so the UI can poll (plugin_manuals / studio_manuals)."""
    if table not in ("plugin_manuals", "studio_manuals"):
        raise ValueError("Unknown manuals table.")
    db = get_db()
    db.execute(
        f"UPDATE {table} SET pages=?, chunk_count=?, index_done=?, status='pending', error='' WHERE id=?",
        (pages, chunk_count, index_done, manual_id),
    )
    db.commit()


def index_manual(manual_id: int) -> None:
    m = one("SELECT * FROM plugin_manuals WHERE id = ?", (manual_id,))
    if not m:
        return
    settings = asst.embed_settings(asst.load_settings(get_setting("assistant", asst.DEFAULTS)))
    if not (settings.get("embedding_model") or "").strip():
        raise ValueError("Set an embedding model in Settings → Assistant.")
    if not (settings.get("base_url") or "").strip():
        raise ValueError("Set the assistant base URL in Settings → Assistant.")

    path = manuals_dir() / m["filename"]
    if not path.is_file():
        raise ValueError("Manual file missing on disk.")

    _set_index_progress("plugin_manuals", manual_id, pages=0, chunk_count=0, index_done=0)
    pages = _extract_pages(path)
    chunks = _chunk_pages(pages)
    if not chunks:
        raise ValueError("No extractable text in that PDF (it may be scanned images only).")

    _set_index_progress(
        "plugin_manuals", manual_id, pages=len(pages), chunk_count=len(chunks), index_done=0
    )

    def on_prog(done: int, total: int) -> None:
        _set_index_progress(
            "plugin_manuals", manual_id, pages=len(pages), chunk_count=total, index_done=done
        )

    embeddings = _embed_texts(settings, [c["text"] for c in chunks], on_progress=on_prog)

    db = get_db()
    db.execute("DELETE FROM manual_chunks WHERE manual_id = ?", (manual_id,))
    for i, (ch, emb) in enumerate(zip(chunks, embeddings)):
        db.execute(
            "INSERT INTO manual_chunks (manual_id, plugin_id, page, ord, text, embedding) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (manual_id, m["plugin_id"], ch["page"], i, ch["text"], json.dumps(emb)),
        )
    db.execute(
        "UPDATE plugin_manuals SET status='ready', error='', pages=?, chunk_count=?, index_done=? WHERE id=?",
        (len(pages), len(chunks), len(chunks), manual_id),
    )
    db.commit()


def delete_manual(manual_id: int) -> dict:
    from . import activity, trash

    m = one("SELECT * FROM plugin_manuals WHERE id = ?", (manual_id,))
    if not m:
        raise LookupError("Manual not found.")
    db = get_db()
    u = trash.stash(
        db,
        "manual",
        m["original_name"] or "Manual",
        [
            ("plugin_manuals", "id = ?", (manual_id,)),
            ("manual_chunks", "manual_id = ?", (manual_id,)),
        ],
        [("manuals", m["filename"])],
    )
    db.execute("DELETE FROM plugin_manuals WHERE id = ?", (manual_id,))
    activity.log(
        "plugin",
        "Removed plug-in manual",
        m["original_name"],
        url=f"/plugins/?open={m['plugin_id']}",
    )
    db.commit()
    return {"ok": True, "undo": u}


def ask_plugin(plugin_id: int, question: str) -> dict:
    """Answer from this plug-in's manuals only. Returns answer + citations."""
    q = (question or "").strip()
    if not q:
        raise ValueError("Ask a question.")
    if len(q) > 2000:
        raise ValueError("Question is too long.")

    plug = one("SELECT id, name, vendor FROM plugins WHERE id = ?", (plugin_id,))
    if not plug:
        raise LookupError("Plug-in not found.")

    saved = asst.load_settings(get_setting("assistant", asst.DEFAULTS))
    if not saved.get("enabled"):
        raise ValueError("Enable the assistant in Settings → Assistant first.")
    settings = asst.chat_settings(saved)
    embed = asst.embed_settings(saved)
    if not (settings.get("model") or "").strip():
        raise ValueError("Choose a chat model in Settings → Assistant.")
    if not (embed.get("embedding_model") or "").strip():
        raise ValueError("Choose an embedding model in Settings → Assistant.")

    manuals = rows("SELECT * FROM plugin_manuals WHERE plugin_id = ?", (plugin_id,))
    if not manuals:
        raise ValueError("Attach a PDF manual to this plug-in first.")
    pending = [m for m in manuals if m["status"] == "pending"]
    ready = [m for m in manuals if m["status"] == "ready"]
    if not ready and pending:
        raise ValueError("Manuals are still indexing — try again in a moment.")
    if not ready:
        errs = "; ".join(m["error"] for m in manuals if m["error"]) or "indexing failed"
        raise ValueError(f"No ready manuals ({errs}).")

    chunks = rows(
        "SELECT c.*, m.original_name AS manual_name FROM manual_chunks c "
        "JOIN plugin_manuals m ON m.id = c.manual_id "
        "WHERE c.plugin_id = ? AND m.status = 'ready'",
        (plugin_id,),
    )
    if not chunks:
        raise ValueError("Manuals have no searchable text yet.")

    q_emb = _embed_texts(embed, [q])[0]
    top = rank_chunks(q, q_emb, chunks, limit=TOP_K, floor=0.05)
    if not top:
        return {
            "answer": (
                f"I couldn’t find anything relevant in the manuals for “{plug['name']}”. "
                "The question may be outside what those PDFs cover."
            ),
            "citations": [],
            "unsourced": True,
        }

    context_blocks = []
    citations = []
    for i, ch in enumerate(top, 1):
        label = ch["manual_name"] or "manual"
        context_blocks.append(f"[{i}] {label}, page {ch['page']}:\n{ch['text']}")
        citations.append(
            {
                "n": i,
                "manual": label,
                "page": ch["page"],
                "excerpt": (ch["text"][:220] + ("…" if len(ch["text"]) > 220 else "")),
            }
        )

    system = (
        f"You are a studio assistant helping with the plug-in “{plug['name']}"
        + (f"” by {plug['vendor']}" if plug.get("vendor") else "”")
        + ". Answer ONLY using the numbered manual excerpts below. "
        "Cite sources as [n] matching the excerpt numbers. "
        "If the excerpts do not contain enough information, say so clearly and do not invent settings or features."
    )
    user = "Manual excerpts:\n\n" + "\n\n".join(context_blocks) + f"\n\nQuestion: {q}"
    answer = _chat(settings, system, user)
    unsourced = not bool(re.search(r"\[\d+\]", answer or ""))
    return {"answer": answer, "citations": citations, "unsourced": unsourced}


# ------------------------------------------------------------------ PDF / chunk
def _extract_pages(path: Path) -> list[tuple[int, str]]:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    out = []
    for i, page in enumerate(reader.pages, 1):
        try:
            text = page.extract_text() or ""
        except Exception:
            text = ""
        text = _norm_ws(text)
        if text:
            out.append((i, text))
    return out


def _chunk_pages(pages: list[tuple[int, str]]) -> list[dict]:
    chunks = []
    for page, text in pages:
        if len(text) <= CHUNK_CHARS:
            chunks.append({"page": page, "text": text})
            continue
        start = 0
        while start < len(text):
            end = min(len(text), start + CHUNK_CHARS)
            piece = text[start:end].strip()
            if piece:
                chunks.append({"page": page, "text": piece})
            if end >= len(text):
                break
            start = max(end - CHUNK_OVERLAP, start + 1)
    return chunks


def _norm_ws(s: str) -> str:
    return re.sub(r"[ \t]+", " ", re.sub(r"\n{3,}", "\n\n", s or "")).strip()


# ------------------------------------------------------------------ embeddings / chat
def _embed_texts(
    settings: dict,
    texts: list[str],
    on_progress=None,
) -> list[list[float]]:
    root = asst._api_root(settings.get("base_url") or "")
    url = urljoin(root + "/", "embeddings")
    # Batch in small groups to avoid huge payloads
    out: list[list[float]] = []
    batch = 16
    total = len(texts)
    for i in range(0, total, batch):
        part = texts[i : i + batch]
        try:
            payload = asst._request_json(
                "POST",
                url,
                api_key=settings.get("api_key") or "",
                body={"model": settings["embedding_model"], "input": part},
                timeout=120.0,
            )
        except Exception as e:
            import urllib.error

            if isinstance(e, urllib.error.HTTPError) and e.code in (401, 403):
                raise ValueError(asst.auth_error_message(e, settings.get("api_key") or "")) from e
            raise
        if not isinstance(payload, dict):
            raise ValueError("Embeddings API returned an unexpected response.")
        data = payload.get("data") or []
        # OpenAI-style: list of {embedding, index}
        by_idx = {}
        for item in data:
            if isinstance(item, dict) and "embedding" in item:
                by_idx[int(item.get("index", len(by_idx)))] = item["embedding"]
        if len(by_idx) != len(part):
            raise ValueError(
                f"Embeddings API returned {len(by_idx)} vectors for {len(part)} inputs. "
                "Check the embedding model id in Settings."
            )
        for j in range(len(part)):
            emb = by_idx[j]
            if not isinstance(emb, list) or not emb:
                raise ValueError("Empty embedding vector.")
            out.append([float(x) for x in emb])
        if on_progress:
            on_progress(len(out), total)
    return out


def _chat_messages(system: str, user: str, history: list[dict] | None = None) -> list[dict]:
    return [
        {"role": "system", "content": system},
        *(history or []),
        {"role": "user", "content": user},
    ]


def _anthropic_body(
    settings: dict,
    system: str,
    user: str,
    stream: bool = False,
    history: list[dict] | None = None,
) -> dict:
    body = {
        "model": settings["model"],
        "max_tokens": asst.ANTHROPIC_MAX_TOKENS,
        "system": system,
        "messages": [*(history or []), {"role": "user", "content": user}],
    }
    if stream:
        body["stream"] = True
    return body


def _chat(settings: dict, system: str, user: str, history: list[dict] | None = None) -> str:
    root = asst._api_root(settings.get("base_url") or "")
    style = asst.api_style(settings)
    try:
        if style == "anthropic":
            payload = asst._request_json(
                "POST",
                urljoin(root + "/", "messages"),
                api_key=settings.get("api_key") or "",
                body=_anthropic_body(settings, system, user, history=history),
                timeout=120.0,
                api=style,
            )
            text = asst.anthropic_text(payload if isinstance(payload, dict) else None)
            if not text:
                raise ValueError("Chat API returned an unexpected response.")
            return text
        payload = asst._request_json(
            "POST",
            urljoin(root + "/", "chat/completions"),
            api_key=settings.get("api_key") or "",
            body={
                "model": settings["model"],
                "messages": _chat_messages(system, user, history),
                "temperature": 0.2,
            },
            timeout=120.0,
            api=style,
        )
    except Exception as e:
        import urllib.error

        if isinstance(e, urllib.error.HTTPError) and e.code in (401, 403):
            raise ValueError(asst.auth_error_message(e, settings.get("api_key") or "")) from e
        raise
    try:
        return (payload["choices"][0]["message"]["content"] or "").strip()
    except (TypeError, KeyError, IndexError) as e:
        raise ValueError("Chat API returned an unexpected response.") from e


def _stream_delta(payload: dict, style: str) -> str:
    if style == "anthropic":
        if payload.get("type") == "error":
            err = payload.get("error")
            detail = err.get("message") if isinstance(err, dict) else err
            raise ValueError(str(detail or "Chat API returned an error."))
        if payload.get("type") == "content_block_delta":
            delta = payload.get("delta") or {}
            if delta.get("type") == "text_delta":
                return str(delta.get("text") or "")
        if payload.get("type") == "content_block_start":
            block = payload.get("content_block") or {}
            if block.get("type") == "text":
                return str(block.get("text") or "")
        return ""
    choices = payload.get("choices") or []
    if not choices:
        return ""
    delta = (choices[0].get("delta") or {}).get("content")
    if delta:
        return str(delta)
    # Some servers ignore stream=true and return a full message once
    return str((choices[0].get("message") or {}).get("content") or "")


def _chat_stream(settings: dict, system: str, user: str, history: list[dict] | None = None):
    """Yield content deltas from OpenAI-compatible or Anthropic streaming chat."""
    import urllib.request

    root = asst._api_root(settings.get("base_url") or "")
    style = asst.api_style(settings)
    if style == "anthropic":
        url = urljoin(root + "/", "messages")
        body = _anthropic_body(settings, system, user, stream=True, history=history)
    else:
        url = urljoin(root + "/", "chat/completions")
        body = {
            "model": settings["model"],
            "messages": _chat_messages(system, user, history),
            "temperature": 0.2,
            "stream": True,
        }
    headers = asst.request_headers(settings.get("api_key") or "", style, accept="text/event-stream")
    headers["Content-Type"] = "application/json"
    req = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST"
    )
    yielded = False
    try:
        with urllib.request.urlopen(req, timeout=180.0) as resp:  # noqa: S310 — user-configured LLM URL
            for raw in resp:
                line = raw.decode("utf-8", errors="replace").strip()
                if not line or line.startswith("event:"):
                    continue
                if line.startswith("data:"):
                    line = line[5:].strip()
                if line == "[DONE]":
                    break
                try:
                    payload = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(payload, dict):
                    continue
                delta = _stream_delta(payload, style)
                if delta:
                    yielded = True
                    yield delta
        if not yielded:
            text = _chat(settings, system, user, history)
            if text:
                yield text
    except ValueError:
        raise
    except Exception as e:
        # Stream unsupported / broken mid-protocol — one-shot reply. Auth errors still raise.
        import urllib.error

        if isinstance(e, urllib.error.HTTPError) and e.code in (401, 403):
            raise ValueError(asst.auth_error_message(e, settings.get("api_key") or "")) from e
        text = _chat(settings, system, user, history)
        if text:
            yield text


def _compact(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def rag_tokens(question: str) -> list[str]:
    found = re.findall(r"[A-Za-z0-9][A-Za-z0-9+./-]{1,}", question or "")
    out = []
    for tok in found:
        low = tok.lower()
        if low in _RAG_STOP:
            continue
        if len(low) < 3 and low not in {"eq"}:
            continue
        if low not in out:
            out.append(low)
    return out[:16]


def _label_match(tok: str, labels: tuple[str, ...]) -> bool:
    compact = _compact(tok)
    for lab in labels:
        if not lab:
            continue
        if tok in lab.lower() or (len(compact) >= 4 and compact in _compact(lab)):
            return True
    return False


def _text_compacts(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    found = set(words)
    for left, right in zip(words, words[1:]):
        found.add(left + right)
    return found


def _token_forms(tok: str) -> set[str]:
    compact = _compact(tok)
    forms = {tok.lower(), compact}
    if compact in {"deess", "deesser"}:
        forms.update({"deess", "deesser", "de-esser", "de-ess"})
    return {form for form in forms if form}


def _token_in_text(tok: str, text: str) -> bool:
    blob = (text or "").lower()
    compacts = _text_compacts(blob)
    for form in _token_forms(tok):
        if re.search(r"\b" + re.escape(form) + r"\b", blob):
            return True
        compact = _compact(form)
        if len(compact) >= 5 and compact in compacts:
            return True
    return False


def content_tokens(question: str, *labels: str) -> list[str]:
    labs = tuple(part for part in labels if part)
    return [tok for tok in rag_tokens(question) if not _label_match(tok, labs)]


def lexical_score(question: str, text: str, *labels: str) -> float:
    """Boost chunks that share distinctive words or phrases with the question."""
    blob = (text or "").lower()
    tokens = content_tokens(question, *labels)
    score = 0.0
    found = 0
    for tok in tokens:
        if _token_in_text(tok, blob):
            score += 1.2 if len(_compact(tok)) >= 5 else 0.5
            found += 1
    for i in range(len(tokens) - 1):
        phrase = f"{tokens[i]} {tokens[i + 1]}"
        hyphen = f"{tokens[i]}-{tokens[i + 1]}"
        if phrase in blob or hyphen in blob:
            score += 1.5
    if "subject index" in blob:
        score *= 0.15
    return score


def lexical_coverage(question: str, text: str, *labels: str) -> float:
    tokens = content_tokens(question, *labels)
    if not tokens:
        return 0.0
    found = sum(1 for tok in tokens if _token_in_text(tok, text or ""))
    coverage = found / len(tokens)
    if "subject index" in (text or "").lower():
        coverage *= 0.15
    return coverage


def phrase_hits(question: str, text: str, *labels: str) -> int:
    tokens = content_tokens(question, *labels)
    blob = (text or "").lower()
    compacts = _text_compacts(text or "")
    hits = 0
    for left, right in zip(tokens, tokens[1:]):
        joined = _compact(left) + _compact(right)
        if f"{left} {right}" in blob or f"{left}-{right}" in blob or (len(joined) >= 6 and joined in compacts):
            hits += 1
    return hits


def rank_chunks(
    question: str,
    q_emb: list[float],
    chunks: list[dict],
    *,
    prefer_ids: set[int] | None = None,
    limit: int = 8,
    floor: float = 0.08,
) -> list[dict]:
    """Hybrid rank: embedding similarity plus distinctive word overlap."""
    prefer = prefer_ids or set()
    qlow = (question or "").lower()
    mentioned = {
        (ch.get("plugin_name") or "").strip().lower()
        for ch in chunks
        if (ch.get("plugin_name") or "").strip() and (ch.get("plugin_name") or "").strip().lower() in qlow
    }
    scored = []
    for ch in chunks:
        try:
            emb = json.loads(ch.get("embedding") or "[]")
        except json.JSONDecodeError:
            emb = []
        cosine = _cosine(q_emb, emb) if emb else 0.0
        labels = (
            ch.get("manual_name") or "",
            ch.get("plugin_name") or "",
            ch.get("plugin_vendor") or "",
        )
        text = ch.get("text") or ""
        lex = lexical_score(question, text, *labels)
        coverage = lexical_coverage(question, text, *labels)
        phrases = phrase_hits(question, text, *labels)
        boost = 0.06 if prefer and ch.get("plugin_id") in prefer else 0.0
        pname = (ch.get("plugin_name") or "").strip().lower()
        if pname and pname in qlow:
            boost += 0.04
        title = " ".join(ln.strip() for ln in text.splitlines() if ln.strip())[:180]
        if any(_token_in_text(tok, title) for tok in content_tokens(question, *labels)):
            boost += 0.18
        fused = cosine + boost + 0.02 * lex + 0.06 * coverage + 0.16 * phrases
        if mentioned:
            if (ch.get("plugin_name") or "").strip().lower() in mentioned:
                fused += 0.15
            else:
                fused -= 0.25
        if content_tokens(question, *labels) and coverage <= 0:
            fused -= 0.20
        scored.append((fused, cosine, coverage, ch))
    scored.sort(key=lambda item: item[0], reverse=True)
    top = []
    for _fused, cosine, coverage, ch in scored:
        if cosine > floor or coverage >= 0.5:
            top.append(ch)
        if len(top) >= limit:
            break
    return top


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = 0.0
    na = 0.0
    nb = 0.0
    for x, y in zip(a, b):
        dot += x * y
        na += x * x
        nb += y * y
    if na <= 0 or nb <= 0:
        return 0.0
    return dot / (math.sqrt(na) * math.sqrt(nb))


def plugin_files_for_trash(plugin_id: int) -> list[tuple[str, str]]:
    return [
        ("manuals", r["filename"])
        for r in rows("SELECT filename FROM plugin_manuals WHERE plugin_id = ?", (plugin_id,))
    ]
