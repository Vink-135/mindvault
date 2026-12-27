#!/bin/sh
# Runs MindVault on this computer without Docker.
set -e
cd "$(dirname "$0")"
PY=""
for p in python3.14 python3.13 python3.12 python3; do
  if command -v $p >/dev/null 2>&1 && $p -c 'import sys; sys.exit(sys.version_info < (3, 12))'; then PY=$p; break; fi
done
[ -n "$PY" ] || { echo "Python 3.12 or newer is needed. On a Mac: brew install python"; exit 1; }
command -v ffmpeg >/dev/null || { echo "ffmpeg is needed. On a Mac: brew install ffmpeg"; exit 1; }
command -v node >/dev/null || command -v deno >/dev/null || echo "Note: install Node or Deno too, or YouTube links may fail. On a Mac: brew install deno"
[ -f .env ] || { cp .env.example .env; echo "Created .env. Add your two keys to it, then run ./start.sh again."; exit 1; }
[ -d .venv ] || "$PY" -m venv .venv
.venv/bin/pip install -q --disable-pip-version-check -r server/requirements.txt
# YouTube changes often; staying current is what keeps links working.
.venv/bin/pip install -q --disable-pip-version-check -U "yt-dlp[default]" || true
[ -f web/dist/index.html ] || (cd web && npm ci && npm run build)
echo "MindVault is at http://localhost:8000"
IP=$(ipconfig getifaddr en0 2>/dev/null || hostname -I 2>/dev/null | awk '{print $1}') || true
[ -z "$IP" ] || echo "On your phone (same Wi-Fi): http://$IP:8000"
cd server && exec ../.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
