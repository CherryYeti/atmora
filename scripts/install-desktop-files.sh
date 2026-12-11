#!/usr/bin/env bash
# Installs the desktop file (which registers Atmora for nxm:// links), the
# AppStream metainfo and the icon into a prefix's share folder.
#   scripts/install-desktop-files.sh              # for a pip install: ~/.local/share
#   scripts/install-desktop-files.sh "$pkgdir/usr" # packages: <prefix>/share
set -euo pipefail
cd "$(dirname "$0")/.."

share="${1:+$1/share}"
share="${share:-${XDG_DATA_HOME:-$HOME/.local/share}}"

install -Dm644 data/com.cherryyeti.atmora.desktop "$share/applications/com.cherryyeti.atmora.desktop"
install -Dm644 data/com.cherryyeti.atmora.metainfo.xml "$share/metainfo/com.cherryyeti.atmora.metainfo.xml"
install -Dm644 data/com.cherryyeti.atmora.svg "$share/icons/hicolor/scalable/apps/com.cherryyeti.atmora.svg"
