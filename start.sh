#!/usr/bin/env bash
# Starts the assistant and opens it in the web browser. Close this window to stop it.
cd "$(dirname "$(readlink -f "$0")")"
export PYTHONUTF8=1
PORT="$(.venv/bin/python -c 'import config; print(config.PORT)' 2>/dev/null || echo 7860)"
if [ ! -x .venv/bin/python ]; then
  echo "The assistant isn't installed yet. Run ./setup.sh first."
  read -rp "Press Enter to close."; exit 1
fi
# Already running? Just open it.
if curl -fs "http://localhost:$PORT/api/status" >/dev/null 2>&1; then
  xdg-open "http://localhost:$PORT" >/dev/null 2>&1 &
  echo "It's already running. Opened it in your browser."
  sleep 2; exit 0
fi
printf '\033]0;AI assistant - keep this window open\007'
echo "Starting... it opens in your web browser in a moment."
echo "Keep this window open while you use it. Close it to stop the assistant."
echo
.venv/bin/python server.py
echo
read -rp "The assistant stopped. Press Enter to close."
