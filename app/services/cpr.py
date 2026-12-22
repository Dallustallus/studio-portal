"""Heuristic plug-in suggestions from a Cubase .cpr file.

`.cpr` is a proprietary RIF2/NUND container. We do not fully parse it. Instead we:
  1. Collect printable strings (and a few zlib-inflated chunks)
  2. Look for catalogue plug-in names / compact forms inside that text
  3. Pick up occasional JSON product/vendor blobs (e.g. Serum)

Results are suggestions only — the UI must ask before writing plugin_usage rows.
"""
from __future__ import annotations

import json
import re
import struct
import zlib
from pathlib import Path

from . import matching

_STRING = re.compile(rb"[\x20-\x7e]{4,}")
_UTF16 = re.compile(rb"(?:[\x20-\x7e]\x00){4,}")
# XML-ish Waves tags and similar noise that flooded the spike
_NOISE_EXACT = {
    "waves", "amwaves", "fmwaves", "waveshaper", "component", "audiocomponent",
    "vst3", "vst2", "vst", "steinberg", "cubase", "halion", "drumchain",
}
# Stock / generic effect words that appear all over Cubase binaries
_GENERIC_NAMES = {
    "compressor", "limiter", "gate", "volume", "frequency", "vibrato", "shimmer",
    "delay", "reverb", "chorus", "flanger", "phaser", "eq", "filter", "stereo",
    "mono", "mixer", "input", "output", "send", "insert", "channel", "track",
    "bus", "group", "master", "gain", "pan", "trim", "clip", "tone", "drive",
    "distortion", "saturation", "maximizer", "imager", "width", "pitch", "shift",
    "element", "center", "trash", "trident", "audiotrack", "roomworks",
}
_MIN_NAME = 5
_MIN_COMPACT = 5


def _collect_strings(data: bytes) -> list[str]:
    out: list[str] = []
    for m in _STRING.finditer(data):
        out.append(m.group().decode("ascii", errors="ignore"))
    for m in _UTF16.finditer(data):
        try:
            out.append(m.group().decode("utf-16-le", errors="ignore"))
        except Exception:
            pass
    return out


def _inflate_slices(data: bytes, limit: int = 40) -> list[bytes]:
    """Inflate embedded zlib streams. Header scan only — not a full format parse."""
    found: list[bytes] = []
    for m in re.finditer(rb"\x78[\x01\x5e\x9c\xda]", data):
        i = m.start()
        for w in (zlib.MAX_WBITS, -zlib.MAX_WBITS):
            try:
                chunk = zlib.decompress(data[i : i + 2_000_000], w)
                if len(chunk) > 64:
                    found.append(chunk)
                    break
            except Exception:
                pass
        if len(found) >= limit:
            break
    return found


def _search_blob(data: bytes) -> str:
    """Lowercased haystack of strings from the file + inflated chunks."""
    parts = _collect_strings(data)
    for chunk in _inflate_slices(data):
        parts.extend(_collect_strings(chunk))
    return "\n".join(parts).lower()


def _json_products(data: bytes) -> list[tuple[str, str]]:
    """Return (product, vendor) pairs from embedded JSON-ish blobs."""
    out: list[tuple[str, str]] = []
    # broader: find small JSON objects containing "product"
    for m in re.finditer(rb'\{[^{}]{0,800}"product"\s*:\s*"([^"]+)"[^{}]{0,800}\}', data, re.I):
        try:
            obj = json.loads(m.group().decode("utf-8", errors="ignore"))
        except Exception:
            # fallback: product only
            prod = m.group(1).decode("utf-8", errors="ignore")
            out.append((prod, ""))
            continue
        prod = str(obj.get("product") or "").strip()
        vendor = str(obj.get("vendor") or "").strip()
        if prod:
            out.append((prod, vendor))
    return out


