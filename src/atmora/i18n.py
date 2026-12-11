"""KI18n-style translations for Python and QML, backed by gettext.

KDE's KI18n has no Python bindings, so this provides the same i18n(),
i18nc(), i18np() and i18ncp() functions on top of the standard gettext module,
using the same .po catalogs in po/. Placeholders use KI18n's %1, %2, ...
syntax; in plural calls %1 is the count.

Compiled catalogs live in atmora/locale/<lang>/LC_MESSAGES/atmora.mo
(see scripts/compile-translations.sh).
"""

import gettext
import re
from pathlib import Path

from PySide6.QtCore import QObject, Slot
from PySide6.QtQml import QQmlEngine

DOMAIN = "atmora"
LOCALE_DIR = Path(__file__).parent / "locale"

_translation: gettext.NullTranslations = gettext.NullTranslations()
_engines: list[QQmlEngine] = []
_placeholder = re.compile(r"%(\d+)")


def available_languages() -> list[str]:
    """Language codes that have a compiled catalog."""
    return sorted(path.parent.parent.name for path in LOCALE_DIR.glob(f"*/LC_MESSAGES/{DOMAIN}.mo"))


def set_language(language: str) -> None:
    """Switches the UI language; an empty string follows the system locale.

    QML bindings that call the i18n functions are re-evaluated.
    """
    global _translation
    _translation = gettext.translation(DOMAIN, LOCALE_DIR, languages=[language] if language else None, fallback=True)
    for engine in _engines:
        engine.retranslate()


def _substitute(text: str, args) -> str:
    def replace(match: re.Match) -> str:
        index = int(match.group(1)) - 1
        return str(args[index]) if 0 <= index < len(args) else match.group(0)

    return _placeholder.sub(replace, text)


def i18n(text: str, *args) -> str:
    return _substitute(_translation.gettext(text), args)


def i18nc(context: str, text: str, *args) -> str:
    return _substitute(_translation.pgettext(context, text), args)


def i18np(singular: str, plural: str, count: int, *args) -> str:
    return _substitute(_translation.ngettext(singular, plural, int(count)), (count, *args))


def i18ncp(context: str, singular: str, plural: str, count: int, *args) -> str:
    return _substitute(_translation.npgettext(context, singular, plural, int(count)), (count, *args))


def _overloads(*fixed_types, max_args: int = 6):
    """Registers a slot for each number of trailing placeholder arguments,
    since QML calls them with a variable number of arguments."""

    def decorate(function):
        for count in range(max_args, -1, -1):
            function = Slot(*fixed_types, *(["QVariant"] * count), result=str)(function)
        return function

    return decorate


class LocalizedContext(QObject):
    """Root context object that makes the i18n functions callable from QML."""

    def __init__(self, engine: QQmlEngine):
        super().__init__(engine)
        self._engine = engine

    def _translated(self, text: str) -> str:
        # Makes the calling binding re-evaluate on engine.retranslate().
        self._engine.markCurrentFunctionAsTranslationBinding()
        return text

    @_overloads(str)
    def i18n(self, text, *args):
        return self._translated(i18n(text, *args))

    @_overloads(str, str)
    def i18nc(self, context, text, *args):
        return self._translated(i18nc(context, text, *args))

    @_overloads(str, str, "QVariant")
    def i18np(self, singular, plural, count, *args):
        return self._translated(i18np(singular, plural, count, *args))

    @_overloads(str, str, str, "QVariant")
    def i18ncp(self, context, singular, plural, count, *args):
        return self._translated(i18ncp(context, singular, plural, count, *args))


def setup_localized_context(engine: QQmlEngine) -> None:
    """Makes i18n() and friends available to QML loaded in engine."""
    engine.rootContext().setContextObject(LocalizedContext(engine))
    _engines.append(engine)
