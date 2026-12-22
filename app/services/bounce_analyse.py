"""On-demand Analyse bounce: spectrum, width, correlation, clips, BPM, key, sections (librosa).

Browser keeps LUFS / sample peak. Optional deps: requirements-analyse.txt.
Section level is relative dB against the loudest slice, not LUFS.
"""
from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path

from flask import current_app

from ..db import get_db, one

log = logging.getLogger(__name__)

# Low / mid / high band edges (Hz) for a compact balance readout
_LOW_HZ = 250.0
_HIGH_HZ = 4000.0
# Finer bands for chat / Audio tab. Edges are Hz; last band runs to Nyquist.
_BANDS = (
    ("sub", 0.0, 60.0),
    ("bass", 60.0, 250.0),
    ("low_mid", 250.0, 500.0),
    ("mid", 500.0, 2000.0),
    ("presence", 2000.0, 4000.0),
    ("high", 4000.0, 8000.0),
    ("air", 8000.0, 12000.0),
)
_CLIP_LEVEL = 0.999
_SHORT_SECTION_S = 12.0
_MAX_SECTIONS = 12
_TARGET_SECTIONS = 8
MAX_SECONDS = 20 * 60
MAX_BYTES = 800 * 1024 * 1024
_MAX_JOBS = 1
_job_lock = threading.Lock()
_job_queue: list[tuple[object, int]] = []
_job_running = 0
_job_ids: set[int] = set()

# Krumhansl-Kessler key profiles (major / minor), C-rooted
_MAJOR = [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88]
_MINOR = [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17]
_KEY_NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]


def librosa_available() -> bool:
    try:
        import librosa  # noqa: F401
        import numpy  # noqa: F401
        import soundfile  # noqa: F401

        return True
    except ImportError:
        return False


def recover_interrupted() -> None:
    """Pending jobs die with the process. Mark them so the Audio tab does not poll forever."""
    db = get_db()
    db.execute(
        "UPDATE track_audio SET bounce_status='error', bounce_error=?, bounce_progress='', bounce_pct=0 "
        "WHERE bounce_status='pending'",
        ("Analyse was interrupted. Start it again.",),
    )
    db.commit()


def _probe_audio(path: Path) -> tuple[float | None, int]:
    size = path.stat().st_size
    try:
        import soundfile as sf

        info = sf.info(str(path))
        frames = int(info.frames or 0)
        rate = int(info.samplerate or 0)
        if frames > 0 and rate > 0:
            return frames / float(rate), size
    except Exception:
        pass
    return None, size


def check_analysable(path: Path) -> None:
    duration, size = _probe_audio(path)
    if size > MAX_BYTES:
        raise ValueError("That audio file is too large to analyse.")
    if duration is not None and duration > MAX_SECONDS:
        raise ValueError(
            f"That audio file is longer than {MAX_SECONDS // 60} minutes, so it was not analysed."
        )


def schedule_analyse(app, version_id: int) -> None:
    with _job_lock:
        if version_id in _job_ids:
            return
        _job_ids.add(version_id)
        _job_queue.append((app, version_id))
        _pump_jobs()


def _pump_jobs() -> None:
    global _job_running
    while _job_running < _MAX_JOBS and _job_queue:
        app, version_id = _job_queue.pop(0)
        _job_running += 1
        threading.Thread(
            target=_run_job, args=(app, version_id), name=f"bounce-analyse-{version_id}", daemon=True
        ).start()


def _run_job(app, version_id: int) -> None:
    global _job_running
    try:
        with app.app_context():
            try:
                analyse_version(version_id)
            except Exception as e:
                log.exception("bounce analyse failed id=%s", version_id)
                db = get_db()
                db.execute(
                    "UPDATE track_audio SET bounce_status='error', bounce_error=?, bounce_progress='', bounce_pct=0 WHERE id=?",
                    (str(e)[:500], version_id),
                )
                db.commit()
    finally:
        with _job_lock:
            _job_running = max(0, _job_running - 1)
            _job_ids.discard(version_id)
            _pump_jobs()


