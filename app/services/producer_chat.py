"""Global producer chat: catalogue + optional track context + manuals RAG."""
from __future__ import annotations

import json
import re

from ..db import get_setting, one, rows
from . import assistant as asst
from . import manuals as man


_SYSTEM = (
    "You are a home-studio producer assistant for Cubase and a large plug-in catalogue. "
    "Use numbered manual excerpts only when they actually answer the question, and cite them as [n]. "
    "Do not cite a Cubase or plug-in manual for mix diagnosis, loudness, stereo width, or spectral balance. "
    "When Open track context includes Bounce analysis, interpret those numbers: "
    "LUFS and sample peak are measured; stereo width, low/mid/high %, BPM and key are estimates from Analyse bounce. "
    "Say whether the named audio version looks like a mixdown or a master from its label and the track stage. "
    "A quiet mixdown with headroom is not a failed master. Rank what looks unusual and say what to check by ear. "
    "Typical ranges (general advice, not a spec): streaming masters often sit near -14 LUFS; "
    "premasters are often quieter; stereo width near 0% is unusually narrow; "
    "a tiny high-band share can mean a dark or bass-heavy bounce. "
    "You may also use the catalogue and track context. "
    "If advice is not backed by a manual excerpt or the bounce numbers, say so clearly (e.g. “general advice”). "
    "Do not invent plug-in features, serial numbers, measurements, or URLs that are not in the context. "
    "You cannot hear the audio."
)


def _prepare(question: str, track_id: int | None) -> dict:
    q = (question or "").strip()
    if not q:
        raise ValueError("Ask a question.")
    if len(q) > 2000:
        raise ValueError("Question is too long.")

    settings = asst.load_settings(get_setting("assistant", asst.DEFAULTS))
    if not settings.get("enabled"):
        raise ValueError("Enable the assistant in Settings → Assistant first.")
    if not (settings.get("model") or "").strip():
        raise ValueError("Choose a chat model in Settings → Assistant.")

    track_ctx = _track_context(track_id) if track_id else None
    catalogue_ctx = _catalogue_context(q, track_id)
    skip_manuals = _bounce_question(q, track_ctx)
    if skip_manuals:
        manual_excerpts, citations = [], []
    else:
        manual_excerpts, citations = _manual_excerpts(settings, q)

    web_excerpts: list[str] = []
    web_hits: list[dict] = []
    if settings.get("web_search"):
        from . import websearch

        try:
            web_hits = websearch.gather(q) or []
        except Exception:
            web_hits = []
        start = len(citations)
        for i, hit in enumerate(web_hits, start + 1):
            text = hit.get("excerpt") or hit.get("snippet") or ""
            web_excerpts.append(
                f"[{i}] Web — {hit.get('title') or 'page'} ({hit.get('url') or ''}):\n{text}"
            )
            citations.append(
                {
                    "n": i,
                    "plugin": "Web",
                    "manual": hit.get("title") or "Web page",
                    "page": "",
                    "url": hit.get("url") or "",
                    "excerpt": text[:220],
                }
            )

    system = _SYSTEM
    if settings.get("web_search"):
        system += (
            " Web results may be included; treat them as optional background, cite [n], "
            "and prefer manuals and bounce numbers when they conflict."
        )
    else:
        system += " You cannot browse the internet."

    parts = []
    if track_ctx:
        parts.append("Open track context:\n" + track_ctx)
    if catalogue_ctx:
        parts.append("Catalogue context:\n" + catalogue_ctx)
    if manual_excerpts:
        parts.append("Manual excerpts:\n\n" + "\n\n".join(manual_excerpts))
    elif skip_manuals:
        parts.append(
            "Manual excerpts: (skipped — this question is about the bounce / mix numbers, "
            "not a Cubase or plug-in how-to)."
        )
    else:
        parts.append(
            "Manual excerpts: (none retrieved — answer from catalogue/track context and general "
            "production knowledge, and mark unsourced advice)."
        )
    if web_excerpts:
        parts.append("Web results:\n\n" + "\n\n".join(web_excerpts))
    elif settings.get("web_search"):
        parts.append("Web results: (none retrieved).")
    parts.append("Question: " + q)
    sources = list(manual_excerpts) + web_excerpts
    return {
        "settings": settings,
        "system": system,
        "user": "\n\n".join(parts),
        "citations": citations,
        "excerpts": sources,
        "track": track_ctx is not None,
        "had_manuals": bool(manual_excerpts),
        "had_web": bool(web_hits),
    }


def _unsourced(answer: str, excerpts: list) -> bool:
    return not bool(re.search(r"\[\d+\]", answer or "")) if excerpts else True


