#!/usr/bin/env python3
"""Enterprise commercial editing & mixing engine for OpenMontage.

Turns an edit.json timeline into a color-harmonized, seamlessly transitioned
HyperFrames workspace + 4-bus broadcast audio mix (ready for render.py).

Run from the OpenMontage repo with its venv:
  python -X utf8 <skill>/scripts/assemble.py --project <id> --edit edit.json [--workspace hyperframes]
  python -X utf8 <skill>/scripts/assemble.py --project <id> --edit edit.json --audio-only out.wav

Key enterprise features (100% backward-compatible with v1 edit.json):
- Real FFmpeg xfade transitions between shots:
    "transition": {"type": "dissolve|fade|dip_white|dip_black|smooth_left|smooth_right|
                            slide_left|slide_right|wipe_left|wipe_right|zoom_in|blur|cut",
                   "duration": 0.28}
- Sub-clip punch-in framing ("crop_zoom": 1.25, "focus": [0.5, 0.5]) and purposeful
  smooth zoom ("ken_burns": {"from": 1.0, "to": 1.22, "cx": 0.45, "cy": 0.62}).
- Unified filmic color grading ("grade": "clean_jp_commercial|crisp_tech|warm_lifestyle|none").
- Per-clip native audio ("audio_mode": "keep|bed|mute") + J-cut / L-cut ("audio_lead", "audio_trail").
- 4-bus broadcast audio mix:
    Bus 1: Voiceover / dialogue (-16 LUFS, supports "effect": "speaker")
    Bus 2: Diegetic Foley / SFX (audible ambient + tactile accents)
    Bus 3: Optional transition sound accents ("transition_sfx")
    Bus 4: Studio BGM from music_library/ with vocal-pocket mid-scoop EQ (-3.5 dB @ 2.4 kHz),
           smooth sidechain ducking under speech, and natural swell in pauses/outro.
- Exact overlap-aware timeline marks ({{<label>.start}}, {{<label>.duration}}, {{<label>.end}})
  so overlays and audio stay frame-locked across transitions.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from tools.tool_registry import registry  # noqa: E402

DEFAULT_W, DEFAULT_H, FPS = 1080, 1920, 30
SPEAKER_FILTER = (
    "highpass=f=340,lowpass=f=3200,"
    "acompressor=threshold=-20dB:ratio=4.5:attack=8:release=100,"
    "aecho=0.8:0.55:95:0.18"
)

XFADE_MAP = {
    "dissolve": "dissolve",
    "fade": "fade",
    "dip_white": "fadewhite",
    "dip_black": "fadeblack",
    "smooth_left": "smoothleft",
    "smooth_right": "smoothright",
    "smooth_up": "smoothup",
    "smooth_down": "smoothdown",
    "slide_left": "slideleft",
    "slide_right": "slideright",
    "slide_up": "slideup",
    "wipe_left": "wipeleft",
    "wipe_right": "wiperight",
    "zoom_in": "zoomin",
    "blur": "hblur",
}

GRADE_FILTERS = {
    "none": "",
    "natural_ugc": "",
    "clean_jp_commercial": "eq=contrast=1.04:brightness=0.01:saturation=1.05:gamma=1.01,unsharp=3:3:0.35:3:3:0.0",
    "crisp_tech": "eq=contrast=1.06:brightness=0.005:saturation=1.02:gamma_b=1.02,unsharp=3:3:0.4:3:3:0.0",
    "warm_lifestyle": "eq=contrast=1.03:brightness=0.015:saturation=1.07:gamma_r=1.02:gamma_b=0.985,unsharp=3:3:0.3:3:3:0.0",
}


def q(x: float) -> float:
    return round(x * FPS) / FPS


def ff(*args) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)


def has_audio(path: Path) -> bool:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
         "-of", "csv=p=0", str(path)],
        capture_output=True, text=True,
    ).stdout
    return bool(out.strip())


def probe_duration(path: Path) -> float:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        text=True,
    ).strip()
    return float(out) if out else 0.0


def lufs(path: Path, start: float = 0.0, end: float | None = None) -> float:
    cmd = ["ffmpeg", "-hide_banner"]
    if start > 0:
        cmd += ["-ss", str(start)]
    if end is not None and end > start:
        cmd += ["-t", str(round(end - start, 3))]
    cmd += ["-i", str(path), "-vn", "-af", "ebur128", "-f", "null", "-"]
    log = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace").stderr
    found = re.findall(r"I:\s+(-?[\d.]+) LUFS", log)
    return float(found[-1]) if found else -20.0


def resolve_media(proj: Path, raw_path: str) -> Path:
    p = Path(raw_path)
    if p.is_absolute() and p.exists():
        return p
    if (proj / p).exists():
        return proj / p
    if p.exists():
        return p
    if (Path("music_library") / p.name).exists():
        return Path("music_library") / p.name
    return proj / p


def parse_transition(seg: dict) -> tuple[str, float]:
    tr = seg.get("transition")
    if not tr:
        return "cut", 0.0
    if isinstance(tr, str):
        t = tr.strip().lower()
        return ("cut", 0.0) if t == "cut" else (t, 0.28)
    t = str(tr.get("type", "cut")).strip().lower()
    d = float(tr.get("duration", 0.28)) if t != "cut" else 0.0
    return t, max(0.0, d)


def compute_timeline(edit: dict, source: Path) -> tuple[list[dict], list[dict], dict[str, dict], float, bool]:
    """Compute exact frame-aligned shot starts accounting for xfade transition overlaps."""
    t = 0.0
    pictures: list[dict] = []
    sounds: list[dict] = []
    marks: dict[str, dict] = {}
    has_insert = any("insert" in seg for seg in edit["segments"])
    has_transitions = any(parse_transition(seg)[0] != "cut" for seg in edit["segments"])
    use_master = (not has_insert) and bool(edit.get("master_bake", has_transitions or bool(edit.get("grade"))))

    for n, seg in enumerate(edit["segments"], 1):
        if "clip" in seg:
            speed = float(seg.get("speed", 1.0))
            if speed < 0.92:
                print(f"[WARN] segment '{seg.get('label', seg['clip'])}' uses speed={speed:.2f} (<0.92); avoid sluggish slow-mo.", file=sys.stderr)
            src_dur = float(seg["out"]) - float(seg["in"])
            d = q(src_dur / speed)
            tr_type, tr_dur = parse_transition(seg)
            overlap = 0.0
            if use_master and pictures and tr_type != "cut" and tr_dur > 0:
                prev_d = pictures[-1]["duration"]
                overlap = q(min(tr_dur, max(0.06, min(prev_d, d) * 0.4)))
                t = q(max(0.0, t - overlap))
            name = f"p{n:02d}_{seg['clip']}.mp4"
            pic = {
                "name": name,
                "clip": seg["clip"],
                "in": float(seg["in"]),
                "src_duration": src_dur,
                "duration": d,
                "speed": speed,
                "start": t,
                "fit": seg.get("fit", "cover"),
                "crop_zoom": float(seg.get("crop_zoom", 1.0)),
                "focus": seg.get("focus", [0.5, 0.5]),
                "ken_burns": seg.get("ken_burns"),
                "transition_type": tr_type if overlap > 0 else "cut",
                "transition_duration": overlap,
                "label": seg.get("label", seg["clip"]),
            }
            pictures.append(pic)

            # Native clip audio with per-clip audio_mode + J-cut/L-cut support
            default_mode = "keep" if edit.get("clip_audio", True) else "mute"
            if seg.get("mute"):
                audio_mode = "mute"
            else:
                audio_mode = str(seg.get("audio_mode", default_mode)).lower()
            clip_path = source / f"{seg['clip']}.mp4"
            if audio_mode != "mute" and clip_path.is_file() and has_audio(clip_path):
                lead = float(seg.get("audio_lead", 0.0))
                trail = float(seg.get("audio_trail", 0.0))
                a_in = max(0.0, float(seg.get("audio_in", seg["in"])) - lead)
                a_out = float(seg.get("audio_out", seg["out"])) + trail
                a_at = max(0.0, t - lead)
                role = "bed" if (audio_mode == "bed" or seg.get("role") == "bed") else "voice"
                sounds.append({
                    "clip": seg["clip"],
                    "in": a_in,
                    "out": a_out,
                    "at": a_at,
                    "role": role,
                    "volume_db": seg.get("audio_volume_db"),
                    "fade_in": float(seg.get("audio_fade_in", 0.15 if role == "bed" else 0.02)),
                    "fade_out": float(seg.get("audio_fade_out", 0.25 if role == "bed" else 0.03)),
                })

            marks.setdefault(pic["label"], {"start": t, "duration": d})
            t = q(t + d)

        if "insert" in seg:
            ins = seg["insert"]
            d = q(float(ins["duration"]))
            marks[ins["id"]] = {"start": t, "duration": d}
            if seg.get("bed"):
                sounds.append({
                    "clip": seg["bed"], "in": 0.0, "out": d, "at": t,
                    "role": "bed", "volume_db": None, "fade_in": 0.15, "fade_out": 0.2,
                })
            t = q(t + d)

    total = q(t)
    marks["total"] = {"start": 0.0, "duration": total}
    return pictures, sounds, marks, total, use_master


def build_audio_mix(
    proj: Path,
    source: Path,
    edit: dict,
    pictures: list[dict],
    sounds: list[dict],
    marks: dict[str, dict],
    total: float,
    temp: Path,
    out_wav: Path,
    speech_lufs: float,
    target_lufs: float,
) -> None:
    """Build 4-bus broadcast audio mix: speech + Foley/SFX + transition ticks + mid-scooped ducked BGM."""
    temp.mkdir(parents=True, exist_ok=True)
    primary_tracks: list[dict] = []
    sfx_tracks: list[dict] = []

    # Bus 1a: Native clip audio (voice or ambient bed)
    for k, s in enumerate(sounds):
        path = source / f"{s['clip']}.mp4"
        if s["volume_db"] is not None:
            gain = float(s["volume_db"])
        elif s["role"] == "bed":
            # Ambient bed clearly audible (e.g. rain/outdoor), normalized to around -22 LUFS
            gain = max(-20.0, min(8.0, (speech_lufs - 7.5) - lufs(path, s["in"], s["out"])))
        else:
            gain = max(-14.0, min(10.0, speech_lufs - lufs(path, s["in"], s["out"])))
        out = temp / f"s{k:02d}.wav"
        ff("-ss", s["in"], "-t", round(s["out"] - s["in"], 3), "-i", path, "-vn",
           "-af", f"volume={gain:.1f}dB", "-ar", 48000, "-ac", 2, out)
        entry = {
            "path": str(out),
            "role": "primary" if s["role"] == "voice" else "sfx",
            "volume": 1.0,
            "start_seconds": s["at"],
            "fade_in_seconds": s["fade_in"],
            "fade_out_seconds": s["fade_out"],
        }
        (primary_tracks if s["role"] == "voice" else sfx_tracks).append(entry)

    # Bus 1b: Extra audio extracted from video clips
    for k, x in enumerate(edit.get("extra_audio", [])):
        path = source / f"{x['clip']}.mp4"
        gain = max(-14.0, min(10.0, speech_lufs - 2.0 - lufs(path, x["in"], x["out"])))
        chain = (SPEAKER_FILTER + "," if x.get("effect") == "speaker" else "") + f"volume={gain:.1f}dB"
        out = temp / f"x{k:02d}.wav"
        ff("-ss", x["in"], "-t", round(x["out"] - x["in"], 3), "-i", path, "-vn",
           "-af", chain, "-ar", 48000, "-ac", 2, out)
        primary_tracks.append({
            "path": str(out), "role": "primary", "volume": 1.0,
            "start_seconds": marks[x["at"]]["start"] + float(x.get("offset", 0.0)),
            "fade_in_seconds": 0.02, "fade_out_seconds": 0.04,
        })

    # Bus 1c: Voiceover files (with optional speaker effect)
    vo_audit: list[dict] = []
    for k, v in enumerate(edit.get("voiceover", [])):
        path = resolve_media(proj, v["file"])
        tempo = float(v.get("tempo", 1.0))
        out = temp / f"vo{k:02d}.wav"
        filters = []
        if tempo != 1.0:
            filters.append(f"atempo={tempo}")
        if v.get("effect") == "speaker":
            filters.append(SPEAKER_FILTER)
        chain = ",".join(filters) if filters else "anull"
        ff("-i", path, "-vn", "-af", chain, "-ar", 48000, "-ac", 2, out)
        target_v = speech_lufs - (2.0 if v.get("effect") == "speaker" else 0.0)
        gain = max(-14.0, min(12.0, target_v - lufs(out, 0, 600)))
        final = temp / f"vo{k:02d}_g.wav"
        ff("-i", out, "-af", f"volume={gain:.1f}dB", final)
        at_start = marks[v["at"]]["start"] if v.get("at") in marks else 0.0
        v_start = max(0.0, at_start + float(v.get("offset", 0.0)))
        v_dur = probe_duration(final)
        vo_audit.append({"id": Path(v["file"]).stem, "start_seconds": v_start, "duration_seconds": v_dur})
        primary_tracks.append({
            "path": str(final), "role": "primary", "volume": 1.0,
            "start_seconds": v_start,
            "fade_in_seconds": 0.02, "fade_out_seconds": 0.05,
        })

    # HARD GUARD: Never allow two primary voiceover/dialogue tracks to overlap or collide!
    min_gap = float(edit.get("min_vo_gap", 0.25))
    vo_timeline = sorted(vo_audit, key=lambda t: t["start_seconds"])
    collisions = []
    print("=== Voiceover Timing Audit ===", file=sys.stderr)
    for idx, cur in enumerate(vo_timeline):
        s0 = cur["start_seconds"]
        e0 = s0 + cur["duration_seconds"]
        gap_str = ""
        if idx > 0:
            prev = vo_timeline[idx - 1]
            prev_e = prev["start_seconds"] + prev["duration_seconds"]
            gap = s0 - prev_e
            gap_str = f" (gap={gap:+.2f}s)"
            if gap < min_gap:
                collisions.append(
                    f"  COLLISION: {prev['id']} ({prev['start_seconds']:.2f}s-{prev_e:.2f}s) "
                    f"-> {cur['id']} ({s0:.2f}s-{e0:.2f}s): gap={gap:+.2f}s < min_vo_gap={min_gap:.2f}s"
                )
        if e0 > total + 0.05:
            collisions.append(
                f"  OVERRUN: {cur['id']} ends at {e0:.2f}s > video total {total:.2f}s"
            )
        print(f"  {cur['id']:16s}: {s0:5.2f}s -> {e0:5.2f}s (dur={cur['duration_seconds']:.2f}s){gap_str}", file=sys.stderr)
    if collisions:
        sys.exit("ABORTED: Voiceover timing error! Fix edit.json before rendering:\n" + "\n".join(collisions))

    # Bus 2: Independent Foley / SFX files (normalized cleanly when target_lufs given, or explicit volume_db)
    for k, fx in enumerate(edit.get("sfx", [])):
        fx_path = resolve_media(proj, fx["file"])
        fx_out = temp / f"sfx{k:02d}.wav"
        fx_args = []
        if fx.get("in") is not None:
            fx_args += ["-ss", str(fx["in"])]
        fx_args += ["-i", fx_path]
        if fx.get("out") is not None:
            fx_dur = float(fx["out"]) - float(fx.get("in") or 0.0)
            fx_args += ["-t", str(round(fx_dur, 3))]
        # Render raw trimmed first if target_lufs requested so rain/doorbell is never buried!
        if fx.get("target_lufs") is not None:
            fx_raw = temp / f"sfx{k:02d}_raw.wav"
            ff(*fx_args, "-vn", "-ar", 48000, "-ac", 2, fx_raw)
            gain = max(-24.0, min(14.0, float(fx["target_lufs"]) - lufs(fx_raw)))
            fx_chain = f"volume={gain:.1f}dB"
            if fx.get("effect") == "speaker":
                fx_chain = f"{SPEAKER_FILTER},{fx_chain}"
            ff("-i", fx_raw, "-af", fx_chain, "-ar", 48000, "-ac", 2, fx_out)
        else:
            fx_vol = float(fx.get("volume_db", -12.0))
            fx_chain = f"volume={fx_vol:.1f}dB"
            if fx.get("effect") == "speaker":
                fx_chain = f"{SPEAKER_FILTER},{fx_chain}"
            ff(*fx_args, "-vn", "-af", fx_chain, "-ar", 48000, "-ac", 2, fx_out)
        at_start = marks[fx["at"]]["start"] if fx.get("at") in marks else 0.0
        target_bus = primary_tracks if fx.get("bus") == "primary" else sfx_tracks
        target_bus.append({
            "path": str(fx_out), "role": "primary" if fx.get("bus") == "primary" else "sfx",
            "volume": 1.0,
            "start_seconds": max(0.0, at_start + float(fx.get("offset", 0.0))),
            "fade_in_seconds": float(fx.get("fade_in", 0.02)),
            "fade_out_seconds": float(fx.get("fade_out", 0.08)),
        })

    # Bus 3: Optional subtle transition accents on non-cut transitions
    tr_sfx_cfg = edit.get("transition_sfx")
    if tr_sfx_cfg and tr_sfx_cfg.get("file"):
        tr_src = resolve_media(proj, tr_sfx_cfg["file"])
        if tr_src.is_file():
            tr_vol = float(tr_sfx_cfg.get("volume_db", -22.0))
            tr_wav = temp / "tr_accent.wav"
            ff("-i", tr_src, "-t", "0.5", "-vn", "-af", f"volume={tr_vol:.1f}dB", "-ar", 48000, "-ac", 2, tr_wav)
            for p in pictures[1:]:
                if p["transition_type"] not in ("cut", "dissolve", "fade"):
                    sfx_tracks.append({
                        "path": str(tr_wav), "role": "sfx", "volume": 1.0,
                        "start_seconds": max(0.0, p["start"] - 0.08),
                        "fade_in_seconds": 0.01, "fade_out_seconds": 0.06,
                    })

    registry.discover()
    mixer = registry.get("audio_mixer")

    def mix_bus(track_list: list[dict], dest: Path) -> bool:
        if not track_list:
            ff("-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", total, "-c:a", "pcm_s16le", dest)
            return False
        r = mixer.execute({"operation": "mix", "tracks": track_list, "output_path": str(dest), "normalize": False})
        if not r.success:
            sys.exit(f"audio_mixer failed: {r.error}")
        return True

    speech_bus = temp / "bus_speech.wav"
    sfx_bus = temp / "bus_sfx.wav"
    has_speech = mix_bus(primary_tracks, speech_bus)
    has_sfx = mix_bus(sfx_tracks, sfx_bus)

    # Combine speech + Foley/SFX into foreground bus
    fg_bus = temp / "bus_fg.wav"
    if has_speech and has_sfx:
        ff("-i", speech_bus, "-i", sfx_bus, "-filter_complex",
           f"[0:a]apad,atrim=0:{total}[s];[1:a]apad,atrim=0:{total}[x];[s][x]amix=inputs=2:duration=first:normalize=0[out]",
           "-map", "[out]", "-ar", 48000, "-ac", 2, "-c:a", "pcm_s16le", fg_bus)
    elif has_speech:
        fg_bus = speech_bus
    else:
        fg_bus = sfx_bus

    raw = fg_bus

    # Bus 4: Studio BGM with vocal-pocket mid-scoop EQ + smooth sidechain ducking
    bgm = edit.get("bgm")
    if bgm and bgm.get("file"):
        bgm_path = resolve_media(proj, bgm["file"])
        bgm_in = float(bgm.get("in", 0.0))
        # Target normalized BGM bed level (~ -27 LUFS before ducking -> clean commercial floor)
        bgm_target_lufs = float(bgm.get("target_lufs", -26.5))
        fade_in = float(bgm.get("fade_in", 0.7))
        fade_out = float(bgm.get("fade_out", 1.8))
        fade_out_start = max(0.0, total - fade_out)

        bgm_trim = temp / "bgm_trim.wav"
        ff("-stream_loop", "-1", "-ss", bgm_in, "-i", bgm_path, "-t", total, "-vn",
           "-ar", 48000, "-ac", 2, "-c:a", "pcm_s16le", bgm_trim)
        if bgm.get("volume_db") is not None:
            bgm_gain = float(bgm["volume_db"])
        else:
            bgm_gain = max(-28.0, min(6.0, bgm_target_lufs - lufs(bgm_trim)))

        # Vocal-pocket EQ: clear sub-45Hz mud, scoop -3.5dB around 2.4kHz where human speech sits
        eq_chain = "highpass=f=45,equalizer=f=2400:t=q:w=1.1:g=-3.5" if bgm.get("vocal_pocket_eq", True) else "anull"
        bgm_bed = temp / "bgm_bed.wav"
        bgm_chain = (
            f"{eq_chain},volume={bgm_gain:.1f}dB,"
            f"afade=t=in:st=0:d={fade_in:.2f},"
            f"afade=t=out:st={fade_out_start:.2f}:d={fade_out:.2f}"
        )
        ff("-i", bgm_trim, "-af", bgm_chain, "-ar", 48000, "-ac", 2, "-c:a", "pcm_s16le", bgm_bed)

        mixed_bgm = temp / "mix_with_bgm.wav"
        if bgm.get("duck", True) and has_speech:
            # Smooth cinema-grade ducking: slow attack (180ms) & long release (1400ms) + mild ratio (2.2)
            # prevents amateur rhythmic "pumping/chopping" between syllables while keeping BGM steady under speech.
            fc = (
                f"[0:a]apad,atrim=0:{total}[fg];"
                f"[1:a]apad,atrim=0:{total}[sc];"
                f"[2:a][sc]sidechaincompress=threshold=0.04:ratio=2.2:attack=180:release=1400:knee=6:makeup=1[bgd];"
                "[fg][bgd]amix=inputs=2:duration=first:normalize=0[out]"
            )
            ff("-i", fg_bus, "-i", speech_bus, "-i", bgm_bed,
               "-filter_complex", fc, "-map", "[out]", "-ar", 48000, "-ac", 2, "-c:a", "pcm_s16le", mixed_bgm)
        else:
            ff("-i", fg_bus, "-i", bgm_bed, "-filter_complex",
               f"[0:a]apad,atrim=0:{total}[fg];[1:a]apad,atrim=0:{total}[bg];[fg][bg]amix=inputs=2:duration=first:normalize=0[out]",
               "-map", "[out]", "-ar", 48000, "-ac", 2, "-c:a", "pcm_s16le", mixed_bgm)
        raw = mixed_bgm

    # Two-pass loudness calibration + broadcast peak limiter (-2 dBFS ceiling)
    gain = target_lufs - lufs(raw, 0, total)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    ff("-i", raw, "-af",
       f"apad,atrim=0:{total},volume={gain:.2f}dB,alimiter=limit=0.79:level=false,aresample=48000",
       "-c:a", "pcm_s16le", out_wav)
    print(f"mix loudness: {lufs(out_wav, 0, total):.1f} LUFS (target {target_lufs})", file=sys.stderr)


def build_video_filter(pic: dict, out_w: int, out_h: int, grade_vf: str, grain: bool = False) -> str:
    parts = []
    if pic["speed"] != 1.0:
        parts.append(f"setpts={1.0 / pic['speed']:.5f}*PTS")

    kb = pic.get("ken_burns")
    if kb and isinstance(kb, dict):
        # Smooth sub-pixel purposeful zoom (only when explicitly requested, e.g. 4MP plate inspect)
        z0 = float(kb.get("from", 1.0))
        z1 = float(kb.get("to", 1.18))
        cx = float(kb.get("cx", 0.5))
        cy = float(kb.get("cy", 0.5))
        n_frames = max(2, int(round(pic["duration"] * FPS)))
        # Resample to target FPS BEFORE zoompan so 24/25fps sources produce exact duration at d=1!
        parts.append(f"fps={FPS},scale={out_w * 2}:{out_h * 2}:force_original_aspect_ratio=increase,crop={out_w * 2}:{out_h * 2}")
        dz = (z1 - z0) / n_frames
        parts.append(
            f"zoompan=z='{z0:.4f}+{dz:.6f}*on':x='(iw-iw/zoom)*{cx:.3f}':y='(ih-ih/zoom)*{cy:.3f}'"
            f":d=1:s={out_w}x{out_h}:fps={FPS}"
        )
    else:
        cz = pic["crop_zoom"]
        if cz > 1.01:
            fx, fy = pic["focus"]
            sw, sh = int(round(out_w * cz)), int(round(out_h * cz))
            ox = int(round((sw - out_w) * max(0.0, min(1.0, float(fx)))))
            oy = int(round((sh - out_h) * max(0.0, min(1.0, float(fy)))))
            parts.append(f"scale={sw}:{sh}:force_original_aspect_ratio=increase,crop={sw}:{sh},crop={out_w}:{out_h}:{ox}:{oy}")
        elif pic["fit"] == "contain":
            parts.append(f"scale={out_w}:{out_h}:force_original_aspect_ratio=decrease,pad={out_w}:{out_h}:(ow-iw)/2:(oh-ih)/2:black")
        else:
            parts.append(f"scale={out_w}:{out_h}:force_original_aspect_ratio=increase,crop={out_w}:{out_h}")
        parts.append(f"fps={FPS}")

    if grade_vf:
        parts.append(grade_vf)
    if grain:
        # Subtle 35mm organic film texture to fuse separate AI shots into one camera & strip plastic look
        parts.append("noise=alls=3:allf=t+u")
    parts.append("format=yuv420p,setsar=1")
    return ",".join(parts)


def bake_master_video(pictures: list[dict], assets: Path, temp: Path, out_master: Path) -> None:
    """Stitch all prepared clips with exact concat (cuts) and frame-accurate FFmpeg xfade transitions."""
    if len(pictures) == 1:
        (temp / pictures[0]["name"]).replace(out_master)
        return
    inputs = []
    actual_durs = []
    for p in pictures:
        clip_f = temp / p["name"]
        inputs += ["-i", str(clip_f)]
        actual_durs.append(probe_duration(clip_f))

    filters = []
    for i in range(len(pictures)):
        filters.append(f"[{i}:v]setpts=PTS-STARTPTS,fps={FPS},settb=1/{FPS * 1000},format=yuv420p[in{i}]")
    prev = "[in0]"
    running_dur = actual_durs[0]
    for i in range(1, len(pictures)):
        p = pictures[i]
        clip_dur = actual_durs[i]
        tr_type = p["transition_type"]
        tr_dur = min(p["transition_duration"], max(0.0, min(running_dur, clip_dur) - 0.08))
        out_lbl = f"[v{i}]"
        if tr_type == "cut" or tr_dur <= 0.04:
            filters.append(f"{prev}[in{i}]concat=n=2:v=1:a=0,settb=1/{FPS * 1000}{out_lbl}")
            running_dur += clip_dur
        else:
            xf = XFADE_MAP.get(tr_type, "dissolve")
            offset = max(0.0, round(running_dur - tr_dur, 4))
            filters.append(f"{prev}[in{i}]xfade=transition={xf}:duration={tr_dur:.4f}:offset={offset:.4f},settb=1/{FPS * 1000}{out_lbl}")
            running_dur += clip_dur - tr_dur
        prev = out_lbl

    ff(*inputs, "-filter_complex", ";".join(filters), "-map", prev,
       "-c:v", "libx264", "-crf", 14, "-preset", "fast", "-pix_fmt", "yuv420p", out_master)
    baked_dur = probe_duration(out_master)
    if abs(baked_dur - running_dur) > 0.5:
        raise RuntimeError(f"master.mp4 duration mismatch: baked={baked_dur:.2f}s vs expected={running_dur:.2f}s")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", required=True)
    ap.add_argument("--edit", required=True)
    ap.add_argument("--workspace", default="hyperframes")
    ap.add_argument("--speech-lufs", type=float, default=-16.0)
    ap.add_argument("--target-lufs", type=float, default=-15.5)
    ap.add_argument("--audio-only", default=None, help="Only build the mixed WAV to this path (used by animatic.py)")
    args = ap.parse_args()

    proj = Path("projects") / args.project
    source = proj / "assets/video"
    edit_path = Path(args.edit)
    edit = json.loads(edit_path.read_text(encoding="utf-8-sig"))
    out_w = int(edit.get("width", DEFAULT_W))
    out_h = int(edit.get("height", DEFAULT_H))
    grade_name = str(edit.get("grade", "none")).strip().lower()
    grade_vf = GRADE_FILTERS.get(grade_name, "")

    pictures, sounds, marks, total, use_master = compute_timeline(edit, source)

    if args.audio_only:
        out_wav = Path(args.audio_only)
        temp_a = out_wav.parent / "_audio_tmp"
        build_audio_mix(proj, source, edit, pictures, sounds, marks, total, temp_a, out_wav, args.speech_lufs, args.target_lufs)
        for f in temp_a.glob("*"):
            f.unlink(missing_ok=True)
        temp_a.rmdir()
        print(json.dumps({"audio_only": str(out_wav), "total_seconds": total, "marks": marks}, ensure_ascii=False))
        return

    ws = proj / args.workspace
    assets = ws / "assets"
    temp = assets / "_build"
    temp.mkdir(parents=True, exist_ok=True)

    # 1. Render per-clip prepared segments (graded, subtle grain, cropped/framed, 30fps)
    use_grain = bool(edit.get("grain", False))
    clip_dest_dir = temp if use_master else assets
    for p in pictures:
        vf = build_video_filter(p, out_w, out_h, grade_vf, grain=use_grain)
        ff("-ss", p["in"], "-i", source / f"{p['clip']}.mp4", "-t", p["src_duration"],
           "-an", "-vf", vf, "-t", p["duration"],
           "-c:v", "libx264", "-crf", 14, "-preset", "fast", clip_dest_dir / p["name"])

    if use_master:
        bake_master_video(pictures, assets, temp, assets / "master.mp4")

    # 2. Render 4-bus broadcast audio mix
    build_audio_mix(proj, source, edit, pictures, sounds, marks, total, temp / "audio", assets / "mix.wav", args.speech_lufs, args.target_lufs)

    # Cleanup temp build files
    for sub in (temp / "audio", temp):
        if sub.exists():
            for f in sub.glob("*"):
                if f.is_file():
                    f.unlink(missing_ok=True)
            try:
                sub.rmdir()
            except OSError:
                pass

    # 3. Emit HyperFrames index.html & timeline.json
    def fill(body: str) -> str:
        def repl(m):
            name, field, add = m[1], m[2], float(m[3] or 0)
            if name == "total":
                return str(total)
            mark = marks[name]
            value = {"start": mark["start"], "duration": mark["duration"], "end": mark["start"] + mark["duration"]}[field]
            return str(q(value + add))
        body = re.sub(r"\{\{total\}\}", str(total), body)
        return re.sub(r"\{\{([\w-]+)\.(start|duration|end)([+-][\d.]+)?\}\}", repl, body)

    def read_opt(key: str) -> str:
        return fill((edit_path.parent / edit[key]).read_text(encoding="utf-8")) if edit.get(key) else ""

    if use_master:
        shots = (
            f'<video id="master" class="clip shot" src="assets/master.mp4" '
            f'data-start="0" data-duration="{total}" data-track-index="0" muted playsinline></video>'
        )
    else:
        shots = "\n      ".join(
            f'<video id="v{k}" class="clip shot" src="assets/{p["name"]}" data-start="{p["start"]}" '
            f'data-duration="{p["duration"]}" data-track-index="{k % 2}" muted playsinline></video>'
            for k, p in enumerate(pictures)
        )

    html = f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={out_w}, height={out_h}" />
    <title>{args.project}</title>
    <link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@500;600;700&family=Noto+Sans+JP:wght@400;500;600;700&display=swap" />
    <script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
    <style>
      body {{ margin: 0; background: #000; }}
      #root {{ position: relative; width: {out_w}px; height: {out_h}px; overflow: hidden; font-family: "Noto Sans JP", "Inter", sans-serif; }}
      .shot {{ position: absolute; inset: 0; width: {out_w}px; height: {out_h}px; object-fit: cover; z-index: 1; }}
    </style>
  </head>
  <body>
    <div id="root" data-composition-id="main" data-width="{out_w}" data-height="{out_h}" data-duration="{total}">
      {shots}
      <audio id="mix" src="assets/mix.wav" data-start="0" data-duration="{total}" data-track-index="10" data-volume="1"></audio>
      {read_opt("overlay_html")}
    </div>
    <script>
      window.__timelines = window.__timelines || {{}};
      const tl = gsap.timeline({{ paused: true }});
      {read_opt("overlay_js")}
      window.__timelines["main"] = tl;
    </script>
  </body>
</html>
"""
    (ws / "index.html").write_text(html, encoding="utf-8")
    (ws / "timeline.json").write_text(
        json.dumps({"total": total, "master_baked": use_master, "grade": grade_name, "marks": marks, "pictures": pictures}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps({"total_seconds": total, "master_baked": use_master, "marks": marks}, ensure_ascii=False))


if __name__ == "__main__":
    main()