def start_analyse(version_id: int) -> dict:
    """Mark pending and queue background job. Returns public version fields via caller."""
    if not librosa_available():
        raise ValueError(
            "Analyse bounce needs optional packages — run: pip install -r requirements-analyse.txt"
        )
    row = one("SELECT * FROM track_audio WHERE id = ?", (version_id,))
    if not row:
        raise LookupError("Audio version not found.")
    from .audio_store import playback_path

    path = playback_path(row)
    if not path:
        raise ValueError("Audio file missing on disk.")
    if (row.get("bounce_status") or "") == "pending":
        return row
    check_analysable(path)

    db = get_db()
    db.execute(
        "UPDATE track_audio SET bounce_status='pending', bounce_error='', "
        "bounce_progress='Starting…', bounce_pct=0 WHERE id=?",
        (version_id,),
    )
    db.commit()
    schedule_analyse(current_app._get_current_object(), version_id)
    return one("SELECT * FROM track_audio WHERE id = ?", (version_id,))


def analyse_version(version_id: int) -> None:
    row = one("SELECT * FROM track_audio WHERE id = ?", (version_id,))
    if not row:
        return
    from .audio_store import playback_path

    path = playback_path(row)
    if not path:
        raise ValueError("Audio file missing on disk.")
    check_analysable(path)

    def on_prog(pct: int, label: str) -> None:
        _set_progress(version_id, pct, label)

    track_row = one("SELECT bpm FROM tracks WHERE id = ?", (row["track_id"],))
    track_bpm = track_row["bpm"] if track_row else None
    result = _analyse_file(path, on_progress=on_prog, track_bpm=track_bpm)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    db = get_db()
    db.execute(
        "UPDATE track_audio SET stereo_width=?, stereo_corr=?, spectral_json=?, bands_json=?, "
        "curve_json=?, sections_json=?, clip_count=?, clip_pct=?, est_bpm=?, est_key=?, "
        "bounce_status='ready', bounce_error='', bounce_progress='', bounce_pct=100, "
        "bounce_analysed_at=? WHERE id=?",
        (
            result["stereo_width"],
            result.get("stereo_corr"),
            json.dumps(result["spectral"]),
            json.dumps(result.get("bands") or {}),
            json.dumps(result.get("curve") or {}),
            json.dumps(result.get("sections") or []),
            result.get("clip_count"),
            result.get("clip_pct"),
            result["est_bpm"],
            result["est_key"],
            now,
            version_id,
        ),
    )

    track = one("SELECT id, bpm, musical_key, title, project_id FROM tracks WHERE id = ?", (row["track_id"],))
    applied = []
    if track:
        bpm_empty = track["bpm"] is None or track["bpm"] == 0
        key_empty = not (track.get("musical_key") or "").strip()
        if bpm_empty and result["est_bpm"]:
            db.execute(
                "UPDATE tracks SET bpm=?, updated_at=datetime('now') WHERE id=?",
                (int(round(result["est_bpm"])), track["id"]),
            )
            applied.append(f"BPM {int(round(result['est_bpm']))}")
        if key_empty and result["est_key"]:
            db.execute(
                "UPDATE tracks SET musical_key=?, updated_at=datetime('now') WHERE id=?",
                (result["est_key"], track["id"]),
            )
            applied.append(f"key {result['est_key']}")

    from . import activity

    detail = (
        f"width {result['stereo_width']:.0%}; "
        f"L/M/H {result['spectral']['low']:.0f}/{result['spectral']['mid']:.0f}/{result['spectral']['high']:.0f}%"
    )
    if result.get("stereo_corr") is not None:
        detail += f"; corr {result['stereo_corr']:+.2f}"
    if result.get("clip_count"):
        detail += f"; clips {result['clip_count']}"
    if applied:
        detail += "; filled " + ", ".join(applied)
    activity.log(
        "audio",
        "Analysed bounce",
        row["label"] or row["original_name"] or "Audio",
        detail,
        f"/projects/{track['project_id'] or ''}?track={row['track_id']}" if track else "",
    )
    db.commit()


def _set_progress(version_id: int, pct: int, label: str) -> None:
    db = get_db()
    db.execute(
        "UPDATE track_audio SET bounce_pct=?, bounce_progress=?, bounce_status='pending' WHERE id=?",
        (max(0, min(99, int(pct))), (label or "")[:120], version_id),
    )
    db.commit()


