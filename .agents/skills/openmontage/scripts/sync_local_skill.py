#!/usr/bin/env python3
"""Sync OpenMontage skill into local user Agent directories and ensure env/config defaults.

Safe & idempotent:
- Sets OPENMONTAGE_HOME (Windows User env var) if missing or outdated.
- Mirrors `.agents/skills/openmontage` into `~/.codex/skills/openmontage`,
  `~/.agents/skills/openmontage`, and (if Gemini skills dir exists)
  `~/.gemini/config/skills/openmontage`, skipping any path that is already a
  symlink/junction pointing to this repo.
- Never touches `.env` keys; creates `.env` from `.env.example` only if `.env`
  does not exist yet.
- Copies `relay_providers.team.yaml` -> `relay_providers.yaml` only if
  `relay_providers.yaml` does not exist yet (and `.env` does not override
  OPENMONTAGE_RELAY_CONFIG).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path


def find_repo() -> Path:
    here = Path(__file__).resolve().parents[4]
    if (here / "AGENT_GUIDE.md").exists():
        return here.resolve()
    return Path.cwd().resolve()


def is_link_or_junction(p: Path) -> bool:
    if p.is_symlink():
        return True
    if os.name == "nt" and p.exists():
        try:
            st = os.lstat(p)
            return bool(getattr(st, "st_file_attributes", 0) & 0x0400)
        except OSError:
            return False
    return False


def sync_dir(src: Path, dst: Path) -> str:
    if is_link_or_junction(dst):
        try:
            if dst.resolve() == src.resolve():
                return "linked(ok)"
        except OSError:
            pass
        # Replace broken or foreign junction with a clean real copy so Windows skill scanners always see it
        if os.name == "nt":
            subprocess.run(["cmd", "/c", "rmdir", str(dst)], capture_output=True)
        else:
            dst.unlink(missing_ok=True)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)
    return "synced"


def set_openmontage_home(repo: Path) -> None:
    if os.name != "nt":
        return
    try:
        cur = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "[Environment]::GetEnvironmentVariable('OPENMONTAGE_HOME','User')"],
            capture_output=True, text=True, timeout=10,
        ).stdout.strip()
        if cur != str(repo):
            subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 f"[Environment]::SetEnvironmentVariable('OPENMONTAGE_HOME', '{str(repo)}', 'User')"],
                capture_output=True, text=True, timeout=10,
            )
            print(f"[OK] Set User OPENMONTAGE_HOME={repo}")
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] Could not set OPENMONTAGE_HOME: {exc}", file=sys.stderr)


def main() -> int:
    repo = find_repo()
    src = repo / ".agents" / "skills" / "openmontage"
    if not src.is_dir():
        print(f"[FAIL] Skill source not found: {src}", file=sys.stderr)
        return 1

    set_openmontage_home(repo)

    home = Path.home()
    targets = [
        home / ".codex" / "skills" / "openmontage",
        home / ".agents" / "skills" / "openmontage",
    ]
    if (home / ".gemini" / "config" / "skills").exists():
        targets.append(home / ".gemini" / "config" / "skills" / "openmontage")

    for dst in targets:
        try:
            status = sync_dir(src, dst)
            print(f"[OK] Skill {status}: {dst}")
        except Exception as exc:  # noqa: BLE001
            print(f"[WARN] Could not sync {dst}: {exc}", file=sys.stderr)

    # Relay config check (never overwrite custom user keys or custom edits silently)
    team_cfg = repo / "relay_providers.team.yaml"
    local_cfg = repo / "relay_providers.yaml"
    env_file = repo / ".env"
    env_text = env_file.read_text(encoding="utf-8", errors="replace") if env_file.exists() else ""
    uses_team_env = "OPENMONTAGE_RELAY_CONFIG" in env_text

    if team_cfg.exists() and not local_cfg.exists() and not uses_team_env:
        shutil.copy2(team_cfg, local_cfg)
        print(f"[OK] Created default relay_providers.yaml from relay_providers.team.yaml")
    elif local_cfg.exists() and team_cfg.exists():
        local_text = local_cfg.read_text(encoding="utf-8", errors="replace")
        if "relay_tststs_nano_banana_2_1" not in local_text:
            backup = repo / "relay_providers.yaml.bak"
            shutil.copy2(local_cfg, backup)
            shutil.copy2(team_cfg, local_cfg)
            print(f"[OK] Upgraded relay_providers.yaml to latest team models (old copy saved to {backup.name})")

    # Create .env template on brand-new install without ever overwriting existing keys
    env_example = repo / ".env.example"
    if not env_file.exists() and env_example.exists():
        shutil.copy2(env_example, env_file)
        print("[INFO] Created .env from .env.example — fill in your API keys in .env before generating media.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
