#!/usr/bin/env bash
# Installs everything the assistant needs, and adds it to the app menu and the desktop.
# Run it from a terminal in this folder:   ./setup.sh     (safe to run again any time)
set -uo pipefail
cd "$(dirname "$(readlink -f "$0")")"
HERE="$(pwd)"
say() { printf '\n\033[1m%s\033[0m\n' "$*"; }

# Installs system packages with whatever package manager this Linux uses (asks for your password).
need_packages() {
  if command -v apt-get >/dev/null; then sudo apt-get update -qq && sudo apt-get install -y "$@"
  elif command -v dnf >/dev/null; then sudo dnf install -y "$@"
  elif command -v pacman >/dev/null; then sudo pacman -S --needed --noconfirm "$@"
  elif command -v zypper >/dev/null; then sudo zypper install -y "$@"
  else return 1; fi
}

say "Checking Python..."
if ! command -v python3 >/dev/null || ! python3 -c 'import sys; assert sys.version_info >= (3, 10)' 2>/dev/null; then
  echo "Python 3.10 or newer is needed. Installing it (your password may be asked for)..."
  need_packages python3 python3-venv python3-pip || { echo "Please install Python 3.10+ and run ./setup.sh again."; exit 1; }
fi

if [ ! -x .venv/bin/python ]; then
  say "Creating a private Python environment in this folder..."
  if ! python3 -m venv .venv 2>/dev/null; then
    rm -rf .venv
    echo "The Python 'venv' module is missing. Installing it (your password may be asked for)..."
    PYV="$(python3 -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")')"
    need_packages "python${PYV}-venv" 2>/dev/null || need_packages python3-venv || need_packages python3-virtualenv || true
    python3 -m venv .venv || { echo "Couldn't create the environment. Install python3-venv and run ./setup.sh again."; exit 1; }
  fi
fi

say "Installing packages (takes a few minutes the first time)..."
.venv/bin/python -m pip install --upgrade pip -q
if ! .venv/bin/python -m pip install -r requirements.txt -q; then
  echo "Package installation failed. Check the internet connection and run ./setup.sh again."
  exit 1
fi

say "Checking the browser the assistant uses for web pages..."
.venv/bin/python -m playwright install chromium >/dev/null 2>&1 || echo "Couldn't download it now; Google Chrome will be used if installed."
if ! .venv/bin/python -c "from playwright.sync_api import sync_playwright as s; p=s().start(); p.chromium.launch().close(); p.stop()" >/dev/null 2>&1; then
  echo "The browser needs a few system libraries. Installing them (your password may be asked for)..."
  sudo .venv/bin/python -m playwright install-deps chromium >/dev/null 2>&1 \
    || echo "Couldn't install them. Web pages still work as text; screenshots may not."
fi

chmod +x start.sh update.sh setup.sh 2>/dev/null

say "Adding it to the app menu and the desktop..."
APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$APPS"
LAUNCHER="$APPS/ai-assistant.desktop"
cat > "$LAUNCHER" <<DESKTOP
[Desktop Entry]
Type=Application
Name=AI Assistant
Comment=Your own AI assistant
Exec=bash "$HERE/start.sh"
Path=$HERE
Icon=$HERE/ui/icon.svg
Terminal=true
Categories=Utility;
StartupNotify=false
DESKTOP
chmod +x "$LAUNCHER"
update-desktop-database "$APPS" >/dev/null 2>&1 || true

DESK="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"
if [ -d "$DESK" ]; then
  cp "$LAUNCHER" "$DESK/ai-assistant.desktop"
  chmod +x "$DESK/ai-assistant.desktop"
  gio set "$DESK/ai-assistant.desktop" metadata::trusted true >/dev/null 2>&1 || true
fi

say "All done."
echo "Start it from the app menu or the desktop (\"AI Assistant\"), or with:  ./start.sh"
echo "If the desktop icon asks whether to trust it, choose \"Allow Launching\" / \"Trust\"."
