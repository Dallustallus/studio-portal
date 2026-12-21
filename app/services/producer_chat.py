"""Global producer chat: catalogue + optional track context + manuals RAG."""
from __future__ import annotations

import json
import re

from ..db import get_setting, one, rows
from . import assistant as asst
from . import manuals as man


_SYSTEM = (
    "You are a home-studio producer assistant for Cubase and a large plug-in catalogue. "
    "Use numbered manual excerpts only when they actually answer the question, and cite them as [1], [2]. "
    "Never write the placeholder [n]. If there are no numbered excerpts, do not invent citations. "
    "Do not mention excerpt numbers unless you are citing that source. "
    "Do not cite a Cubase or plug-in manual for mix diagnosis, loudness, stereo width, or spectral balance. "
    "When Open track context includes Bounce analysis, interpret those numbers with the reading notes beside them. "
    "LUFS and sample peak are measured; clip count, stereo correlation, width and band shares come from Analyse bounce; "
    "section lines are timed slices of the same bounce. Section level is dB relative to the loudest section, not LUFS. "
    "Spectrum curves are log-spaced dB relative to that curve’s own peak bin, not LUFS; 0 dB is the strongest bin of that curve. "
    "Use the whole-song curve and the section curves to talk about tone and how it changes over time. "
    "Use the sections to talk about how the mix develops, including builds, drops and later parts. "
    "BPM and key are estimates. Correlation near +1 is mono-safe; near 0 or negative often collapses or sounds odd in mono. "
    "Band shares are linear power, not perceived loudness: music power is bass-heavy, so high+air around 1–3% can still be a normal finished master. "
    "Do not call a bounce “no highs” from that percentage alone. "
    "Stereo width is side/(mid+side). About 0–3% is nearly mono. About 8–20% with correlation around +0.65 to +0.90 is a typical centred stereo master, not almost mono. "
    "Streaming platforms often normalise toward -14 LUFS, but many commercial masters sit around -8 to -12 LUFS. A loud master is not automatically bad. "
    "Mixdowns and premasters are often quieter, around -16 to -24 LUFS, with more headroom. "
    "A small clip count and a tiny sample percentage, especially on MP3, usually means isolated full-scale peaks or decoder overs, not sustained clipping. "
    "Say whether the named audio version looks like a mixdown or a master from its label and the track stage. "
    "A quiet mixdown with headroom is not a failed master. If the track is a reference, describe its balance; do not grade it as a failed mix. "
    "Rank what looks unusual against those typical ranges and say what to check by ear. "
    "Write a short producer review in plain sentences. Do not paste a pass/fail checklist of the reading notes, and do not quote those notes back. "
    "You may also use the catalogue and track context. "
    "If advice is not backed by a manual excerpt or the bounce numbers, say so clearly (e.g. “general advice”). "
    "Do not invent plug-in features, serial numbers, measurements, or URLs that are not in the context. "
    "You cannot hear the audio. "
    "Use earlier turns in this chat for follow-up questions. "
    "The latest message has the current track numbers and excerpts; prefer those if they differ from an older reply. "
    "When an A/B comparison is present, describe the measured B minus A differences and point to sections or frequency areas worth checking by ear. "
    "Do not declare either version better. Louder, wider, brighter, or more bass is a change, not an improvement by itself. "
    "For plug-in recommendations, use only plug-ins in the catalogue context. "
    "Say whether each suggestion is supported by tags, description, notes, favourite, usage or a manual. "
    "If the catalogue shortlist is empty, say the catalogue does not show a match. Do not invent a plug-in the user does not own."
)


_MAX_HISTORY_MSGS = 40
_MAX_HISTORY_CHARS = 24000
_MAX_TURN_CHARS = 4000


