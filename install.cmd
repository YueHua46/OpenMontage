@echo off
rem One-step team installer for OpenMontage Skill (Windows).
rem Safe to re-run anytime; never overwrites API keys in .env.
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo [1/5] Creating Python virtual environment .venv...
  python -m venv .venv
  if errorlevel 1 (
    echo [FAIL] Python is not installed or not on PATH. Please install Python 3.10+ first.
    if not "%~1"=="--no-pause" pause
    exit /b 1
  )
)

echo [2/5] Installing Python dependencies...
.venv\Scripts\python.exe -m pip install -q -r requirements.txt
if errorlevel 1 (
  echo [WARN] pip install returned an error; doctor.py --fix will retry missing packages.
)

echo [3/5] Syncing OpenMontage Skill to Codex / Agent directories and default relay config...
.venv\Scripts\python.exe -X utf8 .agents\skills\openmontage\scripts\sync_local_skill.py

echo [4/5] Syncing studio commercial BGM library (music_library/)...
.venv\Scripts\python.exe -X utf8 .agents\skills\openmontage\scripts\sync_music_library.py

echo [5/5] Verifying environment and auto-fixing missing tools...
.venv\Scripts\python.exe -X utf8 .agents\skills\openmontage\scripts\doctor.py --repo . --fix

echo.
echo ========================================================================
echo OpenMontage Skill install complete!
echo 1. If .env keys are not filled yet, open .env and paste your API keys.
echo 2. Restart Codex / your Agent so the newly installed skill loads.
echo ========================================================================
if not "%~1"=="--no-pause" pause
