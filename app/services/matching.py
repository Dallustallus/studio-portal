"""Match screenshot file names to catalogue plug-ins ("FabFilter Pro-Q 3 - 2.png" -> Pro-Q 3).

Scores run 0..1:
  1.00  same words
  ~0.98 same letters/digits once spaces and punctuation are ignored ("ProQ3" ~ "Pro-Q 3")
  ~0.9  the plug-in's name appears inside the file name (extra words lower the score)
  <0.9  fuzzy text similarity
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from pathlib import PurePath

NOISE = {
    "screenshot", "screen", "shot", "capture", "gui", "ui", "interface", "plugin", "plug", "in", "vst", "vst3",
    "vst2", "au", "aax", "preview", "image", "img", "window", "main", "full", "copy", "new", "final", "v",
    "x64", "x86", "png", "jpg", "jpeg", "webp", "gif",
}
_SPLIT = re.compile(r"[^a-z0-9]+")
_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])")


def _words(text: str) -> list[str]:
    text = _CAMEL.sub(" ", text)
    return [w for w in _SPLIT.split(text.lower()) if w]


def file_tokens(filename: str) -> list[list[str]]:
    """Word lists to try for one file: as named, and without a trailing image number
    ("... - 2", "(1)", "_03"). Both are tried because "Pro-Q 3" really ends in a number."""
    path = PurePath(filename.replace("\\", "/"))
    words = [w for w in _words(path.stem) if w not in NOISE]
    folder = [w for w in _words(path.parent.name) if w not in NOISE] if path.parent.name else []
    if folder and not any(not w.isdigit() for w in words):
        words = folder + words                  # generic file name ("1.png") inside a folder named after the plug-in
    variants = [words]
    if len(words) > 1 and words[-1].isdigit() and len(words[-1]) <= 2:
        variants.append(words[:-1])
    # dates / counters in front ("2026-01-02 Valhalla ...", "03 Serum")
    lead = list(words)
    while len(lead) > 1 and lead[0].isdigit():
        lead.pop(0)
    if lead != words:
        variants.append(lead)
        if len(lead) > 1 and lead[-1].isdigit() and len(lead[-1]) <= 2:
            variants.append(lead[:-1])
    return [v for v in variants if v]


def prepare(plugins: list[dict]) -> list[dict]:
    out = []
    for p in plugins:
        name_w = _words(p["name"])
        vendor_w = _words(p.get("vendor") or "")
        if not name_w:
            continue
        out.append({
            "id": p["id"], "name": p["name"], "vendor": p.get("vendor") or "",
            "nw": name_w, "vw": vendor_w, "compact": "".join(name_w),
        })
    return out


def _contains(hay: list[str], needle: list[str]) -> bool:
    n = len(needle)
    return n > 0 and any(hay[i:i + n] == needle for i in range(len(hay) - n + 1))


def _score(words: list[str], p: dict) -> float:
    compact = "".join(words)
    nw, vw = p["nw"], p["vw"]
    if words == nw:
        return 1.0
    # "vendor + name" or "name + vendor" is as good as the plain name
    if vw and (words == vw + nw or words == nw + vw):
        return 0.99
    if compact == p["compact"]:
        return 0.98
    if vw and compact in ("".join(vw) + p["compact"], p["compact"] + "".join(vw)):
        return 0.97
    best = 0.0
    if len(p["compact"]) >= 3 and _contains(words, nw):
        extra = [w for w in words if w not in nw and w not in vw]
        best = 0.95 * len(nw) / (len(nw) + len(extra))
        if not extra:
            best = max(best, 0.95)
    elif len(p["compact"]) >= 4 and p["compact"] in compact:
        best = 0.8 * len(p["compact"]) / max(len(compact), 1) + 0.15
    if best < 0.85 and len(compact) >= 4 and len(p["compact"]) >= 4:
        sm = SequenceMatcher(None, compact, p["compact"])
        if sm.real_quick_ratio() >= 0.7 and sm.quick_ratio() >= 0.7:
            best = max(best, sm.ratio() * 0.9)
    if best and vw and _contains(words, vw):
        best = min(0.99, best + 0.03)
    return best


def match_files(filenames: list[str], prepared: list[dict], limit: int = 4) -> list[dict]:
    """For each file name return the best candidate plug-ins, highest score first."""
    results = []
    for fn in filenames:
        scored: dict[int, tuple[float, dict]] = {}
        for words in file_tokens(fn):
            for p in prepared:
                s = _score(words, p)
                if s >= 0.5 and (p["id"] not in scored or s > scored[p["id"]][0]):
                    scored[p["id"]] = (s, p)
        ranked = sorted(scored.values(), key=lambda t: (-t[0], len(t[1]["name"])))[:limit]
        results.append({
            "file": fn,
            "candidates": [
                {"id": p["id"], "name": p["name"], "vendor": p["vendor"], "score": round(s, 3)}
                for s, p in ranked
            ],
        })
    return results