def clean_history(raw) -> list[dict]:
    """Keep alternating user/assistant turns, newest-first budget, drop an unanswered trailing question."""
    cleaned: list[dict] = []
    if not isinstance(raw, list):
        return cleaned
    for item in raw:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role") or "").strip().lower()
        text = str(item.get("text") or item.get("content") or "").strip()
        if role not in ("user", "assistant") or not text:
            continue
        text = text[:_MAX_TURN_CHARS]
        if cleaned and cleaned[-1]["role"] == role:
            cleaned[-1]["content"] = (cleaned[-1]["content"] + "\n\n" + text)[:_MAX_TURN_CHARS]
            continue
        cleaned.append({"role": role, "content": text})
    if cleaned and cleaned[0]["role"] != "user":
        cleaned = cleaned[1:]
    if cleaned and cleaned[-1]["role"] == "user":
        cleaned = cleaned[:-1]
    while len(cleaned) > _MAX_HISTORY_MSGS:
        cleaned = cleaned[2:] if len(cleaned) >= 2 else []
    while cleaned and sum(len(m["content"]) for m in cleaned) > _MAX_HISTORY_CHARS:
        cleaned = cleaned[2:] if len(cleaned) >= 2 else []
    if cleaned and cleaned[0]["role"] != "user":
        cleaned = cleaned[1:]
    return cleaned


