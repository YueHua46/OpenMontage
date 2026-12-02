#!/usr/bin/env python3
"""Enterprise commercial voiceover audition & synthesis tool.

Eliminates anime/Vtuber-style amateur public voices by providing vetted, mature
broadcast/commercial neural voices (via edge-tts, free & no key required) plus
optional Fish Audio override, with broadcast vocal polish (HPF + presence EQ +
gentle compression) and silence trimming.

Examples:
  # 1. Generate 3 short audition samples for the user to pick by ear (mandatory before full VO):
  python voice_audition.py audition --lang ja --out projects/<id>/review/voice_auditions \
      --text "配線工事不要。届いてすぐ設置できる、完全ワイヤレスの防犯カメラ。"

  # 2. Synthesize a full line list once the user picks a voice preset:
  python voice_audition.py synthesize --voice jp-female-pro --lines lines.json --out projects/<id>/assets/audio

  # lines.json format:
  # [{"id": "vo01", "text": "..."}, {"id": "vo02", "text": "...", "effect": "speaker"}]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
from pathlib import Path

# Curated mature commercial / broadcast voice presets (non-anime, trustworthy commercial tone)
PRESETS: dict[str, dict[str, str]] = {
    # Japanese — mature broadcast / corporate / home lifestyle (zero anime cadence)
    "jp-female-pro": {
        "lang": "ja",
        "voice": "ja-JP-NanamiNeural",
        "rate": "+2%",
        "pitch": "-3Hz",
        "desc": "成熟沉稳日语商业女声（电视/亚马逊品牌广告感，克制自然，零动漫腔）",
    },
    "jp-female-warm": {
        "lang": "ja",
        "voice": "ja-JP-NanamiNeural",
        "rate": "+0%",
        "pitch": "+0Hz",
        "desc": "温和亲切日语家居女声（生活感品牌片，清晰柔和）",
    },
    "jp-male-pro": {
        "lang": "ja",
        "voice": "ja-JP-KeitaNeural",
        "rate": "+2%",
        "pitch": "-3Hz",
        "desc": "沉稳专业日语商业男声（智能硬件/安防信赖感）",
    },
    # English
    "en-female-pro": {
        "lang": "en",
        "voice": "en-US-AvaMultilingualNeural",
        "rate": "+2%",
        "pitch": "+0Hz",
        "desc": "Clean modern US commercial female narrator",
    },
    "en-male-pro": {
        "lang": "en",
        "voice": "en-US-AndrewMultilingualNeural",
        "rate": "+2%",
        "pitch": "-2Hz",
        "desc": "Warm trustworthy US commercial male narrator",
    },
    "en-male-deep": {
        "lang": "en",
        "voice": "en-US-BrianNeural",
        "rate": "+0%",
        "pitch": "-3Hz",
        "desc": "Grounded authoritative US brand narrator",
    },
    # Spanish
    "es-mx-female": {
        "lang": "es",
        "voice": "es-MX-DaliaNeural",
        "rate": "+2%",
        "pitch": "-2Hz",
        "desc": "Mature natural Latin American Spanish female commercial voice",
    },
    "es-mx-male": {
        "lang": "es",
        "voice": "es-MX-JorgeNeural",
        "rate": "+2%",
        "pitch": "-2Hz",
        "desc": "Trustworthy Latin American Spanish male commercial voice",
    },
    "es-es-female": {
        "lang": "es",
        "voice": "es-ES-ElviraNeural",
        "rate": "+2%",
        "pitch": "-2Hz",
        "desc": "Clean Castilian Spanish female commercial voice",
    },
    # German
    "de-female-pro": {
        "lang": "de",
        "voice": "de-DE-KatjaNeural",
        "rate": "+2%",
        "pitch": "-2Hz",
        "desc": "Composed German commercial female narrator",
    },
    "de-male-pro": {
        "lang": "de",
        "voice": "de-DE-ConradNeural",
        "rate": "+2%",
        "pitch": "-2Hz",
        "desc": "Authoritative German commercial male narrator",
    },
}

DEFAULT_SAMPLE_TEXT = {
    "ja": "配線工事不要。届いてすぐ設置できる、完全ワイヤレスの防犯カメラです。",
    "en": "No wiring, no drilling. Install in minutes for complete peace of mind around your home.",
    "es": "Sin cables ni instalaciones complicadas. Protege tu hogar en minutos con total tranquilidad.",
    "de": "Keine Verkabelung, kein Bohren. In wenigen Minuten installiert für zuverlässige Sicherheit.",
}

# Broadcast voice polish chain: remove rumble, add gentle presence clarity, smooth dynamics
VOICE_POLISH = (
    "silenceremove=start_periods=1:start_silence=0.04:start_threshold=-45dB,"
    "areverse,silenceremove=start_periods=1:start_silence=0.04:start_threshold=-45dB,areverse,"
    "highpass=f=85,equalizer=f=2800:t=q:w=1.2:g=1.8,equalizer=f=240:t=q:w=1.0:g=-1.2,"
    "acompressor=threshold=-20dB:ratio=2.5:attack=12:release=140:makeup=1.5"
)
SPEAKER_FILTER = (
    "highpass=f=340,lowpass=f=3200,"
    "acompressor=threshold=-20dB:ratio=4.5:attack=8:release=100,"
    "aecho=0.8:0.55:95:0.18"
)


def ff(*args) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)


def probe_duration(path: Path) -> float:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        text=True,
    ).strip()
    return round(float(out), 3) if out else 0.0


async def _edge_synth(text: str, voice: str, rate: str, pitch: str, out_mp3: Path) -> None:
    import edge_tts

    comm = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch)
    await comm.save(str(out_mp3))


def render_line(
    text: str,
    preset_id: str,
    out_wav: Path,
    *,
    rate_override: str | None = None,
    pitch_override: str | None = None,
    effect: str | None = None,
) -> dict:
    if preset_id not in PRESETS:
        raise ValueError(f"Unknown voice preset '{preset_id}'. Available: {sorted(PRESETS)}")
    p = PRESETS[preset_id]
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    raw_mp3 = out_wav.with_suffix(".raw.mp3")
    asyncio.run(
        _edge_synth(
            text=text,
            voice=p["voice"],
            rate=rate_override or p["rate"],
            pitch=pitch_override or p["pitch"],
            out_mp3=raw_mp3,
        )
    )
    chain = VOICE_POLISH
    if effect == "speaker":
        chain = f"{VOICE_POLISH},{SPEAKER_FILTER}"
    ff("-i", raw_mp3, "-vn", "-af", chain, "-ar", 48000, "-ac", 2, "-c:a", "pcm_s16le", out_wav)
    raw_mp3.unlink(missing_ok=True)
    return {
        "file": str(out_wav),
        "preset": preset_id,
        "voice": p["voice"],
        "effect": effect or "clean",
        "duration": probe_duration(out_wav),
        "text": text,
    }


def cmd_list() -> int:
    print(json.dumps(PRESETS, ensure_ascii=False, indent=2))
    return 0


def cmd_audition(args: argparse.Namespace) -> int:
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    matches = [k for k, v in PRESETS.items() if v["lang"] == args.lang]
    if not matches:
        sys.exit(f"No presets for lang={args.lang!r}. Available langs: {sorted({v['lang'] for v in PRESETS.values()})}")
    text = args.text or DEFAULT_SAMPLE_TEXT.get(args.lang, DEFAULT_SAMPLE_TEXT["en"])
    results = []
    for pid in matches:
        wav = out_dir / f"audition_{pid}.wav"
        mp3 = out_dir / f"audition_{pid}.mp3"
        info = render_line(text, pid, wav)
        ff("-i", wav, "-c:a", "libmp3lame", "-b:a", "192k", mp3)
        wav.unlink(missing_ok=True)
        info["file"] = str(mp3)
        info["desc"] = PRESETS[pid]["desc"]
        results.append(info)
    print(json.dumps({"lang": args.lang, "auditions": results}, ensure_ascii=False, indent=2))
    return 0


def cmd_synthesize(args: argparse.Namespace) -> int:
    lines = json.loads(Path(args.lines).read_text(encoding="utf-8-sig"))
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = []
    for item in lines:
        lid = item["id"]
        preset = item.get("voice") or args.voice
        wav = out_dir / f"{lid}.wav"
        info = render_line(
            item["text"],
            preset,
            wav,
            rate_override=item.get("rate"),
            pitch_override=item.get("pitch"),
            effect=item.get("effect"),
        )
        info["id"] = lid
        manifest.append(info)
    (out_dir / "vo_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="List all curated mature commercial voice presets")
    aud = sub.add_parser("audition", help="Generate short audition samples for user ear approval")
    aud.add_argument("--lang", required=True, choices=["ja", "en", "es", "de"])
    aud.add_argument("--text", default=None)
    aud.add_argument("--out", required=True)
    syn = sub.add_parser("synthesize", help="Synthesize full script lines into polished 48kHz WAVs")
    syn.add_argument("--voice", required=True)
    syn.add_argument("--lines", required=True, help="JSON list of {id, text, [effect], [rate], [pitch]}")
    syn.add_argument("--out", required=True)
    args = ap.parse_args()
    if args.cmd == "list":
        return cmd_list()
    if args.cmd == "audition":
        return cmd_audition(args)
    return cmd_synthesize(args)


if __name__ == "__main__":
    raise SystemExit(main())
