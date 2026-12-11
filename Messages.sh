#! /usr/bin/env bash
# String extraction script used by KDE's translation infrastructure.
# For local use, run scripts/update-translations.sh instead.
$XGETTEXT $(find src -name '*.qml') -o $podir/atmora.pot
$XGETTEXT_PYTHON -j $(find src -name '*.py') -o $podir/atmora.pot
