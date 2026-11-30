@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

if not exist ".venv" (
  echo [AnchorLive] Creating virtual environment in .venv ...
  python -m venv .venv
)

call .venv\Scripts\activate.bat

python -c "import fastapi, uvicorn, pydantic, yaml, httpx, PIL, edge_tts" >nul 2>nul
if errorlevel 1 (
  echo [AnchorLive] Installing Python dependencies ...
  python -m pip install --upgrade pip >nul
  python -m pip install -r requirements.txt
  python -m pip install -e . --no-deps
)

if not exist "packs\demo-midnight-linxi\manifest.json" (
  echo [AnchorLive] Generating 3 beauty starter packs...
  python -m anchorlive.cli demo --generate-only
)

echo.
echo ============================================================
echo   AnchorLive is ready!
echo   - Web Studio ^& Template Hub : http://127.0.0.1:8780/
echo   - Interactive Live Stage    : http://127.0.0.1:8780/stage
echo   - OBS Clean Browser Source  : http://127.0.0.1:8780/obs
echo ============================================================
echo.

python -m uvicorn anchorlive.server.app:app --host 127.0.0.1 --port 8780
