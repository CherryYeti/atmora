"""Persistent app settings, stored per the XDG Base Directory spec in
$XDG_CONFIG_HOME/atmorarc (~/.config/atmorarc by default)."""

from pathlib import Path

from PySide6.QtCore import Property, QCollator, QLocale, QObject, QStandardPaths, Signal
from PySide6.QtQml import QmlElement, QmlSingleton

from atmora import i18n
from atmora.i18n import i18nc
from atmora.settings import read_ini, to_ini, write_ini

QML_IMPORT_NAME = "com.cherryyeti.atmora"
QML_IMPORT_MAJOR_VERSION = 1

GENERAL = "General"


def config_path() -> Path:
    return Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericConfigLocation)) / "atmorarc"


def read_setting(key: str, default: str = "") -> str:
    return read_ini(config_path()).get(GENERAL, key, fallback=default)


def write_setting(key: str, value) -> None:
    """Writes key, or removes it when value is None."""
    path = config_path()
    parser = read_ini(path)
    if not parser.has_section(GENERAL):
        parser.add_section(GENERAL)
    if value is None:
        parser.remove_option(GENERAL, key)
    else:
        parser.set(GENERAL, key, to_ini(value))
    write_ini(path, parser)


@QmlElement
@QmlSingleton
class AppConfig(QObject):
    onboardingCompletedChanged = Signal()
    languageChanged = Signal()
    currentInstanceChanged = Signal()

    def _get_onboarding_completed(self) -> bool:
        return read_setting("OnboardingCompleted", "false") == "true"

    def _set_onboarding_completed(self, completed: bool) -> None:
        if completed != self._get_onboarding_completed():
            write_setting("OnboardingCompleted", completed)
            self.onboardingCompletedChanged.emit()

    onboardingCompleted = Property(bool, _get_onboarding_completed, _set_onboarding_completed, notify=onboardingCompletedChanged)

    # UI language code (e.g. "ja"), or empty to follow the system language.
    def _get_language(self) -> str:
        return read_setting("Language")

    def _set_language(self, language: str) -> None:
        if language != self._get_language():
            write_setting("Language", language or None)
            i18n.set_language(language)
            self.languageChanged.emit()

    language = Property(str, _get_language, _set_language, notify=languageChanged)

    # Languages the user can pick: a list of { code, name } maps. The first
    # entry is "System default" with an empty code.
    def _get_available_languages(self) -> list:
        # Strings in the source code are English, so English is always available.
        codes = set(i18n.available_languages()) | {"en_US"}
        languages = []
        for code in codes:
            name = QLocale(code).nativeLanguageName() or code
            languages.append({"code": code, "name": name[:1].upper() + name[1:]})
        collator = QCollator()
        languages.sort(key=lambda language: collator.sortKey(language["name"]))
        return [{"code": "", "name": i18nc("@item:inlistbox", "System default")}, *languages]

    availableLanguages = Property("QVariantList", _get_available_languages, notify=languageChanged)

    # Name of the instance to open on startup.
    def _get_current_instance(self) -> str:
        return read_setting("CurrentInstance")

    def _set_current_instance(self, name: str) -> None:
        if name != self._get_current_instance():
            write_setting("CurrentInstance", name)
            self.currentInstanceChanged.emit()

    currentInstance = Property(str, _get_current_instance, _set_current_instance, notify=currentInstanceChanged)
