"""Deterministic A/B comparison of two analysed bounces. Deltas are B minus A."""
from __future__ import annotations

import json
import math

_BANDS = (
    ("sub", "sub"),
    ("bass", "bass"),
    ("low_mid", "low-mid"),
    ("mid", "mid"),
    ("presence", "presence"),
    ("high", "high"),
    ("air", "air"),
)
_LUFS_FLAG = 1.0
_PEAK_FLAG = 1.0
_WIDTH_FLAG = 0.03
_CORR_FLAG = 0.05
_BAND_FLAG = 3.0
_SPECTRUM_FLAG = 3.0
_SECTION_LEVEL_FLAG = 2.0
_SECTION_OVERLAP_S = 4.0


def _num(value):
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _json_obj(raw):
    if isinstance(raw, dict):
        return raw
    text = (raw or "").strip() if isinstance(raw, str) else ""
    if not text:
        return {}
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _json_list(raw):
    if isinstance(raw, list):
        return raw
    text = (raw or "").strip() if isinstance(raw, str) else ""
    if not text:
        return []
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def _delta(b, a):
    if a is None or b is None:
        return None
    return float(b) - float(a)


def _curve_centers(fmin: float, fmax: float, n: int) -> list[float]:
    if n <= 0 or fmin <= 0 or fmax <= fmin:
        return []
    ratio = (fmax / fmin) ** (1.0 / n)
    centers = []
    lo = fmin
    for _ in range(n):
        hi = lo * ratio
        centers.append(math.sqrt(lo * hi))
        lo = hi
    return centers


def _curve_delta(a_curve: dict, b_curve: dict) -> dict | None:
    a_db = a_curve.get("db") if isinstance(a_curve, dict) else None
    b_db = b_curve.get("db") if isinstance(b_curve, dict) else None
    if not isinstance(a_db, list) or not isinstance(b_db, list):
        return None
    if len(a_db) < 8 or len(a_db) != len(b_db):
        return None
    try:
        deltas = [float(b) - float(a) for a, b in zip(a_db, b_db)]
        fmin = float(a_curve.get("fmin") or b_curve.get("fmin") or 30.0)
        fmax = float(a_curve.get("fmax") or b_curve.get("fmax") or 16000.0)
    except (TypeError, ValueError):
        return None
    centers = _curve_centers(fmin, fmax, len(deltas))
    peak_i = max(range(len(deltas)), key=lambda i: abs(deltas[i]))
    return {
        "fmin": fmin,
        "fmax": fmax,
        "db": [round(v, 2) for v in deltas],
        "largest_hz": round(centers[peak_i], 1) if centers else None,
        "largest_db": round(deltas[peak_i], 2),
    }


