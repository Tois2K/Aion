#!/usr/bin/env bash
# Create (or update) the virtual environment in ./.venv. Safe to re-run after every git pull.
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -d .venv ]; then
  python3 -m venv .venv || {
    echo "venv creation failed. On Debian/Ubuntu/Mint run: sudo apt install python3-venv"
    exit 1
  }
fi

.venv/bin/pip install --upgrade pip -q
.venv/bin/pip install -r requirements.txt -q

# Browser for look_at_page screenshots (downloads ~150 MB the first time, then it's a no-op).
echo "Checking the screenshot browser..."
.venv/bin/playwright install chromium >/dev/null || echo "Couldn't download the browser; screenshots won't work yet."
if ! .venv/bin/python -c "from playwright.sync_api import sync_playwright as s; p=s().start(); p.chromium.launch().close(); p.stop()" 2>/dev/null; then
  echo "The screenshot browser needs some system libraries. Install them with:"
  echo "  sudo .venv/bin/playwright install-deps chromium"
fi

echo "Done. Start with:  .venv/bin/python server.py"