def _analyse_file(path: Path, on_progress=None, track_bpm=None) -> dict:
    import librosa
    import numpy as np

    def prog(pct: int, label: str) -> None:
        if on_progress:
            on_progress(pct, label)

    # Full file. WAV/FLAC decode is the slow part — report % while reading.
    prog(1, "Loading audio…")
    y, sr, clip_count, clip_pct = _load_audio(
        path, 22050, on_load=lambda frac: prog(int(1 + 54 * frac), f"Loading audio… {int(100 * frac)}%")
    )
    stereo_corr = 1.0
    if y.ndim == 1:
        left = right = y
        y_mono = y
        stereo_width = 0.0
    else:
        # librosa returns (channels, samples)
        if y.shape[0] == 1:
            left = right = y[0]
            y_mono = y[0]
            stereo_width = 0.0
        else:
            left, right = y[0], y[1]
            y_mono = librosa.to_mono(y)
            prog(56, "Stereo width…")
            stereo_width = _stereo_width(left, right)
            stereo_corr = _stereo_corr(left, right)

    if y.ndim == 1 or (y.ndim == 2 and y.shape[0] == 1):
        prog(56, "Stereo width…")

    prog(60, "Spectral balance…")
    # One STFT for both band energy and key (full track, coarser hop so key does not stall).
    mag = _magnitude_stft(y_mono)
    spectral = _spectral_balance_from_mag(mag, sr)
    bands = _band_shares_from_mag(mag, sr)
    curve = _curve_from_mag(mag, sr)
    prog(75, "Estimating BPM…")
    est_bpm = _estimate_bpm(y_mono, sr)
    prog(88, "Estimating key…")
    est_key = _estimate_key_from_mag(mag, sr)
    prog(93, "Measuring sections…")
    slice_bpm = _usable_bpm(track_bpm) or est_bpm
    sections = _analyse_sections(left, right, y_mono, sr, slice_bpm)
    prog(98, "Saving…")

    return {
        "stereo_width": round(float(stereo_width), 3),
        "stereo_corr": round(float(stereo_corr), 3) if stereo_corr is not None else None,
        "spectral": spectral,
        "bands": bands,
        "curve": curve,
        "clip_count": int(clip_count),
        "clip_pct": clip_pct,
        "est_bpm": round(float(est_bpm), 1) if est_bpm else None,
        "est_key": est_key or "",
        "sections": sections,
    }


def _load_audio(path: Path, target_sr: int, on_load=None):
    """Load full stereo/mono audio. Chunked soundfile read when possible (WAV/FLAC)."""
    import numpy as np

    try:
        import soundfile as sf
        import librosa

        info = sf.info(str(path))
        frames = int(info.frames or 0)
        orig_sr = int(info.samplerate)
        block = max(orig_sr, 65536)
        parts = []
        read = 0
        with sf.SoundFile(str(path)) as fh:
            while True:
                data = fh.read(block, dtype="float32", always_2d=True)
                if data.size == 0:
                    break
                parts.append(data)
                read += data.shape[0]
                if on_load and frames > 0:
                    on_load(min(1.0, read / frames))
        if not parts:
            raise ValueError("Empty audio file.")
        audio = np.concatenate(parts, axis=0)  # (n, ch)
        y = audio.T
        if orig_sr != target_sr:
            if on_load:
                on_load(1.0)
            y = librosa.resample(y, orig_sr=orig_sr, target_sr=target_sr, axis=-1)
        clip_count, clip_pct = _clip_stats(audio)
        if y.shape[0] == 1:
            return y[0], target_sr, clip_count, clip_pct
        return y, target_sr, clip_count, clip_pct
    except Exception:
        import librosa

        y, sr = librosa.load(str(path), sr=target_sr, mono=False)
        if on_load:
            on_load(1.0)
        clip_count, clip_pct = _clip_stats(y)
        return y, sr, clip_count, clip_pct


def _stereo_width(left, right) -> float:
    import numpy as np

    n = min(len(left), len(right))
    if n < 256:
        return 0.0
    l = left[:n].astype(np.float64)
    r = right[:n].astype(np.float64)
    # Mid/side energy: width ≈ side / (mid + side)
    mid = (l + r) * 0.5
    side = (l - r) * 0.5
    em = float(np.mean(mid * mid))
    es = float(np.mean(side * side))
    denom = em + es
    if denom <= 1e-12:
        return 0.0
    return max(0.0, min(1.0, es / denom))


