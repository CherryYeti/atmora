#!/usr/bin/env bash
# Extracts all i18n() strings from the Python and QML sources into
# po/atmora.pot and merges them into every existing po/<lang>/atmora.po.
# To start a new language:
#   msginit -i po/atmora.pot -o po/<lang>/atmora.po -l <lang> --no-translator
set -euo pipefail
cd "$(dirname "$0")/.."

keywords=(
    -ki18n:1 -ki18nc:1c,2 -ki18np:1,2 -ki18ncp:1c,2,3
)

# QML is close enough to C++ syntax for xgettext; KDE extracts it the same way.
xgettext --from-code=UTF-8 -C --kde "${keywords[@]}" --package-name=atmora \
    -o po/atmora.pot $(find src -name '*.qml' | sort)
xgettext --from-code=UTF-8 -L Python "${keywords[@]}" --package-name=atmora \
    -j -o po/atmora.pot $(find src -name '*.py' | sort)

for po in po/*/atmora.po; do
    [ -e "$po" ] || continue
    msgmerge --quiet --update --backup=none --no-wrap "$po" po/atmora.pot
    echo "updated $po"
done
