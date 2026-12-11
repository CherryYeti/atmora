#!/usr/bin/env bash
# Compiles po/<lang>/atmora.po into src/atmora/locale/<lang>/LC_MESSAGES/atmora.mo,
# where the app loads translations from. Run after changing any .po file.
set -euo pipefail
cd "$(dirname "$0")/.."

rm -rf src/atmora/locale
for po in po/*/atmora.po; do
    [ -e "$po" ] || continue
    lang=$(basename "$(dirname "$po")")
    mkdir -p "src/atmora/locale/$lang/LC_MESSAGES"
    msgfmt --check -o "src/atmora/locale/$lang/LC_MESSAGES/atmora.mo" "$po"
done
