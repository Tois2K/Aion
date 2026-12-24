#!/usr/bin/env bash
# Downloads the newest version and installs any new packages.
# Your chats, memories, settings, tools, scripts and design changes are kept (they live in data/).
cd "$(dirname "$(readlink -f "$0")")"
command -v git >/dev/null || { echo "Git isn't installed, so updates can't be downloaded automatically."; exit 1; }
git pull --ff-only || { echo "The update couldn't be applied. Nothing was changed."; exit 1; }
exec ./setup.sh
