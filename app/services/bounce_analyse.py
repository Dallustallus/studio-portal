"""On-demand Analyse bounce: spectral balance, stereo width, BPM, key (librosa).

Browser keeps LUFS / sample peak. Optional deps: requirements-analyse.txt.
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


def schedule_analyse(app, version_id: int) -> None:
    def run():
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

    threading.Thread(target=run, name=f"bounce-analyse-{version_id}", daemon=True).start()


def start_analyse(version_id: int) -> dict:
    """Mark pending and queue background job. Returns public version fields via caller."""
    if not librosa_available():
        raise ValueError(
            "Analyse bounce needs optional packages — run: pip install -r requirements-analyse.txt"
        )
    row = one("SELECT * FROM track_audio WHERE id = ?", (version_id,))
    if not row:
        raise LookupError("Audio version not found.")
    path = Path(current_app.config["UPLOAD_DIR"]) / "tracks" / row["filename"]
    if not path.is_file():
        raise ValueError("Audio file missing on disk.")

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
    path = Path(current_app.config["UPLOAD_DIR"]) / "tracks" / row["filename"]
    if not path.is_file():
        raise ValueError("Audio file missing on disk.")

    def on_prog(pct: int, label: str) -> None:
        _set_progress(version_id, pct, label)

    result = _analyse_file(path, on_progress=on_prog)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    db = get_db()
    db.execute(
        "UPDATE track_audio SET stereo_width=?, spectral_json=?, est_bpm=?, est_key=?, "
        "bounce_status='ready', bounce_error='', bounce_progress='', bounce_pct=100, "
        "bounce_analysed_at=? WHERE id=?",
        (
            result["stereo_width"],
            json.dumps(result["spectral"]),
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


def _analyse_file(path: Path, on_progress=None) -> dict:
    import librosa
    import numpy as np

    def prog(pct: int, label: str) -> None:
        if on_progress:
            on_progress(pct, label)

    # Full file. WAV/FLAC decode is the slow part — report % while reading.
    prog(1, "Loading audio…")
    y, sr = _load_audio(path, 22050, on_load=lambda frac: prog(int(1 + 54 * frac), f"Loading audio… {int(100 * frac)}%"))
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

    if y.ndim == 1 or (y.ndim == 2 and y.shape[0] == 1):
        prog(56, "Stereo width…")

    prog(60, "Spectral balance…")
    # One STFT for both band energy and key (full track, coarser hop so key does not stall).
    mag = _magnitude_stft(y_mono)
    spectral = _spectral_balance_from_mag(mag, sr)
    prog(75, "Estimating BPM…")
    est_bpm = _estimate_bpm(y_mono, sr)
    prog(90, "Estimating key…")
    est_key = _estimate_key_from_mag(mag, sr)
    prog(98, "Saving…")

    return {
        "stereo_width": round(float(stereo_width), 3),
        "spectral": spectral,
        "est_bpm": round(float(est_bpm), 1) if est_bpm else None,
        "est_key": est_key or "",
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
        if y.shape[0] == 1:
            return y[0], target_sr
        return y, target_sr
    except Exception:
        import librosa

        y, sr = librosa.load(str(path), sr=target_sr, mono=False)
        if on_load:
            on_load(1.0)
        return y, sr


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