def _score_in_blob(p: dict, blob: str, flat: str) -> tuple[float, str]:
    """How strongly a catalogue plug-in appears in the search blob."""
    name = p["name"]
    name_l = name.lower().strip()
    compact = p["compact"]
    vendor_l = (p.get("vendor") or "").lower()
    generic = name_l in _GENERIC_NAMES or compact in _GENERIC_NAMES

    if name_l in _NOISE_EXACT or compact in _NOISE_EXACT:
        return 0.0, ""
    if len(name_l) < _MIN_NAME and len(compact) < _MIN_COMPACT:
        return 0.0, ""
    # generic stock words appear constantly in Cubase binaries — never suggest them
    if generic:
        return 0.0, ""
    # Steinberg built-ins are everywhere in every .cpr
    if "steinberg" in vendor_l:
        return 0.0, ""

    if len(name_l) >= _MIN_NAME and name_l in blob:
        score = 0.92 + min(0.07, len(compact) / 200)
        evidence = f"name “{name}”"
        if vendor_l and vendor_l in blob:
            score = min(0.99, score + 0.03)
            evidence += " + vendor"
        if generic:
            score -= 0.08
        return score, evidence

    if len(compact) >= 6 and compact in flat:
        # compact-only hits are weaker (H-Comp → hcomp)
        if generic:
            return 0.0, ""
        return 0.85, f"compact “{compact}”"
    return 0.0, ""


def suggest_from_bytes(data: bytes, plugins: list[dict], exclude_ids: set[int] | None = None) -> list[dict]:
    """Return ranked suggestions: {id, name, vendor, score, evidence}."""
    exclude_ids = exclude_ids or set()
    prepared = matching.prepare(plugins)
    by_id = {p["id"]: p for p in prepared}
    blob = _search_blob(data)
    flat = re.sub(r"[^a-z0-9]+", "", blob)

    scored: dict[int, tuple[float, str]] = {}

    for p in prepared:
        if p["id"] in exclude_ids:
            continue
        s, ev = _score_in_blob(p, blob, flat)
        if s >= 0.8:
            scored[p["id"]] = (s, ev)

    # JSON product fields → match against catalogue
    for product, vendor in _json_products(data):
        fake = f"{vendor} {product}".strip() if vendor else product
        res = matching.match_files([fake], prepared, limit=1)
        cands = res[0]["candidates"] if res else []
        if cands and cands[0]["score"] >= 0.7:
            c = cands[0]
            if c["id"] in exclude_ids:
                continue
            s = min(0.99, 0.9 + c["score"] * 0.05)
            prev = scored.get(c["id"])
            if not prev or s > prev[0]:
                scored[c["id"]] = (s, f"JSON product “{product}”")

    # If both "Serum" and "Serum 2" hit, keep the longer name and drop the shorter prefix.
    names_by_id = {pid: by_id[pid]["name"].lower() for pid in scored}
    drop: set[int] = set()
    for a, na in names_by_id.items():
        for b, nb in names_by_id.items():
            if a == b:
                continue
            if na != nb and nb.startswith(na) and len(nb) > len(na) + 1:
                drop.add(a)
    for pid in drop:
        scored.pop(pid, None)

    out = []
    for pid, (s, ev) in scored.items():
        p = by_id[pid]
        out.append({
            "id": p["id"],
            "name": p["name"],
            "vendor": p["vendor"],
            "score": round(s, 3),
            "evidence": ev,
        })
    out.sort(key=lambda r: (-r["score"], r["name"].lower()))
    return out


def suggest_from_path(path: Path, plugins: list[dict], exclude_ids: set[int] | None = None) -> list[dict]:
    data = path.read_bytes()
    return suggest_from_bytes(data, plugins, exclude_ids=exclude_ids)


_TEMPO_MARK = b"MusicalTempo"
_TEMPO_FLOAT = b"Float\x00\x00\x04"


def tempo_from_bytes(data: bytes) -> int | None:
    """Project tempo stored after the MusicalTempo Float tag. None if it cannot be read."""
    start = 0
    while True:
        i = data.find(_TEMPO_MARK, start)
        if i < 0:
            return None
        window = data[i:i + 96]
        fl = window.find(_TEMPO_FLOAT)
        if fl >= 0 and fl + len(_TEMPO_FLOAT) + 8 <= len(window):
            tempo = struct.unpack_from(">d", window, fl + len(_TEMPO_FLOAT))[0]
            if 20 <= tempo <= 400:
                return int(round(tempo))
        start = i + len(_TEMPO_MARK)


def read_tempo(path: Path) -> int | None:
    """Read the Cubase project tempo without loading the whole .cpr when possible."""
    if path.suffix.lower() != ".cpr" or not path.is_file():
        return None
    overlap = 96
    prev = b""
    try:
        with path.open("rb") as fh:
            while True:
                chunk = fh.read(1024 * 1024)
                if not chunk:
                    return tempo_from_bytes(prev) if prev else None
                found = tempo_from_bytes(prev + chunk)
                if found is not None:
                    return found
                prev = (prev + chunk)[-overlap:]
    except OSError:
        return None