def _stereo_corr(left, right) -> float:
    import numpy as np

    n = min(len(left), len(right))
    if n < 256:
        return 1.0
    l = left[:n].astype(np.float64)
    r = right[:n].astype(np.float64)
    l = l - float(np.mean(l))
    r = r - float(np.mean(r))
    denom = float(np.sqrt(np.sum(l * l) * np.sum(r * r)))
    if denom <= 1e-12:
        return 1.0
    return max(-1.0, min(1.0, float(np.sum(l * r) / denom)))


def _clip_stats(samples) -> tuple[int, float]:
    import numpy as np

    a = np.asarray(samples)
    if a.size == 0:
        return 0, 0.0
    n = int(np.sum(np.abs(a) >= _CLIP_LEVEL))
    return n, round(100.0 * n / float(a.size), 4)


_STFT_NFFT = 2048
_STFT_HOP = 2048  # full-track stats; default hop 512 is ~4× more frames and stalls key on long WAVs


def _magnitude_stft(y):
    import librosa
    import numpy as np

    return np.abs(librosa.stft(y, n_fft=_STFT_NFFT, hop_length=_STFT_HOP))


def _spectral_balance_from_mag(mag, sr: int) -> dict:
    import librosa
    import numpy as np

    power = mag ** 2
    freqs = librosa.fft_frequencies(sr=sr, n_fft=_STFT_NFFT)
    total = float(np.sum(power)) + 1e-12
    low = float(np.sum(power[freqs < _LOW_HZ])) / total * 100.0
    high = float(np.sum(power[freqs >= _HIGH_HZ])) / total * 100.0
    mid = max(0.0, 100.0 - low - high)
    return {
        "low": round(low, 1),
        "mid": round(mid, 1),
        "high": round(high, 1),
    }


def _band_shares_from_mag(mag, sr: int) -> dict:
    import librosa
    import numpy as np

    power = mag ** 2
    freqs = librosa.fft_frequencies(sr=sr, n_fft=_STFT_NFFT)
    total = float(np.sum(power)) + 1e-12
    nyquist = sr / 2.0
    out = {}
    for i, (name, lo, hi) in enumerate(_BANDS):
        hi_edge = nyquist + 1.0 if i == len(_BANDS) - 1 else hi
        share = float(np.sum(power[(freqs >= lo) & (freqs < hi_edge)])) / total * 100.0
        out[name] = round(share, 1)
    return out


# Log-spaced mean-power curve. Whole-song curve feeds the Audio tab; section curves are a reduced spectrogram.
_CURVE_BINS = 48
_SECTION_CURVE_BINS = 16
_CURVE_FMIN = 30.0
_CURVE_FMAX = 16000.0


def _curve_from_mag(mag, sr: int, bins: int | None = None) -> dict:
    import librosa
    import numpy as np

    n_bins = int(bins or _CURVE_BINS)
    power = np.mean(mag ** 2, axis=1)
    freqs = librosa.fft_frequencies(sr=sr, n_fft=_STFT_NFFT)
    fmax = min(_CURVE_FMAX, float(sr) / 2.0 * 0.98)
    edges = np.geomspace(_CURVE_FMIN, fmax, n_bins + 1)
    # Log bins below ~100 Hz are narrower than one FFT bin; interpolate so empty
    # bins do not drop to the noise floor and sawtooth the low end.
    centers = np.sqrt(edges[:-1] * edges[1:])
    sampled = np.interp(centers, freqs, power)
    db = [10.0 * float(np.log10(float(p) + 1e-20)) for p in sampled]
    peak = max(db) if db else 0.0
    return {
        "fmin": _CURVE_FMIN,
        "fmax": round(fmax, 1),
        "db": [round(v - peak, 2) for v in db],
    }


def _usable_bpm(bpm) -> float | None:
    try:
        t = float(bpm)
    except (TypeError, ValueError):
        return None
    if t < 40 or t > 240:
        return None
    return t


