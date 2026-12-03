#!/usr/bin/env python3
"""Ensure curated commercial-free BGM tracks (music_library/) are present locally.

Reads `.agents/skills/openmontage/resources/music_manifest.json`, skips tracks
already present on disk, downloads missing tracks concurrently, writes each
track's `.license.json`, and regenerates `music_library/CATALOG.md`.

Run from the OpenMontage repo root:
  .venv/Scripts/python.exe -X utf8 .agents/skills/openmontage/scripts/sync_music_library.py
"""
from __future__ import annotations

import json
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

MANIFEST = Path(__file__).resolve().parent.parent / "resources" / "music_manifest.json"
HEADERS = {"User-Agent": "Mozilla/5.0 (OpenMontage/2.0; commercial-bgm-sync)"}


def find_repo() -> Path:
    here = Path(__file__).resolve().parents[4]
    if (here / "AGENT_GUIDE.md").exists():
        return here
    return Path.cwd()


def download_one(music_dir: Path, entry: dict) -> tuple[str, str]:
    rel = entry["path"]
    dest = music_dir / rel
    lic_path = dest.with_name(dest.name + ".license.json")
    lic = entry.get("license") or {}
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not lic_path.exists() and lic:
        lic_path.write_text(json.dumps(lic, ensure_ascii=False, indent=2), encoding="utf-8")
    if dest.exists() and dest.stat().st_size > 1000:
        return rel, "exists"
    url = lic.get("audio_url")
    if not url:
        return rel, "skipped(no_url)"
    part = dest.with_name(dest.name + ".part")
    try:
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=45) as resp:
            data = resp.read()
        if len(data) < 1000:
            return rel, "failed(too_small)"
        part.write_bytes(data)
        part.replace(dest)
        return rel, "downloaded"
    except Exception as exc:  # noqa: BLE001
        part.unlink(missing_ok=True)
        return rel, f"failed({exc})"


def write_catalog(music_dir: Path, tracks: list[dict]) -> None:
    bgm = [t for t in tracks if t.get("kind") == "bgm" and (music_dir / t["path"]).exists()]
    lines = [
        "# OpenMontage 免费商用精选曲库（music_library）",
        "",
        f"共 **{len(bgm)} 首**录音室级免署名可商用 BGM（来源：Mixkit Stock Music Free License & 日本 BGMer）。",
        "",
        "| 风格分类 | 文件名 | 曲名 | 时长 | 授权来源 |",
        "|---|---|---|---:|---|",
    ]
    for t in sorted(bgm, key=lambda x: x["path"]):
        lic = t.get("license") or {}
        cat = lic.get("category", "general")
        title = lic.get("title", t["path"])
        dur = lic.get("duration_seconds", "")
        dur_str = f"{dur}s" if dur else "-"
        src = "BGMer (日系商用免署名)" if "bgmer" in cat else "Mixkit (商用免署名)"
        lines.append(f"| `{cat}` | `{t['path']}` | {title} | {dur_str} | {src} |")
    (music_dir / "CATALOG.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    if not MANIFEST.exists():
        print(f"[WARN] music manifest not found: {MANIFEST}")
        return 0
    repo = find_repo()
    music_dir = repo / "music_library"
    music_dir.mkdir(parents=True, exist_ok=True)
    tracks = json.loads(MANIFEST.read_text(encoding="utf-8")).get("tracks", [])
    missing = [t for t in tracks if not (music_dir / t["path"]).exists()]
    if not missing:
        if not (music_dir / "CATALOG.md").exists():
            write_catalog(music_dir, tracks)
        print(f"[OK] music_library ready ({len(tracks)} tracks present)")
        return 0

    print(f"[INFO] Syncing {len(missing)} missing studio BGM tracks to {music_dir}...")
    downloaded = 0
    failed = 0
    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = [ex.submit(download_one, music_dir, t) for t in tracks]
        for fut in as_completed(futs):
            rel, status = fut.result()
            if status == "downloaded":
                downloaded += 1
            elif status.startswith("failed"):
                failed += 1
                print(f"  [WARN] {rel}: {status}", file=sys.stderr)
    write_catalog(music_dir, tracks)
    print(f"[OK] music_library sync complete: downloaded={downloaded}, skipped={len(tracks)-downloaded-failed}, failed={failed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
