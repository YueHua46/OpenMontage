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
- Copies `relay_providers.team.yaml` -> `relay_providers.yaml` on first install,
  and on updates incrementally merges newly added team relays/models/aliases into
  `relay_providers.yaml` while preserving the user's personal `routing.default_tools`
  and custom edits.
"""
from __future__ import annotations

import copy
import os
import shutil
import subprocess
import sys
import tempfile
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


def merge_team_relay_config(team_cfg: Path, local_cfg: Path, repo: Path) -> tuple[bool, list[str]]:
    """Incrementally add missing team relays/models/aliases while preserving local default_tools."""
    try:
        import yaml
    except ImportError:
        return False, []

    team_data = yaml.safe_load(team_cfg.read_text(encoding="utf-8"))
    local_data = yaml.safe_load(local_cfg.read_text(encoding="utf-8"))
    if not isinstance(team_data, dict) or not isinstance(local_data, dict):
        return False, []

    merged = copy.deepcopy(local_data)
    added: list[str] = []

    # Preserve local routing.default_tools; only backfill missing keys if absent.
    team_routing = team_data.get("routing") or {}
    local_routing = merged.setdefault("routing", {})
    if "paid_provider_policy" not in local_routing and "paid_provider_policy" in team_routing:
        local_routing["paid_provider_policy"] = team_routing["paid_provider_policy"]
    local_defaults = local_routing.setdefault("default_tools", {})
    for kind, tool_name in (team_routing.get("default_tools") or {}).items():
        if kind not in local_defaults:
            local_defaults[kind] = tool_name
            added.append(f"default:{kind}={tool_name}")

    team_relays = team_data.get("relays") or {}
    local_relays = merged.setdefault("relays", {})
    for relay_name, team_relay in team_relays.items():
        if not isinstance(team_relay, dict):
            continue
        if relay_name not in local_relays or not isinstance(local_relays.get(relay_name), dict):
            local_relays[relay_name] = copy.deepcopy(team_relay)
            added.append(f"relay:{relay_name}")
            continue

        local_relay = local_relays[relay_name]
        # Merge relay aliases (e.g. tokenshop / eveapis) without dropping local ones.
        team_aliases = [str(a) for a in (team_relay.get("aliases") or [])]
        if team_aliases:
            cur_aliases = [str(a) for a in (local_relay.get("aliases") or [])]
            cur_lower = {a.lower() for a in cur_aliases}
            missing_aliases = [a for a in team_aliases if a.lower() not in cur_lower]
            if missing_aliases:
                local_relay["aliases"] = cur_aliases + missing_aliases
                added.append(f"aliases:{relay_name}({','.join(missing_aliases)})")

        local_models = local_relay.setdefault("models", [])
        if not isinstance(local_models, list):
            continue
        existing_tools = {
            str(m.get("tool_name")).lower()
            for m in local_models if isinstance(m, dict) and m.get("tool_name")
        }
        existing_models = {
            str(m.get("model")).lower()
            for m in local_models if isinstance(m, dict) and m.get("model")
        }
        existing_names = {
            str(m.get("name")).lower()
            for m in local_models if isinstance(m, dict) and m.get("name")
        }
        for tm in team_relay.get("models") or []:
            if not isinstance(tm, dict):
                continue
            tm_tool = str(tm.get("tool_name") or "").lower()
            tm_model = str(tm.get("model") or "").lower()
            tm_name = str(tm.get("name") or "").lower()
            if (
                (tm_tool and tm_tool in existing_tools)
                or (tm_model and tm_model in existing_models)
                or (tm_name and tm_name in existing_names)
            ):
                continue
            local_models.append(copy.deepcopy(tm))
            if tm_tool:
                existing_tools.add(tm_tool)
            if tm_model:
                existing_models.add(tm_model)
            if tm_name:
                existing_names.add(tm_name)
            added.append(f"{relay_name}/{tm.get('model') or tm.get('name')}")

    if not added:
        return False, []

    # Validate merged config before touching disk.
    try:
        if str(repo) not in sys.path:
            sys.path.insert(0, str(repo))
        from tools.relay.config import parse_relay_config
        parsed = parse_relay_config(merged, local_cfg)
        if parsed.errors:
            print(f"[WARN] Skipped merging team relay config due to validation errors: {parsed.errors}", file=sys.stderr)
            return False, []
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] Could not validate merged relay config ({exc}); keeping local file unchanged", file=sys.stderr)
        return False, []

    backup = repo / "relay_providers.yaml.bak"
    shutil.copy2(local_cfg, backup)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=local_cfg.parent,
            prefix=local_cfg.name + ".", suffix=".tmp", delete=False,
        ) as fh:
            temp_path = Path(fh.name)
            yaml.safe_dump(merged, fh, allow_unicode=True, sort_keys=False)
        os.replace(temp_path, local_cfg)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    return True, added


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
    elif local_cfg.exists() and team_cfg.exists() and not uses_team_env:
        changed, added = merge_team_relay_config(team_cfg, local_cfg, repo)
        if changed:
            print(
                f"[OK] Merged team relay updates into relay_providers.yaml "
                f"(preserved your default_tools; backup saved to relay_providers.yaml.bak): {', '.join(added)}"
            )

    # Create .env template on brand-new install without ever overwriting existing keys
    env_example = repo / ".env.example"
    if not env_file.exists() and env_example.exists():
        shutil.copy2(env_example, env_file)
        print("[INFO] Created .env from .env.example — fill in your API keys in .env before generating media.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