def chat(question: str, track_id: int | None = None) -> dict:
    prep = _prepare(question, track_id)
    answer = man._chat(prep["settings"], prep["system"], prep["user"])
    return {
        "answer": answer,
        "citations": prep["citations"],
        "unsourced": _unsourced(answer, prep["excerpts"]),
        "track": prep["track"],
        "had_manuals": prep["had_manuals"],
        "had_web": prep.get("had_web"),
    }


def chat_stream(question: str, track_id: int | None = None):
    """Yield SSE-ready dicts: meta, then deltas, then done."""
    prep = _prepare(question, track_id)
    yield {
        "citations": prep["citations"],
        "track": prep["track"],
        "had_manuals": prep["had_manuals"],
        "had_web": prep.get("had_web"),
    }
    chunks: list[str] = []
    for delta in man._chat_stream(prep["settings"], prep["system"], prep["user"]):
        if not delta:
            continue
        chunks.append(delta)
        yield {"delta": delta}
    answer = "".join(chunks).strip()
    yield {
        "done": True,
        "answer": answer,
        "citations": prep["citations"],
        "unsourced": _unsourced(answer, prep["excerpts"]),
        "track": prep["track"],
        "had_manuals": prep["had_manuals"],
        "had_web": prep.get("had_web"),
    }


def _bounce_question(question: str, track_ctx: str | None) -> bool:
    """Mix/bounce diagnosis should not pull Cubase manual chunks."""
    if not track_ctx or "Bounce analysis:" not in track_ctx:
        return False
    q = (question or "").lower()
    if re.search(r"\b(cubase|manual|how (do|to)|plug-?in)\b", q):
        return False
    return bool(
        re.search(
            r"\b(analys|lufs|loud|peak|width|spectral|wrong|master|mix|bounce|headroom|stereo)\b",
            q,
        )
    )


def _track_context(track_id: int) -> str | None:
    t = one(
        "SELECT t.id, t.title, t.artist, t.bpm, t.musical_key, t.notes, t.cubase_path, "
        "p.name AS project, s.name AS stage "
        "FROM tracks t "
        "LEFT JOIN projects p ON p.id = t.project_id "
        "LEFT JOIN stages s ON s.id = t.stage_id "
        "WHERE t.id = ?",
        (track_id,),
    )
    if not t:
        return None
    lines = [
        f"Track: {t['title']}" + (f" — {t['artist']}" if t.get("artist") else ""),
        f"Project: {t['project'] or '—'}",
        f"Stage: {t['stage'] or '—'}",
    ]
    if t.get("bpm"):
        lines.append(f"BPM: {t['bpm']}")
    if t.get("musical_key"):
        lines.append(f"Key: {t['musical_key']}")
    if t.get("cubase_path"):
        lines.append(f"Cubase: {t['cubase_path']}")

    bounce = one(
        "SELECT label, lufs, peak_db, stereo_width, spectral_json, est_bpm, est_key, "
        "bounce_status, bounce_analysed_at "
        "FROM track_audio WHERE track_id = ? AND bounce_status = 'ready' "
        "ORDER BY id DESC LIMIT 1",
        (track_id,),
    )
    if not bounce:
        # Still useful: latest version loudness even without Analyse bounce
        bounce = one(
            "SELECT label, lufs, peak_db, stereo_width, spectral_json, est_bpm, est_key, "
            "bounce_status, bounce_analysed_at "
            "FROM track_audio WHERE track_id = ? ORDER BY id DESC LIMIT 1",
            (track_id,),
        )
    if bounce:
        bits = [f"Audio version: {bounce['label'] or 'untitled'}"]
        if bounce.get("lufs") is not None:
            bits.append(f"loudness {bounce['lufs']:.1f} LUFS")
        if bounce.get("peak_db") is not None:
            bits.append(f"sample peak {bounce['peak_db']:.1f} dBFS")
        if bounce.get("bounce_status") == "ready":
            if bounce.get("stereo_width") is not None:
                bits.append(f"stereo width {float(bounce['stereo_width']) * 100:.0f}%")
            sp_raw = (bounce.get("spectral_json") or "").strip()
            if sp_raw:
                try:
                    sp = json.loads(sp_raw)
                    bits.append(
                        f"spectral balance low/mid/high "
                        f"{sp.get('low', 0):.0f}/{sp.get('mid', 0):.0f}/{sp.get('high', 0):.0f}%"
                    )
                except json.JSONDecodeError:
                    pass
            if bounce.get("est_bpm"):
                bits.append(f"estimated BPM from bounce {bounce['est_bpm']}")
            if bounce.get("est_key"):
                bits.append(f"estimated key from bounce {bounce['est_key']}")
        lines.append("Bounce analysis: " + "; ".join(bits))

    used = rows(
        "SELECT pl.name, pl.vendor, u.note FROM plugin_usage u "
        "JOIN plugins pl ON pl.id = u.plugin_id WHERE u.track_id = ? ORDER BY pl.name",
        (track_id,),
    )
    if used:
        bits = []
        for u in used[:40]:
            label = u["name"] + (f" ({u['vendor']})" if u.get("vendor") else "")
            if u.get("note"):
                label += f" — {u['note'][:80]}"
            bits.append(label)
        lines.append("Plug-ins logged on this track: " + "; ".join(bits))
    notes = (t.get("notes") or "").strip()
    if notes:
        lines.append("Notes: " + notes[:500])
    return "\n".join(lines)


