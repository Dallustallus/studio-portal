"""Shortlist owned plug-ins for Producer chat from catalogue fields and usage."""
from __future__ import annotations

import hashlib
import json
import re

from ..db import get_db, one, rows
from .cubase import AUTO_VOCAB

_STOP = {
    "the", "and", "for", "with", "from", "that", "this", "have", "has", "had", "which",
    "what", "who", "whom", "whose", "where", "when", "how", "can", "could", "would",
    "should", "plugin", "plugins", "plug", "in", "my", "your", "our", "any", "all",
    "some", "into", "onto", "about", "than", "then", "them", "they", "their", "there",
    "been", "being", "are", "was", "were", "will", "just", "also", "using", "use",
    "used", "make", "made", "need", "want", "like", "does", "did", "doing", "previous",
    "earlier", "project", "projects", "track", "tracks", "song", "songs", "something",
    "without", "everything", "together", "more", "help", "give", "feel", "sound",
    "sounds", "sit",
}
_GENERIC_NAME = {
    "mix", "bus", "audio", "studio", "effect", "effects", "channel", "live", "plugin",
}
_TAG_WORDS = {
    "multiband": ("multiband", "multi-band", "multi band"),
    "dynamics": ("compress", "compression", "compressor", "limiter", "limiting", "dynamics"),
    "reverb": ("reverb", "reverbs", "verb"),
    "delay": ("delay", "delays", "echo"),
    "eq": ("eq", "equaliser", "equalizer", "equalisation", "equalization"),
    "sidechain": ("sidechain", "side-chain", "side chain"),
    "granular": ("granular", "grain", "grains"),
    "synth": ("synth", "synths", "synthesiser", "synthesizer", "synthesis"),
    "sampler": ("sampler", "samplers"),
    "saturation": ("saturat", "distortion", "overdrive"),
    "filter": ("filter", "filters"),
    "modulation": ("modulation", "chorus", "flanger", "phaser"),
    "pitch": ("pitch",),
    "mastering": ("mastering",),
    "stereo width": ("stereo width", "widener", "widening"),
    "channel strip": ("channel strip",),
    "vocal": ("vocal", "vocals", "voice"),
    "drums": ("drum", "drums"),
    "bass": ("bass", "low end", "low-end"),
    "guitar": ("guitar",),
    "spatial": ("spatial", "surround"),
}
_LIMIT = 16
# Phrases that do not name a tag, mapped onto catalogue tags.
_CONCEPTS = (
    (("weight", "thicken", "body", "solid"), ("bass",)),
    (("muddy", "mud", "boom", "boxy"), ("eq",)),
    (("sit further back", "further back", "push back", "behind the vocal"), ("reverb", "delay")),
    (("movement", "evolve", "evolving", "motion", "animate"), ("modulation", "synth")),
    (("wider", "narrow", "width"), ("stereo width",)),
    (("punch", "transient"), ("dynamics",)),
    (("glue", "glues", "glued"), ("dynamics",)),
    (("warmth", "warm", "tape"), ("saturation",)),
    (("harsh", "harshness", "brittle"), ("eq",)),
    (("de-ess", "deess", "de ess", "sibilan"), ("vocal",)),
)


def _tags(raw) -> list[str]:
    if isinstance(raw, list):
        return [str(t).strip().lower() for t in raw if str(t).strip()]
    try:
        data = json.loads(raw or "[]")
    except (TypeError, json.JSONDecodeError):
        return []
    if not isinstance(data, list):
        return []
    return [str(t).strip().lower() for t in data if str(t).strip()]


