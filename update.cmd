@echo off
rem One-step updater for OpenMontage code, skill, Codex sync, BGM library and team relay config.
rem Keys in .env are never touched.
cd /d "%~dp0"

echo [1/5] Pulling latest updates from origin/main...
git pull --ff-only origin main
if errorlevel 1 (
  echo Update failed. Nothing was overwritten.
  if not "%~1"=="--no-pause" pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo [INFO] .venv not found; creating virtual environment...
  python -m venv .venv
)

echo [2/5] Updating Python dependencies...
.venv\Scripts\python.exe -m pip install -q -r requirements.txt

echo [3/5] Syncing updated Skill to Codex / Agent directories and team relay defaults...
.venv\Scripts\python.exe -X utf8 .agents\skills\openmontage\scripts\sync_local_skill.py

echo [4/5] Syncing studio commercial BGM library (music_library/)...
.venv\Scripts\python.exe -X utf8 .agents\skills\openmontage\scripts\sync_music_library.py

echo [5/5] Running environment check and auto-fix...
.venv\Scripts\python.exe -X utf8 .agents\skills\openmontage\scripts\doctor.py --repo . --fix

echo.
echo ========================================================================
echo OpenMontage Skill updated! Please restart Codex / your Agent to load it.
echo ========================================================================
if not "%~1"=="--no-pause" pause