def _prepare(
    question: str,
    track_id: int | None,
    version_id: int | None = None,
    provider_id: str | None = None,
    history=None,
    compare_id: int | None = None,
) -> dict:
    q = (question or "").strip()
    if not q:
        raise ValueError("Ask a question.")
    if len(q) > 2000:
        raise ValueError("Question is too long.")

    saved = asst.load_settings(get_setting("assistant", asst.DEFAULTS))
    if not saved.get("enabled"):
        raise ValueError("Enable the assistant in Settings → Assistant first.")
    settings = asst.chat_settings(saved, provider_id)
    embed = asst.embed_settings(saved)
    if not (settings.get("model") or "").strip():
        raise ValueError("Choose a chat model in Settings → Assistant.")

    track_ctx = _track_context(track_id, version_id, compare_id) if track_id else None
    catalogue_ctx, shortlist_ids = _catalogue_context(q, track_id)
    skip_manuals = _mix_diagnosis(q)
    skip_web = _bounce_question(q, track_ctx)
    if skip_manuals:
        manual_excerpts, citations = [], []
    else:
        manual_excerpts, citations = _manual_excerpts(embed, q, shortlist_ids)

    web_excerpts: list[str] = []
    web_hits: list[dict] = []
    if settings.get("web_search") and not skip_web:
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
    if settings.get("web_search") and not skip_web:
        system += (
            " Web results may be included; treat them as optional background, cite [1], [2], "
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
    elif settings.get("web_search") and not skip_web:
        parts.append("Web results: (none retrieved).")
    parts.append("Question: " + q)
    sources = list(manual_excerpts) + web_excerpts
    return {
        "settings": settings,
        "system": system,
        "user": "\n\n".join(parts),
        "history": clean_history(history),
        "citations": citations,
        "excerpts": sources,
        "track": track_ctx is not None,
        "had_manuals": bool(manual_excerpts),
        "had_web": bool(web_hits),
    }


_CITE_RANGE = re.compile(r"\[(\d+)\]\s*[–-]\s*\[(\d+)\]")


def _cited_numbers(answer: str) -> set[int]:
    text = _CITE_RANGE.sub(" ", answer or "")
    return {int(n) for n in re.findall(r"\[(\d+)\]", text)}


def _unsourced(answer: str, excerpts: list) -> bool:
    return not bool(_cited_numbers(answer)) if excerpts else True


def _used_citations(answer: str, citations: list) -> list:
    used = _cited_numbers(answer)
    if not used:
        return []
    return [c for c in citations if int(c.get("n") or 0) in used]


def chat(
    question: str,
    track_id: int | None = None,
    version_id: int | None = None,
    provider_id: str | None = None,
    history=None,
    compare_id: int | None = None,
) -> dict:
    prep = _prepare(question, track_id, version_id, provider_id, history, compare_id)
    answer = man._chat(prep["settings"], prep["system"], prep["user"], prep["history"])
    return {
        "answer": answer,
        "citations": _used_citations(answer, prep["citations"]),
        "unsourced": _unsourced(answer, prep["excerpts"]),
        "track": prep["track"],
        "had_manuals": prep["had_manuals"],
        "had_web": prep.get("had_web"),
    }


def chat_stream(
    question: str,
    track_id: int | None = None,
    version_id: int | None = None,
    provider_id: str | None = None,
    history=None,
    compare_id: int | None = None,
):
    """Yield SSE-ready dicts: meta, then deltas, then done."""
    prep = _prepare(question, track_id, version_id, provider_id, history, compare_id)
    yield {
        "citations": prep["citations"],
        "track": prep["track"],
        "had_manuals": prep["had_manuals"],
        "had_web": prep.get("had_web"),
    }
    chunks: list[str] = []
    for delta in man._chat_stream(prep["settings"], prep["system"], prep["user"], prep["history"]):
        if not delta:
            continue
        chunks.append(delta)
        yield {"delta": delta}
    answer = "".join(chunks).strip()
    yield {
        "done": True,
        "answer": answer,
        "citations": _used_citations(answer, prep["citations"]),
        "unsourced": _unsourced(answer, prep["excerpts"]),
        "track": prep["track"],
        "had_manuals": prep["had_manuals"],
        "had_web": prep.get("had_web"),
    }


def _mix_diagnosis(question: str) -> bool:
    """Mix questions should not pull Cubase or plug-in manual chunks."""
    q = (question or "").lower()
    if re.search(r"\b(cubase|manual|how (do|to)|plug-?in)\b", q):
        return False
    return bool(
        re.search(
            r"\b(analys|lufs|loud|peak|width|wide|spectral|wrong|master|mix|bounce|headroom|stereo|clip|corr|band|spectrum|crest|plr|review|balance|compare|differ|versus|a/?b)\b",
            q,
        )
    )


def _bounce_question(question: str, track_ctx: str | None) -> bool:
    """Mix/bounce diagnosis with numbers should stay on the track, not the web."""
    if not track_ctx or "Bounce analysis:" not in track_ctx:
        return False
    return _mix_diagnosis(question)


def _spectrum_curve_text(raw, title: str) -> str:
    """Compact log spectrum for chat. Accepts a curve dict or stored JSON."""
    import math

    curve = raw
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return ""
        try:
            curve = json.loads(text)
        except json.JSONDecodeError:
            return ""
    if not isinstance(curve, dict):
        return ""
    db = curve.get("db")
    if not isinstance(db, list) or len(db) < 8:
        return ""
    try:
        values = [float(v) for v in db]
        fmin = float(curve.get("fmin") or 30.0)
        fmax = float(curve.get("fmax") or 16000.0)
    except (TypeError, ValueError):
        return ""
    n = len(values)
    if fmin <= 0 or fmax <= fmin:
        return ""
    ratio = (fmax / fmin) ** (1.0 / n)
    parts = []
    lo = fmin
    for value in values:
        hi = lo * ratio
        hz = math.sqrt(lo * hi)
        parts.append(f"{hz:.0f}Hz {value:+.1f}")
        lo = hi
    return (
        f"{title} {n} log bins {fmin:.0f}–{fmax:.0f} Hz, dB vs that curve’s peak: "
        + ", ".join(parts)
    )


def _track_context(track_id: int, version_id: int | None = None, compare_id: int | None = None) -> str | None:
    t = one(
        "SELECT t.id, t.title, t.artist, t.bpm, t.musical_key, t.genre, t.notes, t.cubase_path, "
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
    if t.get("genre"):
        lines.append(f"Genre: {t['genre']}")
    if t.get("cubase_path"):
        lines.append(f"Cubase: {t['cubase_path']}")

    bounce_sql = (
        "SELECT label, lufs, peak_db, stereo_width, stereo_corr, spectral_json, bands_json, "
        "curve_json, sections_json, clip_count, clip_pct, est_bpm, est_key, bounce_status, bounce_analysed_at "
        "FROM track_audio "
    )
    bounce = None
    if version_id:
        bounce = one(bounce_sql + "WHERE id = ? AND track_id = ?", (version_id, track_id))
    if not bounce:
        bounce = one(
            bounce_sql + "WHERE track_id = ? AND bounce_status = 'ready' ORDER BY id DESC LIMIT 1",
            (track_id,),
        )
    if not bounce:
        # Still useful: latest version loudness even without Analyse bounce
        bounce = one(bounce_sql + "WHERE track_id = ? ORDER BY id DESC LIMIT 1", (track_id,))
    if bounce:
        bits = [f"Audio version: {bounce['label'] or 'untitled'}"]
        if bounce.get("lufs") is not None:
            bits.append(f"loudness {bounce['lufs']:.1f} LUFS")
        if bounce.get("peak_db") is not None:
            bits.append(f"sample peak {bounce['peak_db']:.1f} dBFS")
        if bounce.get("lufs") is not None and bounce.get("peak_db") is not None:
            bits.append(f"crest/PLR {float(bounce['peak_db']) - float(bounce['lufs']):.1f} dB (peak minus LUFS)")
        if bounce.get("bounce_status") == "ready":
            if bounce.get("stereo_width") is not None:
                bits.append(f"stereo width {float(bounce['stereo_width']) * 100:.0f}%")
            if bounce.get("stereo_corr") is not None:
                bits.append(f"stereo correlation {float(bounce['stereo_corr']):+.2f}")
            if bounce.get("clip_count") is not None:
                pct = bounce.get("clip_pct")
                extra = f" ({float(pct):.4f}% of samples)" if pct is not None else ""
                bits.append(f"clipped samples {int(bounce['clip_count'])}{extra}")
            sp_raw = (bounce.get("spectral_json") or "").strip()
            if sp_raw:
                try:
                    sp = json.loads(sp_raw)
                    bits.append(
                        f"spectral balance linear-power low/mid/high "
                        f"{sp.get('low', 0):.0f}/{sp.get('mid', 0):.0f}/{sp.get('high', 0):.0f}%"
                    )
                except json.JSONDecodeError:
                    pass
            bands_raw = (bounce.get("bands_json") or "").strip()
            if bands_raw:
                try:
                    bd = json.loads(bands_raw)
                    order = ("sub", "bass", "low_mid", "mid", "presence", "high", "air")
                    labels = ("sub", "bass", "low-mid", "mid", "presence", "high", "air")
                    bits.append(
                        "7-band linear-power spectrum "
                        + "/".join(labels)
                        + " "
                        + "/".join(f"{float(bd.get(k, 0)):.0f}" for k in order)
                        + "%"
                    )
                except (json.JSONDecodeError, TypeError, ValueError):
                    pass
            curve_line = _spectrum_curve_text(bounce.get("curve_json"), "whole-song spectrum")
            if curve_line:
                bits.append(curve_line)
            if bounce.get("est_bpm"):
                bits.append(f"estimated BPM from bounce {bounce['est_bpm']}")
            if bounce.get("est_key"):
                bits.append(f"estimated key from bounce {bounce['est_key']}")
            sec_raw = (bounce.get("sections_json") or "").strip()
            if sec_raw:
                try:
                    sections = json.loads(sec_raw)
                except json.JSONDecodeError:
                    sections = []
                if isinstance(sections, list) and sections:
                    bits.append("timed sections follow")
        lines.append("Bounce analysis: " + "; ".join(bits))
        if bounce.get("bounce_status") == "ready":
            sec_raw = (bounce.get("sections_json") or "").strip()
            if sec_raw:
                try:
                    sections = json.loads(sec_raw)
                except json.JSONDecodeError:
                    sections = []
                if isinstance(sections, list):
                    for s in sections:
                        if not isinstance(s, dict):
                            continue
                        bd = s.get("bands") if isinstance(s.get("bands"), dict) else {}
                        start = float(s.get("start") or 0)
                        end = float(s.get("end") or 0)
                        level = s.get("level_db")
                        width = s.get("stereo_width")
                        corr = s.get("stereo_corr")
                        line = f"Section {start:.1f}–{end:.1f}s"
                        if level is not None:
                            line += f": level {float(level):+.1f} dB vs loudest section"
                        if width is not None:
                            line += f"; width {float(width) * 100:.0f}%"
                        if corr is not None:
                            line += f"; corr {float(corr):+.2f}"
                        if bd.get("sub") is not None:
                            line += (
                                "; 7-band "
                                + "/".join(
                                    f"{float(bd.get(k, 0)):.0f}"
                                    for k in ("sub", "bass", "low_mid", "mid", "presence", "high", "air")
                                )
                                + "%"
                            )
                        if s.get("clip_count"):
                            line += f"; clips {int(s['clip_count'])}"
                        curve = s.get("curve") if isinstance(s.get("curve"), dict) else {}
                        curve_line = _spectrum_curve_text(curve, "spectrum")
                        if curve_line:
                            line += "; " + curve_line
                        lines.append(line)
        if bounce.get("bounce_status") == "ready" or bounce.get("lufs") is not None:
            lines.append(
                "Reading notes: band shares are linear power, so bass-heavy numbers are normal; "
                "width around 8–20% with correlation around +0.7 to +0.9 is typical stereo, not almost mono; "
                "commercial masters often sit around -8 to -12 LUFS even though streaming often normalises near -14; "
                "a handful of clipped samples is not the same as sustained clipping; "
                "section level is relative dB against the loudest slice, not LUFS, and later sections can be louder or brighter than the open; "
                "spectrum curves are dB relative to that curve’s own peak, so they describe tone rather than loudness."
            )

    if compare_id and version_id and compare_id != version_id:
        other = one(bounce_sql + "WHERE id = ? AND track_id = ?", (compare_id, track_id))
        primary = one("SELECT * FROM track_audio WHERE id = ? AND track_id = ?", (version_id, track_id))
        compared = one("SELECT * FROM track_audio WHERE id = ? AND track_id = ?", (compare_id, track_id))
        if other and primary and compared:
            lines.append(f"Compared audio version: {other['label'] or 'untitled'}")
            if other.get("lufs") is not None:
                lines.append(f"Compared version loudness {other['lufs']:.1f} LUFS")
            if other.get("peak_db") is not None:
                lines.append(f"Compared version sample peak {other['peak_db']:.1f} dBFS")
            if other.get("bounce_status") == "ready":
                if other.get("stereo_width") is not None:
                    lines.append(f"Compared version stereo width {float(other['stereo_width']) * 100:.0f}%")
                if other.get("stereo_corr") is not None:
                    lines.append(f"Compared version stereo correlation {float(other['stereo_corr']):+.2f}")
            from . import bounce_compare as bc

            lines.extend(bc.chat_lines(bc.compare_rows(primary, compared)))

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


def _catalogue_context(question: str, track_id: int | None) -> tuple[str, list[int]]:
    from . import catalogue_retrieve

    return catalogue_retrieve.format_context(question)


def _manual_excerpts(settings: dict, question: str, plugin_ids: list[int] | None = None) -> tuple[list[str], list[dict]]:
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

    prefer = set(plugin_ids or [])
    scored = []
    for ch in chunks:
        try:
            emb = json.loads(ch["embedding"] or "[]")
        except json.JSONDecodeError:
            continue
        score = man._cosine(q_emb, emb)
        if prefer and ch.get("plugin_id") in prefer:
            score += 0.06
        scored.append((score, ch))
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