def _compact(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def _tokens(question: str) -> list[str]:
    found = re.findall(r"[A-Za-z0-9][A-Za-z0-9+./-]{1,}", question or "")
    out = []
    for tok in found:
        low = tok.lower()
        if low in _STOP:
            continue
        if len(low) < 3 and low not in {"eq"}:
            continue
        if low not in out:
            out.append(low)
    return out[:16]


def _name_needles(tok: str) -> list[str]:
    compact = _compact(tok)
    needles = [compact] if compact else []
    if compact in {"deess", "deesser"}:
        needles.extend(["deess", "deesser", "esser"])
    return needles


def _name_hit(tokens: list[str], name: str, vendor: str) -> bool:
    compact_name = _compact(name)
    compact_vendor = _compact(vendor)
    for tok in tokens:
        if tok in _GENERIC_NAME:
            continue
        compact = _compact(tok)
        if len(compact) < 4 and compact not in {"eq"}:
            continue
        if tok in name or tok in vendor:
            return True
        if any(needle in compact_name or needle in compact_vendor for needle in _name_needles(tok)):
            return True
    return False


def _text_hits(tokens: list[str], desc: str, notes: str) -> list[str]:
    hits = []
    for tok in tokens:
        if tok in _GENERIC_NAME or tok in _STOP:
            continue
        compact = _compact(tok)
        if tok in desc or tok in notes or (len(compact) >= 4 and (compact in _compact(desc) or compact in _compact(notes))):
            hits.append(tok)
    return hits


def wanted_tags(question: str) -> list[str]:
    q = (question or "").lower()
    tags = []
    for tag, words in _TAG_WORDS.items():
        if any(w in q for w in words):
            tags.append(tag)
    for tag in AUTO_VOCAB:
        needle = tag.lower()
        if len(needle) >= 3 and needle in q and needle not in tags:
            tags.append(needle)
    for phrases, mapped in _CONCEPTS:
        if any(phrase in q for phrase in phrases):
            for tag in mapped:
                if tag not in tags:
                    tags.append(tag)
    return tags


def _wants_favourites(question: str) -> bool:
    return bool(re.search(r"\bfavourites?\b|\bfavorites?\b", question or "", re.I))


def _wants_usage(question: str) -> bool:
    return bool(re.search(r"\b(used|usage|previous|earlier)\b", question or "", re.I))


def _wants_instruments(question: str) -> bool:
    return bool(re.search(r"\b(instruments?|synths?|vsti)\b", question or "", re.I))


def _looks_like_catalogue_question(question: str) -> bool:
    return bool(
        re.search(
            r"\b(plug-?ins?|instruments?|reverbs?|compress\w*|favourites?|favorites?|which of my|do i own)\b",
            question or "",
            re.I,
        )
    )


def _usage_map() -> dict[int, list[str]]:
    usage: dict[int, list[str]] = {}
    for row in rows(
        "SELECT u.plugin_id, t.title FROM plugin_usage u "
        "JOIN tracks t ON t.id = u.track_id ORDER BY t.title"
    ):
        usage.setdefault(row["plugin_id"], []).append(row["title"])
    return usage


def _plugin_text(plug: dict) -> str:
    tags = " ".join(_tags(plug.get("tags")))
    return " ".join(
        part for part in (
            plug.get("name") or "",
            plug.get("vendor") or "",
            plug.get("kind") or "",
            tags,
            plug.get("description") or "",
            plug.get("notes") or "",
        ) if part
    ).strip()


def _digest(model: str, text: str) -> str:
    return hashlib.sha1(f"{model}\n{text}".encode("utf-8")).hexdigest()


def _semantic_scores(question: str, embed: dict) -> dict[int, float]:
    """plugin_id → cosine. Empty if embeddings are unavailable or uninformative."""
    if not embed or not (embed.get("embedding_model") or "").strip() or not (embed.get("base_url") or "").strip():
        return {}
    from . import manuals as man

    plugins = [
        plug for plug in rows(
            "SELECT id, name, vendor, kind, tags, description, notes, rating, favourite, enabled, missing "
            "FROM plugins"
        )
        if not plug.get("missing") and plug.get("enabled")
    ]
    if not plugins:
        return {}
    model = embed["embedding_model"]
    cached = {
        row["plugin_id"]: row
        for row in rows("SELECT plugin_id, model, digest, embedding FROM plugin_search")
    }
    pending = []
    vectors: dict[int, list[float]] = {}
    for plug in plugins:
        text = _plugin_text(plug)
        digest = _digest(model, text)
        row = cached.get(plug["id"])
        if row and row["model"] == model and row["digest"] == digest:
            try:
                emb = json.loads(row["embedding"] or "[]")
            except json.JSONDecodeError:
                emb = []
            if isinstance(emb, list) and emb:
                vectors[plug["id"]] = [float(x) for x in emb]
                continue
        pending.append((plug, text, digest))
    try:
        q_emb = man._embed_texts(embed, [question])[0]
        if pending:
            fresh = man._embed_texts(embed, [text or plug["name"] for plug, text, _digest_ in pending])
            db = get_db()
            for (plug, _text, digest), emb in zip(pending, fresh):
                vectors[plug["id"]] = emb
                db.execute(
                    "INSERT INTO plugin_search (plugin_id, model, digest, embedding) VALUES (?, ?, ?, ?) "
                    "ON CONFLICT(plugin_id) DO UPDATE SET model = excluded.model, digest = excluded.digest, "
                    "embedding = excluded.embedding",
                    (plug["id"], model, digest, json.dumps(emb)),
                )
            db.commit()
    except Exception:
        return {}

    scores: dict[int, float] = {}
    for plug in plugins:
        emb = vectors.get(plug["id"])
        if not emb:
            continue
        scores[plug["id"]] = man._cosine(q_emb, emb)
    if len(scores) < 2:
        return {}
    sims = list(scores.values())
    if max(sims) - min(sims) < 0.02:
        return {}
    return scores


def _semantic_hits(question: str, embed: dict, limit: int) -> list[dict]:
    """Rank owned plug-ins by embedding similarity. Empty if embeddings are unavailable or uninformative."""
    scores = _semantic_scores(question, embed)
    if not scores:
        return []
    best = max(scores.values())
    cutoff = max(0.28, best - 0.08)
    usage = _usage_map()
    plugins = {
        plug["id"]: plug
        for plug in rows(
            "SELECT id, name, vendor, kind, tags, description, notes, rating, favourite, enabled, missing "
            "FROM plugins"
        )
    }
    hits = []
    for pid, sim in sorted(scores.items(), key=lambda item: (-item[1], (plugins.get(item[0], {}).get("name") or "").lower())):
        if sim < cutoff:
            continue
        plug = plugins.get(pid)
        if not plug or plug.get("missing") or not plug.get("enabled"):
            continue
        hits.append({
            "id": plug["id"],
            "name": plug.get("name") or "",
            "vendor": plug.get("vendor") or "",
            "kind": plug.get("kind") or "",
            "tags": _tags(plug.get("tags")),
            "description": (plug.get("description") or "").strip(),
            "notes": (plug.get("notes") or "").strip(),
            "rating": int(plug.get("rating") or 0),
            "favourite": bool(plug.get("favourite")),
            "used_on": usage.get(plug["id"]) or [],
            "sources": ["meaning"],
            "score": round(sim, 3),
        })
        if len(hits) >= limit:
            break
    return hits


def shortlist(question: str, limit: int = _LIMIT, embed: dict | None = None) -> list[dict]:
    """Owned, working plug-ins that match the question, with the sources that matched."""
    q = question or ""
    tokens = _tokens(q)
    tags_wanted = wanted_tags(q)
    fav_q = _wants_favourites(q)
    usage_q = _wants_usage(q)
    inst_q = _wants_instruments(q)
    usage = _usage_map()
    scored = []
    for plug in rows(
        "SELECT id, name, vendor, kind, tags, description, notes, rating, favourite, enabled, missing "
        "FROM plugins"
    ):
        if plug.get("missing") or not plug.get("enabled"):
            continue
        tags = _tags(plug.get("tags"))
        name = (plug.get("name") or "").lower()
        vendor = (plug.get("vendor") or "").lower()
        desc = (plug.get("description") or "").lower()
        notes = (plug.get("notes") or "").lower()
        sources = []
        score = 0
        matched_tags = [t for t in tags if t in tags_wanted]
        if matched_tags:
            score += 5 * len(matched_tags)
            sources.append("tags: " + ", ".join(matched_tags))
        name_hit = _name_hit(tokens, name, vendor)
        if name_hit:
            score += 6
            sources.append("name")
            compact_name = _compact(name)
            if any(
                tok not in tags_wanted and tok not in _GENERIC_NAME and len(_compact(tok)) >= 5
                and any(needle in compact_name for needle in _name_needles(tok))
                for tok in tokens
            ):
                score += 10
        text_hits = _text_hits(tokens, desc, notes)
        if text_hits:
            score += 3
            where = "description" if any(tok in desc or _compact(tok) in _compact(desc) for tok in text_hits) else "notes"
            if any(tok in notes or _compact(tok) in _compact(notes) for tok in text_hits) and where == "description":
                where = "description and notes"
            sources.append(where)
        used_on = usage.get(plug["id"]) or []
        if usage_q and used_on and (matched_tags or text_hits or name_hit or not tags_wanted):
            score += 4
            sources.append("used on " + ", ".join(used_on[:4]))
        if fav_q and plug.get("favourite"):
            score += 8
            sources.append("favourite")
        elif plug.get("favourite") and score:
            score += 1
            sources.append("favourite")
        if score <= 0:
            continue
        if inst_q and (plug.get("kind") or "") != "Instrument":
            continue
        if inst_q:
            score += 2
        if usage_q and tags_wanted and not (matched_tags or text_hits or name_hit):
            continue
        scored.append((score, int(plug.get("rating") or 0), plug.get("name") or "", {
            "id": plug["id"],
            "name": plug.get("name") or "",
            "vendor": plug.get("vendor") or "",
            "kind": plug.get("kind") or "",
            "tags": tags,
            "description": (plug.get("description") or "").strip(),
            "notes": (plug.get("notes") or "").strip(),
            "rating": int(plug.get("rating") or 0),
            "favourite": bool(plug.get("favourite")),
            "used_on": used_on,
            "sources": sources,
            "score": score,
        }))
    semantic = _semantic_scores(question, embed or {})
    best_sim = max(semantic.values()) if semantic else 0.0
    cutoff = max(0.28, best_sim - 0.08) if semantic else 1.0
    merged = []
    seen = set()
    for score, rating, name, hit in scored:
        sim = semantic.get(hit["id"])
        combined = float(score)
        if sim is not None:
            combined += max(0.0, (sim - 0.30) * 20.0)
            if sim >= cutoff and "meaning" not in hit["sources"]:
                hit["sources"].append("meaning")
        hit["score"] = round(combined, 3)
        merged.append((combined, rating, name, hit))
        seen.add(hit["id"])
    if semantic:
        plugins = {
            plug["id"]: plug
            for plug in rows(
                "SELECT id, name, vendor, kind, tags, description, notes, rating, favourite, enabled, missing "
                "FROM plugins"
            )
        }
        for pid, sim in semantic.items():
            if pid in seen or sim < cutoff:
                continue
            plug = plugins.get(pid)
            if not plug or plug.get("missing") or not plug.get("enabled"):
                continue
            if inst_q and (plug.get("kind") or "") != "Instrument":
                continue
            hit = {
                "id": plug["id"],
                "name": plug.get("name") or "",
                "vendor": plug.get("vendor") or "",
                "kind": plug.get("kind") or "",
                "tags": _tags(plug.get("tags")),
                "description": (plug.get("description") or "").strip(),
                "notes": (plug.get("notes") or "").strip(),
                "rating": int(plug.get("rating") or 0),
                "favourite": bool(plug.get("favourite")),
                "used_on": usage.get(plug["id"]) or [],
                "sources": ["meaning"],
                "score": round(max(0.0, (sim - 0.30) * 20.0), 3),
            }
            merged.append((hit["score"], hit["rating"], hit["name"], hit))
            seen.add(pid)
    merged.sort(key=lambda item: (-item[0], -item[1], item[2].lower()))
    return [item[3] for item in merged[:limit]]


def format_context(question: str, embed: dict | None = None) -> tuple[str, list[int]]:
    """Catalogue prompt text and the shortlisted plug-in ids."""
    lines = []
    favs = rows(
        "SELECT name, vendor, kind FROM plugins "
        "WHERE favourite = 1 AND enabled = 1 AND missing = 0 ORDER BY name LIMIT 25"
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
    hits = shortlist(question, embed=embed)
    if hits:
        lines.append("Catalogue shortlist (owned plug-ins only):")
        for plug in hits:
            label = plug["name"] + (f" ({plug['vendor']})" if plug["vendor"] else "")
            bits = [label]
            if plug["kind"]:
                bits.append(plug["kind"])
            if plug["sources"]:
                bits.append("matched " + "; ".join(plug["sources"]))
            if plug["rating"]:
                bits.append(f"rating {plug['rating']}")
            if plug["description"]:
                bits.append(plug["description"][:180])
            lines.append("- " + " — ".join(bits))
    elif _looks_like_catalogue_question(question):
        lines.append(
            "Catalogue shortlist: none of the owned plug-ins match this question in tags, "
            "descriptions, notes, favourites, usage or meaning."
        )
    total = one("SELECT COUNT(*) AS n FROM plugins")
    if total:
        lines.append(f"Catalogue size: {total['n']} plug-ins.")
    lines.append(
        "Catalogue notes: recommend only plug-ins named in this catalogue context. "
        "Say which source supports each suggestion: tags, description, notes, favourite, usage, meaning or a manual. "
        "If the shortlist is empty, say the catalogue does not show a match."
    )
    return "\n".join(lines), [p["id"] for p in hits]
