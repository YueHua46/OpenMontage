#!/usr/bin/env python3
"""Analyze BGM tempo, beat grid, downbeats, and energy sections using ffmpeg + numpy.

Enables pro beat-synced editing without extra heavy audio libraries.

Usage:
  python beat_detect.py music_library/technology_digital_clouds.mp3 --start 0 --duration 45 [--out beats.json]
"""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np


def load_mono(path: Path, start: float, duration: float | None, sr: int = 22050) -> np.ndarray:
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
        tmp = Path(tf.name)
    try:
        cmd = ["ffmpeg", "-v", "error", "-y", "-ss", str(start), "-i", str(path)]
        if duration:
            cmd += ["-t", str(duration)]
        cmd += ["-ac", "1", "-ar", str(sr), "-c:a", "pcm_s16le", str(tmp)]
        subprocess.run(cmd, check=True)
        with wave.open(str(tmp), "rb") as w:
            raw = w.readframes(w.getnframes())
        return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    finally:
        tmp.unlink(missing_ok=True)


def analyze_beats(path: Path, start: float = 0.0, duration: float | None = None) -> dict:
    sr = 22050
    hop = 512
    win = 1024
    y = load_mono(path, start, duration, sr=sr)
    total_sec = len(y) / sr
    if len(y) < win * 4:
        return {"file": str(path), "duration": round(total_sec, 2), "bpm": 100.0, "beats": [], "downbeats": []}

    # Frame & compute positive spectral flux (onset strength envelope)
    n_frames = 1 + (len(y) - win) // hop
    window = np.hanning(win).astype(np.float32)
    frames = np.lib.stride_tricks.as_strided(
        y, shape=(n_frames, win), strides=(y.strides[0] * hop, y.strides[0])
    )
    mag = np.abs(np.fft.rfft(frames * window, axis=1))
    # Weight low-mid percussive band (60 Hz - 4000 Hz)
    freqs = np.fft.rfftfreq(win, 1.0 / sr)
    band = (freqs >= 60) & (freqs <= 4000)
    spec = np.log1p(10.0 * mag[:, band])
    flux = np.maximum(0.0, np.diff(spec, axis=0)).mean(axis=1)
    flux = np.concatenate([[0.0], flux])
    # Local mean subtraction for crisp onset peaks
    k = max(3, int(0.35 * sr / hop))
    kernel = np.ones(k) / k
    novelty = np.maximum(0.0, flux - np.convolve(flux, kernel, mode="same"))

    fps = sr / hop
    # Autocorrelation over musical BPM range (72 - 148 BPM)
    min_lag = int(round(fps * 60.0 / 148.0))
    max_lag = int(round(fps * 60.0 / 72.0))
    ac = np.correlate(novelty, novelty, mode="full")[len(novelty) - 1 :]
    if max_lag >= len(ac):
        max_lag = len(ac) - 1
    best_lag = min_lag + int(np.argmax(ac[min_lag : max_lag + 1]))
    period = best_lag / fps
    bpm = 60.0 / period

    # Find optimal phase alignment for beat grid
    best_phase, best_score = 0.0, -1.0
    for step in range(best_lag):
        phase = step / fps
        idxs = np.round(np.arange(phase, total_sec, period) * fps).astype(int)
        idxs = idxs[idxs < len(novelty)]
        score = float(novelty[idxs].mean()) if len(idxs) else 0.0
        if score > best_score:
            best_score, best_phase = score, phase

    beats = [round(float(t), 3) for t in np.arange(best_phase, total_sec, period)]
    # Pick strongest 4-beat bar phase as downbeats
    bar_scores = [
        sum(float(novelty[min(len(novelty) - 1, int(round(beats[i] * fps)))]) for i in range(offset, len(beats), 4))
        for offset in range(min(4, len(beats)))
    ]
    bar_offset = int(np.argmax(bar_scores)) if bar_scores else 0
    downbeats = [beats[i] for i in range(bar_offset, len(beats), 4)]

    # Energy profile in 4-second windows (helps pick best drop/entry point)
    win_s = 4
    energy = []
    for t0 in range(0, int(total_sec), win_s):
        seg = y[t0 * sr : (t0 + win_s) * sr]
        if len(seg) > 0:
            rms = float(np.sqrt(np.mean(seg ** 2)) + 1e-9)
            energy.append({"start": t0, "end": min(round(total_sec, 1), t0 + win_s), "rms_db": round(20 * np.log10(rms), 1)})

    return {
        "file": str(path),
        "start_offset": start,
        "duration": round(total_sec, 2),
        "bpm": round(bpm, 1),
        "beat_interval_s": round(period, 3),
        "beats": beats,
        "downbeats": downbeats,
        "energy_4s": energy,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("audio", type=Path)
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--duration", type=float, default=None)
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()
    result = analyze_beats(args.audio, start=args.start, duration=args.duration)
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