def section_ranges(duration: float, bpm: float | None) -> list[tuple[float, float]]:
    """Timed slices. Bar-aligned in 4/4 when BPM is known; otherwise about 8 equal parts."""
    duration = float(duration or 0)
    if duration <= 0:
        return []
    if duration < _SHORT_SECTION_S:
        return [(0.0, round(duration, 3))]
    bpm = _usable_bpm(bpm)
    if bpm:
        bar = 4.0 * 60.0 / bpm
        n16 = duration / (16.0 * bar)
        if n16 > _MAX_SECTIONS:
            bars = 32
        elif n16 < 4:
            bars = 8
        else:
            bars = 16
        step = bars * bar
    else:
        step = duration / float(_TARGET_SECTIONS)
    ranges = []
    t = 0.0
    while t < duration - 1e-4:
        end = min(duration, t + step)
        ranges.append((round(t, 3), round(end, 3)))
        t = end
    return ranges


def _rms_db(samples) -> float:
    import numpy as np

    a = np.asarray(samples, dtype=np.float64)
    if a.size == 0:
        return -120.0
    rms = float(np.sqrt(np.mean(a * a)))
    return 20.0 * float(np.log10(rms + 1e-12))


def _analyse_sections(left, right, y_mono, sr: int, bpm: float | None) -> list[dict]:
    import numpy as np

    n = int(len(y_mono))
    if n <= 0 or sr <= 0:
        return []
    duration = n / float(sr)
    stereo = left is not right
    raw = []
    for start, end in section_ranges(duration, bpm):
        i0 = max(0, min(n, int(round(start * sr))))
        i1 = max(i0 + 1, min(n, int(round(end * sr))))
        sl = left[i0:i1]
        srgt = right[i0:i1]
        mono = y_mono[i0:i1]
        if stereo:
            width = _stereo_width(sl, srgt)
            corr = _stereo_corr(sl, srgt)
            clips, _pct = _clip_stats(np.stack([sl, srgt], axis=0))
        else:
            width = 0.0
            corr = 1.0
            clips, _pct = _clip_stats(mono)
        bands = {}
        curve = {}
        if len(mono) >= 32:
            mag = _magnitude_stft(mono)
            bands = _band_shares_from_mag(mag, sr)
            curve = _curve_from_mag(mag, sr, bins=_SECTION_CURVE_BINS)
        raw.append({
            "start": start,
            "end": end,
            "rms_db": _rms_db(mono),
            "stereo_width": round(float(width), 3),
            "stereo_corr": round(float(corr), 3),
            "bands": bands,
            "curve": curve,
            "clip_count": int(clips),
        })
    loudest = max((s["rms_db"] for s in raw), default=0.0)
    out = []
    for s in raw:
        out.append({
            "start": s["start"],
            "end": s["end"],
            "level_db": round(float(s["rms_db"] - loudest), 2),
            "stereo_width": s["stereo_width"],
            "stereo_corr": s["stereo_corr"],
            "bands": s["bands"],
            "curve": s["curve"],
            "clip_count": s["clip_count"],
        })
    return out


def _estimate_bpm(y, sr: int) -> float | None:
    import librosa
    import numpy as np

    try:
        tempo, _beats = librosa.beat.beat_track(y=y, sr=sr)
        t = float(np.atleast_1d(tempo)[0])
        if t < 40 or t > 240:
            return None
        return t
    except Exception:
        return None


def _estimate_key_from_mag(mag, sr: int) -> str:
    import librosa
    import numpy as np

    try:
        chroma = librosa.feature.chroma_stft(
            S=mag, sr=sr, n_fft=_STFT_NFFT, hop_length=_STFT_HOP
        )
        chroma_mean = np.mean(chroma, axis=1)
        if float(np.sum(chroma_mean)) <= 1e-9:
            return ""
        best_name = ""
        best_score = -1e9
        for i in range(12):
            maj = np.roll(_MAJOR, i)
            minor = np.roll(_MINOR, i)
            s_maj = float(np.corrcoef(chroma_mean, maj)[0, 1])
            s_min = float(np.corrcoef(chroma_mean, minor)[0, 1])
            if s_maj > best_score:
                best_score = s_maj
                best_name = f"{_KEY_NAMES[i]} major"
            if s_min > best_score:
                best_score = s_min
                best_name = f"{_KEY_NAMES[i]} minor"
        if best_score < 0.25 or best_score != best_score:  # NaN
            return ""
        return best_name
    except Exception:
        return ""
