"""Shortlist owned plug-ins for Producer chat from catalogue fields and usage."""
from __future__ import annotations

import json
import re

from ..db import one, rows
from .cubase import AUTO_VOCAB

_STOP = {
    "the", "and", "for", "with", "from", "that", "this", "have", "has", "had", "which",
    "what", "who", "whom", "whose", "where", "when", "how", "can", "could", "would",
    "should", "plugin", "plugins", "plug", "in", "my", "your", "our", "any", "all",
    "some", "into", "onto", "about", "than", "then", "them", "they", "their", "there",
    "been", "being", "are", "was", "were", "will", "just", "also", "using", "use",
    "used", "make", "made", "need", "want", "like", "does", "did", "doing", "previous",
    "earlier", "project", "projects", "track", "tracks", "song", "songs",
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
    "bass": ("bass",),
    "guitar": ("guitar",),
    "spatial": ("spatial", "surround"),
}
_LIMIT = 16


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


def shortlist(question: str, limit: int = _LIMIT) -> list[dict]:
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
        name_hit = any(tok in name or tok in vendor for tok in tokens)
        if name_hit:
            score += 6
            sources.append("name")
        text_hits = [tok for tok in tokens if tok in desc or tok in notes]
        if text_hits:
            score += 3
            where = "description" if any(tok in desc for tok in text_hits) else "notes"
            if any(tok in notes for tok in text_hits) and where == "description":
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
    scored.sort(key=lambda item: (-item[0], -item[1], item[2].lower()))
    return [item[3] for item in scored[:limit]]


def format_context(question: str) -> tuple[str, list[int]]:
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
    hits = shortlist(question)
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
            "descriptions, notes, favourites or usage."
        )
    total = one("SELECT COUNT(*) AS n FROM plugins")
    if total:
        lines.append(f"Catalogue size: {total['n']} plug-ins.")
    lines.append(
        "Catalogue notes: recommend only plug-ins named in this catalogue context. "
        "Say which source supports each suggestion: tags, description, notes, favourite, usage or a manual. "
        "If the shortlist is empty, say the catalogue does not show a match."
    )
    return "\n".join(lines), [p["id"] for p in hits]
