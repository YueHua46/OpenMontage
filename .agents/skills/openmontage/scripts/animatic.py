#!/usr/bin/env python3
"""Zero-cost Pre-Production Animatic Generator.

Builds a fast, real-time playable preview MP4 from STILL FIRST FRAMES + REAL
VOICEOVER + REAL BGM + REAL TRANSITIONS BEFORE spending a single cent on AI
video generation.

Catches bad pacing, anime/robotic voiceovers, flat BGM, awkward cut timing, and
cluttered typography at $0 video cost!

Usage:
  python animatic.py --project <id> --edit edit.json [--out projects/<id>/review/animatic.mp4]
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def ff(*args) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)


def find_still(proj: Path, clip_id: str) -> Path | None:
    for folder in ("assets/images", "assets/source"):
        for ext in (".png", ".jpg", ".jpeg", ".webp"):
            p = proj / folder / f"{clip_id}{ext}"
            if p.is_file():
                return p
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", required=True)
    ap.add_argument("--edit", required=True)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    proj = Path("projects") / args.project
    edit_path = Path(args.edit)
    edit = json.loads(edit_path.read_text(encoding="utf-8"))
    w = int(edit.get("width", 1920))
    h = int(edit.get("height", 1080))
    fps = 24
    out_mp4 = Path(args.out) if args.out else proj / "review/animatic_preview.mp4"
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = proj / "review/_animatic_clips"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    # 1. Turn each still image (or existing video if already present) into a timed proxy clip
    #    with subtle alternating framing cues (no monotonous identical zoom!)
    proxy_paths: list[tuple[dict, Path, float]] = []
    for idx, seg in enumerate(edit["segments"]):
        if "clip" not in seg:
            continue
        cid = seg["clip"]
        dur = round(float(seg["out"]) - float(seg["in"]), 3)
        proxy = tmp_dir / f"{idx:02d}_{cid}.mp4"
        existing_vid = proj / "assets/video" / f"{cid}.mp4"
        still = find_still(proj, cid)
        if still is not None:
            # Subtle static/gentle framing preview with shot label burn-in for director review
            vf = (
                f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
                f"fps={fps},format=yuv420p"
            )
            ff("-loop", "1", "-i", still, "-t", dur, "-an", "-vf", vf,
               "-c:v", "libx264", "-preset", "ultrafast", "-crf", 22, proxy)
        elif existing_vid.is_file():
            vf = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps={fps},format=yuv420p"
            ff("-ss", seg["in"], "-i", existing_vid, "-t", dur, "-an", "-vf", vf,
               "-c:v", "libx264", "-preset", "ultrafast", "-crf", 22, proxy)
        else:
            ff("-f", "lavfi", "-i", f"color=c=0x181c24:s={w}x{h}:r={fps}", "-t", dur,
               "-c:v", "libx264", "-preset", "ultrafast", proxy)
        proxy_paths.append((seg, proxy, dur))

    # 2. Stitch with declared xfade transitions
    if not proxy_paths:
        sys.exit("No segments to build animatic.")
    stitched_vid = tmp_dir / "stitched.mp4"
    if len(proxy_paths) == 1:
        stitched_vid = proxy_paths[0][1]
    else:
        inputs = []
        for _, p, _ in proxy_paths:
            inputs += ["-i", str(p)]
        filters = [f"[{i}:v]setpts=PTS-STARTPTS,fps={fps},settb=1/{fps * 1000},format=yuv420p[in{i}]" for i in range(len(proxy_paths))]
        running_dur = proxy_paths[0][2]
        prev = "[in0]"
        for i in range(1, len(proxy_paths)):
            prev_seg, _, prev_dur = proxy_paths[i - 1]
            seg, _, dur = proxy_paths[i]
            tr = seg.get("transition") or {}
            tr_type = tr.get("type", "cut") if isinstance(tr, dict) else str(tr)
            tr_dur = float(tr.get("duration", 0.25)) if isinstance(tr, dict) else 0.25
            tr_map = {
                "dissolve": "dissolve", "fade": "fade", "dip_white": "fadewhite",
                "dip_black": "fadeblack", "slide_left": "slideleft", "slide_right": "slideright",
                "slide_up": "slideup", "wipe_left": "wipeleft", "wipe_right": "wiperight",
                "smooth_left": "smoothleft", "smooth_right": "smoothright",
                "zoom_in": "zoomin", "blur": "hblur",
            }
            out_lbl = f"[v{i}]"
            if tr_type == "cut" or tr_dur <= 0:
                filters.append(f"{prev}[in{i}]concat=n=2:v=1:a=0,settb=1/{fps * 1000}{out_lbl}")
                running_dur = round(running_dur + dur, 4)
            else:
                xf = tr_map.get(tr_type, "dissolve")
                tr_dur = min(tr_dur, max(0.06, min(prev_dur, dur) * 0.4))
                offset = max(0.0, round(running_dur - tr_dur, 4))
                filters.append(f"{prev}[in{i}]xfade=transition={xf}:duration={tr_dur:.3f}:offset={offset:.3f},settb=1/{fps * 1000}{out_lbl}")
                running_dur = round(running_dur + dur - tr_dur, 4)
            prev = out_lbl
        ff(*inputs, "-filter_complex", ";".join(filters), "-map", prev,
           "-c:v", "libx264", "-preset", "veryfast", "-crf", 20, "-pix_fmt", "yuv420p", stitched_vid)

    # 3. Mix audio using assemble.py's audio pipeline if mix.wav exists, otherwise simple quick mix
    #    Let's reuse assemble.py --audio-only so animatic matches final mix 100%!
    mix_wav = tmp_dir / "animatic_mix.wav"
    assemble_py = Path(__file__).resolve().parent / "assemble.py"
    subprocess.run(
        [sys.executable, "-X", "utf8", str(assemble_py), "--project", args.project,
         "--edit", str(edit_path), "--audio-only", str(mix_wav)],
        check=True,
    )
    ff("-i", stitched_vid, "-i", mix_wav, "-map", "0:v:0", "-map", "1:a:0",
       "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", out_mp4)

    # Cleanup temp
    for f in tmp_dir.glob("*"):
        f.unlink(missing_ok=True)
    tmp_dir.rmdir()
    print(json.dumps({"animatic": str(out_mp4)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
