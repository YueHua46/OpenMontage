# OpenMontage - Codex Agent Instructions

> **Start here:** See [`AGENT_GUIDE.md`](AGENT_GUIDE.md) — the complete operating guide and agent contract.
> **Project context:** See [`PROJECT_CONTEXT.md`](PROJECT_CONTEXT.md) for architecture, key files, and conventions.

## One-Step Skill Install & Update (Windows)
- **First-time install from this repo:** run `install.cmd --no-pause` at repo root (sets up `.venv`, installs dependencies including `edge-tts`, sets `OPENMONTAGE_HOME`, syncs `.agents/skills/openmontage` to `~/.codex/skills/openmontage` & `~/.agents/skills/openmontage`, initializes team relay config without touching `.env`, downloads the 30-track commercial BGM library, and runs `doctor.py --fix`).
- **Update existing install:** run `update.cmd --no-pause` at repo root, then ask the user to restart Codex.
