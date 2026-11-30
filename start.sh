#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

PYTHON_BIN="${PYTHON_BIN:-python3}"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "Error: python3 not found. Please install Python 3.10+." >&2
  exit 1
fi

if [ ! -d ".venv" ]; then
  echo "[AnchorLive] Creating virtual environment in .venv ..."
  "$PYTHON_BIN" -m venv .venv
fi

# shellcheck disable=SC1091
source .venv/bin/activate

if ! python -c "import fastapi, uvicorn, pydantic, yaml, httpx, PIL, edge_tts" >/dev/null 2>&1; then
  echo "[AnchorLive] Installing Python dependencies ..."
  python -m pip install --upgrade pip >/dev/null
  python -m pip install -r requirements.txt
  python -m pip install -e . --no-deps
fi

if [ ! -f "packs/demo-midnight-linxi/manifest.json" ] || [ ! -f "packs/demo-beauty-joanne/manifest.json" ] || [ ! -f "packs/demo-gamer-kiko/manifest.json" ]; then
  echo "[AnchorLive] Generating 3 beauty starter packs..."
  python -m anchorlive.cli demo --generate-only
fi

HOST="${ANCHORLIVE_HOST:-127.0.0.1}"
PORT="${ANCHORLIVE_PORT:-8780}"

echo ""
echo "============================================================"
echo "  AnchorLive is ready!"
echo "  - Web Studio & Template Hub : http://${HOST}:${PORT}/"
echo "  - Interactive Live Stage    : http://${HOST}:${PORT}/stage"
echo "  - OBS Clean Browser Source  : http://${HOST}:${PORT}/obs"
echo "============================================================"
echo ""

exec python -m uvicorn anchorlive.server.app:app --host "$HOST" --port "$PORT"