def _pair_sections(a_secs: list, b_secs: list) -> list[tuple[dict, dict]]:
    used = set()
    pairs = []
    for sa in a_secs:
        if not isinstance(sa, dict):
            continue
        a0 = _num(sa.get("start")) or 0.0
        a1 = _num(sa.get("end")) or a0
        best_i = None
        best_ov = 0.0
        for i, sb in enumerate(b_secs):
            if i in used or not isinstance(sb, dict):
                continue
            b0 = _num(sb.get("start")) or 0.0
            b1 = _num(sb.get("end")) or b0
            overlap = min(a1, b1) - max(a0, b0)
            if overlap > best_ov:
                best_ov = overlap
                best_i = i
        if best_i is None or best_ov < _SECTION_OVERLAP_S:
            continue
        used.add(best_i)
        pairs.append((sa, b_secs[best_i]))
    need = max(1, (len([s for s in a_secs if isinstance(s, dict)]) + 1) // 2)
    if len(pairs) < need:
        return []
    return pairs


def _signed(value: float, digits: int, unit: str = "") -> str:
    text = f"{value:+.{digits}f}"
    return text + unit


def compare_rows(a: dict, b: dict) -> dict:
    """Compare two track_audio rows. Positive deltas mean B is higher than A."""
    a_ready = (a.get("bounce_status") or "") == "ready"
    b_ready = (b.get("bounce_status") or "") == "ready"
    out = {
        "a": {"id": a.get("id"), "label": a.get("label") or "A"},
        "b": {"id": b.get("id"), "label": b.get("label") or "B"},
        "ready": bool(a_ready and b_ready),
        "deltas": {},
        "spectrum": None,
        "sections": [],
        "sections_aligned": False,
        "flags": [],
        "summary": "",
    }
    a_lufs, b_lufs = _num(a.get("lufs")), _num(b.get("lufs"))
    a_peak, b_peak = _num(a.get("peak_db")), _num(b.get("peak_db"))
    a_plr = (a_peak - a_lufs) if a_peak is not None and a_lufs is not None else None
    b_plr = (b_peak - b_lufs) if b_peak is not None and b_lufs is not None else None
    loud_delta = _delta(b_lufs, a_lufs)
    peak_delta = _delta(b_peak, a_peak)
    matched_peak = None
    if peak_delta is not None and loud_delta is not None:
        # After turning the louder version down to the quieter one's integrated loudness.
        matched_peak = peak_delta - loud_delta
    deltas = {
        "lufs": loud_delta,
        "peak_db": peak_delta,
        "matched_peak_db": matched_peak,
        "plr": _delta(b_plr, a_plr),
        "short_term_max": _delta(_num(b.get("short_term_max")), _num(a.get("short_term_max"))),
        "lra": _delta(_num(b.get("lra")), _num(a.get("lra"))),
        "stereo_width": _delta(_num(b.get("stereo_width")), _num(a.get("stereo_width"))),
        "stereo_corr": _delta(_num(b.get("stereo_corr")), _num(a.get("stereo_corr"))),
        "clip_count": _delta(_num(b.get("clip_count")), _num(a.get("clip_count"))),
        "bands": {},
    }
    if not out["ready"]:
        out["deltas"] = {
            key: (round(val, 3) if isinstance(val, float) else val)
            for key, val in deltas.items()
            if key != "bands"
        }
        out["summary"] = _loudness_summary(deltas) or "Analyse both versions to compare measurements."
        if loud_delta is not None and abs(loud_delta) >= _LUFS_FLAG:
            out["flags"] = [f"loudness differs by {abs(loud_delta):.1f} LU"]
        return out
    a_bands = _json_obj(a.get("bands_json") if "bands_json" in a else a.get("bands"))
    b_bands = _json_obj(b.get("bands_json") if "bands_json" in b else b.get("bands"))
    for key, _label in _BANDS:
        deltas["bands"][key] = _delta(_num(b_bands.get(key)), _num(a_bands.get(key)))
    out["deltas"] = {
        key: (round(val, 3) if isinstance(val, float) else val)
        for key, val in deltas.items()
        if key != "bands"
    }
    out["deltas"]["bands"] = {
        key: (round(val, 2) if val is not None else None) for key, val in deltas["bands"].items()
    }

    spectrum = _curve_delta(
        _json_obj(a.get("curve_json") if "curve_json" in a else a.get("curve")),
        _json_obj(b.get("curve_json") if "curve_json" in b else b.get("curve")),
    )
    out["spectrum"] = spectrum

    a_secs = _json_list(a.get("sections_json") if "sections_json" in a else a.get("sections"))
    b_secs = _json_list(b.get("sections_json") if "sections_json" in b else b.get("sections"))
    pairs = _pair_sections(a_secs, b_secs)
    out["sections_aligned"] = bool(pairs)
    for sa, sb in pairs:
        a_sbands = sa.get("bands") if isinstance(sa.get("bands"), dict) else {}
        b_sbands = sb.get("bands") if isinstance(sb.get("bands"), dict) else {}
        sec = {
            "start": round(_num(sa.get("start")) or 0.0, 3),
            "end": round(_num(sa.get("end")) or 0.0, 3),
            "level_db": _delta(_num(sb.get("level_db")), _num(sa.get("level_db"))),
            "stereo_width": _delta(_num(sb.get("stereo_width")), _num(sa.get("stereo_width"))),
            "stereo_corr": _delta(_num(sb.get("stereo_corr")), _num(sa.get("stereo_corr"))),
            "bands": {
                key: _delta(_num(b_sbands.get(key)), _num(a_sbands.get(key))) for key, _ in _BANDS
            },
        }
        sec_spec = _curve_delta(
            sa.get("curve") if isinstance(sa.get("curve"), dict) else {},
            sb.get("curve") if isinstance(sb.get("curve"), dict) else {},
        )
        if sec_spec:
            sec["largest_hz"] = sec_spec["largest_hz"]
            sec["largest_db"] = sec_spec["largest_db"]
        out["sections"].append(sec)

    flags = []
    if deltas["lufs"] is not None and abs(deltas["lufs"]) >= _LUFS_FLAG:
        flags.append(f"loudness differs by {abs(deltas['lufs']):.1f} LU; match loudness before judging tone")
    if deltas["lra"] is not None and abs(deltas["lra"]) >= 1.0:
        flags.append(f"loudness range differs by {abs(deltas['lra']):.1f} LU")
    if deltas["peak_db"] is not None and abs(deltas["peak_db"]) >= _PEAK_FLAG:
        flags.append(f"sample peak differs by {abs(deltas['peak_db']):.1f} dB")
    if deltas["stereo_width"] is not None and abs(deltas["stereo_width"]) >= _WIDTH_FLAG:
        flags.append(f"stereo width differs by {abs(deltas['stereo_width']) * 100:.0f} points")
    if deltas["stereo_corr"] is not None and abs(deltas["stereo_corr"]) >= _CORR_FLAG:
        flags.append(f"correlation differs by {abs(deltas['stereo_corr']):.2f}")
    if deltas["clip_count"] is not None and deltas["clip_count"] != 0:
        flags.append(f"clip count differs by {deltas['clip_count']:+.0f}")
    band_hits = [
        (label, deltas["bands"][key])
        for key, label in _BANDS
        if deltas["bands"].get(key) is not None and abs(deltas["bands"][key]) >= _BAND_FLAG
    ]
    band_hits.sort(key=lambda item: abs(item[1]), reverse=True)
    for label, val in band_hits[:3]:
        flags.append(f"{label} share differs by {val:+.0f} points")
    if spectrum and spectrum.get("largest_db") is not None and abs(spectrum["largest_db"]) >= _SPECTRUM_FLAG:
        flags.append(
            f"spectrum differs most around {spectrum['largest_hz']:.0f} Hz ({spectrum['largest_db']:+.1f} dB)"
        )
    for sec in out["sections"]:
        if sec.get("level_db") is not None and abs(sec["level_db"]) >= _SECTION_LEVEL_FLAG:
            flags.append(
                f"section {sec['start']:.0f}–{sec['end']:.0f}s relative level differs by {sec['level_db']:+.1f} dB"
            )
            break
    out["flags"] = flags
    out["summary"] = _summary_line(out)
    return out


def _loudness_summary(deltas: dict) -> str:
    bits = []
    if deltas.get("lufs") is not None:
        bits.append(f"loudness {deltas['lufs']:+.1f} LU")
    if deltas.get("lra") is not None:
        bits.append(f"LRA {deltas['lra']:+.1f} LU")
    if deltas.get("matched_peak_db") is not None and deltas.get("lufs") is not None and abs(deltas["lufs"]) >= 0.15:
        bits.append(f"matched peak {deltas['matched_peak_db']:+.1f} dB")
    if not bits:
        return ""
    return "B − A: " + " · ".join(bits)


def _summary_line(cmp: dict) -> str:
    if not cmp.get("ready"):
        return _loudness_summary(cmp.get("deltas") or {}) or "Analyse both versions to compare measurements."
    deltas = cmp.get("deltas") or {}
    bits = []
    loud = _loudness_summary(deltas)
    if loud:
        bits.append(loud.replace("B − A: ", ""))
    width = deltas.get("stereo_width")
    if width is not None:
        bits.append(f"width {width * 100:+.0f} pts")
    corr = deltas.get("stereo_corr")
    if corr is not None:
        bits.append(f"corr {corr:+.2f}")
    bands = deltas.get("bands") or {}
    band_bits = [
        (label, bands.get(key))
        for key, label in _BANDS
        if bands.get(key) is not None
    ]
    if band_bits:
        label, val = max(band_bits, key=lambda item: abs(item[1]))
        if abs(val) >= 1:
            bits.append(f"{label} {val:+.0f} pts")
    spectrum = cmp.get("spectrum") or {}
    if spectrum.get("largest_hz") is not None and spectrum.get("largest_db") is not None:
        hz = spectrum["largest_hz"]
        hz_txt = f"{hz / 1000:.1f} kHz" if hz >= 1000 else f"{hz:.0f} Hz"
        bits.append(f"{hz_txt} {spectrum['largest_db']:+.1f} dB")
    if not bits:
        return "B − A: measurements are close."
    return "B − A: " + " · ".join(bits)


def chat_lines(cmp: dict) -> list[str]:
    """Prompt lines for Producer chat. Describes measured change only."""
    a_label = (cmp.get("a") or {}).get("label") or "A"
    b_label = (cmp.get("b") or {}).get("label") or "B"
    lines = [
        f"A/B comparison: A is {a_label}; B is {b_label}. Deltas are B minus A.",
    ]
    deltas = cmp.get("deltas") or {}
    if not cmp.get("ready"):
        bits = []
        if deltas.get("lufs") is not None:
            bits.append(f"loudness {_signed(deltas['lufs'], 1, ' LU')}")
        if deltas.get("lra") is not None:
            bits.append(f"loudness range {_signed(deltas['lra'], 1, ' LU')}")
        if deltas.get("matched_peak_db") is not None:
            bits.append(f"sample peak after matching loudness {_signed(deltas['matched_peak_db'], 1, ' dB')}")
        if bits:
            lines.append("Loudness deltas: " + "; ".join(bits))
        lines.append("Both versions need Analyse bounce before spectrum, width and section measurements can be compared.")
        if deltas.get("lufs") is not None and abs(deltas["lufs"]) >= 1.0:
            lines.append("Loudness differs. Match loudness before judging tone. A louder file is not an improvement by itself.")
        return lines
    bits = []
    if deltas.get("lufs") is not None:
        bits.append(f"loudness {_signed(deltas['lufs'], 1, ' LU')}")
    if deltas.get("peak_db") is not None:
        bits.append(f"sample peak {_signed(deltas['peak_db'], 1, ' dB')}")
    if deltas.get("plr") is not None:
        bits.append(f"crest/PLR {_signed(deltas['plr'], 1, ' dB')}")
    if deltas.get("short_term_max") is not None:
        bits.append(f"max short-term {_signed(deltas['short_term_max'], 1, ' LU')}")
    if deltas.get("lra") is not None:
        bits.append(f"loudness range {_signed(deltas['lra'], 1, ' LU')}")
    if deltas.get("matched_peak_db") is not None:
        bits.append(f"sample peak after matching loudness {_signed(deltas['matched_peak_db'], 1, ' dB')}")
    if deltas.get("stereo_width") is not None:
        bits.append(f"stereo width {_signed(deltas['stereo_width'] * 100, 1, ' points')}")
    if deltas.get("stereo_corr") is not None:
        bits.append(f"correlation {_signed(deltas['stereo_corr'], 2)}")
    if deltas.get("clip_count") is not None:
        bits.append(f"clipped samples {_signed(deltas['clip_count'], 0)}")
    if bits:
        lines.append("Whole-song deltas: " + "; ".join(bits))
    bands = deltas.get("bands") or {}
    band_bits = [
        f"{label} {_signed(bands[key], 1)}"
        for key, label in _BANDS
        if bands.get(key) is not None
    ]
    if band_bits:
        lines.append("7-band share deltas, percentage points: " + ", ".join(band_bits))
    spectrum = cmp.get("spectrum")
    if spectrum and spectrum.get("db"):
        centers = _curve_centers(spectrum["fmin"], spectrum["fmax"], len(spectrum["db"]))
        parts = [
            f"{hz:.0f}Hz {val:+.1f}"
            for hz, val in zip(centers, spectrum["db"])
        ]
        lines.append(
            "Spectrum delta, dB, both curves peak-scaled so this is tone rather than loudness: "
            + ", ".join(parts)
        )
    if cmp.get("sections_aligned"):
        for sec in cmp.get("sections") or []:
            line = f"Section delta {sec['start']:.1f}–{sec['end']:.1f}s"
            if sec.get("level_db") is not None:
                line += f": relative level {_signed(sec['level_db'], 1, ' dB')}"
            if sec.get("stereo_width") is not None:
                line += f"; width {_signed(sec['stereo_width'] * 100, 1, ' points')}"
            if sec.get("stereo_corr") is not None:
                line += f"; corr {_signed(sec['stereo_corr'], 2)}"
            sec_bands = sec.get("bands") or {}
            band_txt = [
                f"{_signed(sec_bands[key], 0)}"
                for key, _label in _BANDS
                if sec_bands.get(key) is not None
            ]
            if band_txt:
                line += "; 7-band " + "/".join(band_txt)
            if sec.get("largest_hz") is not None and sec.get("largest_db") is not None:
                line += f"; largest tone change {sec['largest_hz']:.0f} Hz {_signed(sec['largest_db'], 1, ' dB')}"
            lines.append(line)
    else:
        lines.append("Section times do not line up closely enough for a section-by-section comparison.")
    if cmp.get("flags"):
        lines.append("Worth checking by ear: " + "; ".join(cmp["flags"]) + ".")
    lines.append(
        "Comparison notes: these are measured differences, not a ranking. "
        "Louder, wider, brighter, or more bass is a change, not an improvement by itself. "
        "Describe what changed and where to listen. Do not declare either version better. "
        "Section level deltas compare each file’s own relative section levels, not LUFS. "
        "Spectrum deltas compare peak-scaled tone curves. "
        "When loudness differs, use the loudness-matched peak and PLR for the level-matched comparison; "
        "a louder file is not an improvement by itself."
    )
    return lines