def _catalogue_context(question: str, track_id: int | None) -> str:
    lines = []
    # Favourites
    favs = rows(
        "SELECT name, vendor, kind, substr(description, 1, 120) AS blurb FROM plugins "
        "WHERE favourite = 1 ORDER BY name LIMIT 25"
    )
    if favs:
        lines.append(
            "Favourites: "
            + "; ".join(
                f"{p['name']}" + (f" ({p['vendor']})" if p.get("vendor") else "")
                + (f" [{p['kind']}]" if p.get("kind") else "")
                for p in favs
            )
        )

    # Name hits from the question
    tokens = [t for t in re.findall(r"[A-Za-z0-9][A-Za-z0-9+./-]{1,}", question) if len(t) >= 3]
    tokens = tokens[:12]
    hits = []
    seen = set()
    for tok in tokens:
        for p in rows(
            "SELECT id, name, vendor, kind, substr(description, 1, 160) AS blurb FROM plugins "
            "WHERE name LIKE ? OR vendor LIKE ? OR tags LIKE ? LIMIT 8",
            (f"%{tok}%", f"%{tok}%", f"%{tok}%"),
        ):
            if p["id"] in seen:
                continue
            seen.add(p["id"])
            blurb = (p.get("blurb") or "").strip()
            hits.append(
                f"{p['name']}"
                + (f" ({p['vendor']})" if p.get("vendor") else "")
                + (f" — {blurb}" if blurb else "")
            )
            if len(hits) >= 20:
                break
        if len(hits) >= 20:
            break
    if hits:
        lines.append("Catalogue matches for the question: " + " | ".join(hits))

    total = one("SELECT COUNT(*) AS n FROM plugins")
    if total:
        lines.append(f"Catalogue size: {total['n']} plug-ins.")
    return "\n".join(lines)


def _manual_excerpts(settings: dict, question: str) -> tuple[list[str], list[dict]]:
    if not (settings.get("embedding_model") or "").strip():
        return [], []

    from . import studio_manuals as studio

    plugin_chunks = rows(
        "SELECT c.*, m.original_name AS manual_name, p.name AS plugin_name, p.vendor AS plugin_vendor, "
        "NULL AS category, 'plugin' AS source "
        "FROM manual_chunks c "
        "JOIN plugin_manuals m ON m.id = c.manual_id "
        "JOIN plugins p ON p.id = c.plugin_id "
        "WHERE m.status = 'ready'"
    )
    studio_chunks = []
    for ch in studio.ready_chunks():
        ch = dict(ch)
        ch["source"] = "studio"
        ch["plugin_name"] = ""
        ch["plugin_vendor"] = ""
        studio_chunks.append(ch)

    chunks = list(plugin_chunks) + studio_chunks
    if not chunks:
        return [], []
    try:
        q_emb = man._embed_texts(settings, [question])[0]
    except Exception:
        return [], []

    scored = []
    for ch in chunks:
        try:
            emb = json.loads(ch["embedding"] or "[]")
        except json.JSONDecodeError:
            continue
        scored.append((man._cosine(q_emb, emb), ch))
    scored.sort(key=lambda x: x[0], reverse=True)
    top = [ch for score, ch in scored[:8] if score > 0.08]
    excerpts, citations = [], []
    for i, ch in enumerate(top, 1):
        label = ch["manual_name"] or "manual"
        if ch.get("source") == "studio":
            cat = studio.CATEGORY_LABELS.get(ch.get("category") or "", ch.get("category") or "Studio")
            head = f"{cat} — {label}"
            plugin_label = cat
        else:
            plug = ch.get("plugin_name") or "plug-in"
            if ch.get("plugin_vendor"):
                plug = f"{plug} ({ch['plugin_vendor']})"
            head = f"{plug} — {label}"
            plugin_label = ch.get("plugin_name") or ""
        excerpts.append(f"[{i}] {head}, page {ch['page']}:\n{ch['text']}")
        citations.append(
            {
                "n": i,
                "plugin": plugin_label,
                "manual": label,
                "page": ch["page"],
                "excerpt": (ch["text"][:220] + ("…" if len(ch["text"]) > 220 else "")),
            }
        )
    return excerpts, citations
