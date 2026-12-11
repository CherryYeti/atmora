"""Finds Skyrim installations and creates instances, modelled on Mod
Organizer 2's global instances.

An instance lives in instancesDirectory/<name> and holds atmora.ini. Its data
(downloads, mods, profiles, overwrite) lives under the base directory, which
defaults to the instance folder but can be moved elsewhere.
"""

import configparser
import os
import re
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Property, QObject, QStandardPaths, Slot
from PySide6.QtQml import QmlElement, QmlSingleton

from atmora.i18n import i18n
from atmora.settings import read_ini, to_ini, write_ini

QML_IMPORT_NAME = "com.cherryyeti.atmora"
QML_IMPORT_MAJOR_VERSION = 1

BASE_DIR_PLACEHOLDER = "%BASE_DIR%"
INSTANCE_CONFIG_FILE = "atmora.ini"
DEFAULT_PROFILE = "Default"


@dataclass(frozen=True)
class SkyrimEdition:
    id: str
    game_name: str
    steam_folder: str
    executable: str

    def to_map(self, path: Path) -> dict:
        return {"edition": self.id, "gameName": self.game_name, "path": str(path)}


EDITIONS = (
    SkyrimEdition("SkyrimSE", "Skyrim Special Edition", "Skyrim Special Edition", "SkyrimSE.exe"),
    SkyrimEdition("Skyrim", "Skyrim", "Skyrim", "TESV.exe"),
    SkyrimEdition("SkyrimVR", "Skyrim VR", "SkyrimVR", "SkyrimVR.exe"),
)

_LIBRARY_PATH = re.compile(r'"path"\s+"([^"]+)"')
# Also rejects characters Windows forbids, so instances can be shared.
_INVALID_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def data_home() -> Path:
    """The user's $XDG_DATA_HOME."""
    value = os.environ.get("XDG_DATA_HOME", "")
    # The XDG spec says relative paths are invalid and must be ignored.
    if value and os.path.isabs(value):
        return Path(value)
    return Path.home() / ".local/share"


def steam_roots() -> list[Path]:
    """Native and Flatpak (com.valvesoftware.Steam) Steam installs.

    Native Steam installs into $XDG_DATA_HOME/Steam and keeps a ~/.steam/steam
    symlink to it. Flatpak Steam always uses its own fixed folder.
    """
    home = Path.home()
    return [
        data_home() / "Steam",
        home / ".steam/steam",
        home / ".var/app/com.valvesoftware.Steam/.local/share/Steam",
    ]


def steam_libraries(root: Path) -> list[Path]:
    """The Steam root plus every library listed in its libraryfolders.vdf."""
    libraries = [root]
    try:
        content = (root / "steamapps/libraryfolders.vdf").read_text(encoding="utf-8")
    except OSError:
        return libraries
    libraries += [Path(match.replace("\\\\", "\\")) for match in _LIBRARY_PATH.findall(content)]
    return libraries


def all_steam_libraries() -> list[tuple[Path, bool]]:
    """Unique Steam libraries across all Steam installs, with whether each one
    can be read. Libraries on drives that are not mounted are still listed in
    libraryfolders.vdf."""
    result = []
    seen = set()
    for root in steam_roots():
        if not (root / "steamapps").exists():
            continue
        for library in steam_libraries(root):
            steamapps = library / "steamapps"
            key = steamapps.resolve() if steamapps.exists() else Path(os.path.normpath(library))
            if key in seen:
                continue
            seen.add(key)
            readable = steamapps.is_dir() and os.access(steamapps, os.R_OK | os.X_OK)
            result.append((Path(os.path.normpath(library)), readable))
    return result


def instances_directory() -> Path:
    """$XDG_DATA_HOME/atmora/instances"""
    data = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericDataLocation)
    return Path(data) / "atmora/instances"


def instance_directory(instance_name: str, key: str) -> Path | None:
    """One of an existing instance's data folders (key is e.g.
    "downloadsDirectory" or "modsDirectory"), or None."""
    if not instance_name:
        return None
    config = read_ini(instances_directory() / instance_name / INSTANCE_CONFIG_FILE)
    base = config.get("Paths", "baseDirectory", fallback="")
    path = config.get("Paths", key, fallback="")
    if not base or not path:
        return None
    return Path(os.path.normpath(path.replace(BASE_DIR_PLACEHOLDER, base)))


def downloads_directory(instance_name: str) -> Path | None:
    """The downloads folder of an existing instance, or None."""
    return instance_directory(instance_name, "downloadsDirectory")


def contains_file(directory: Path, file_name: str) -> bool:
    """Case-insensitive, since game files may come from case-insensitive file
    systems."""
    try:
        return any(entry.is_file() and entry.name.lower() == file_name.lower() for entry in directory.iterdir())
    except OSError:
        return False


@QmlElement
@QmlSingleton
class InstanceManager(QObject):
    def _get_instances_directory(self) -> str:
        return str(instances_directory())

    instancesDirectory = Property(str, _get_instances_directory, constant=True)

    @Slot(result="QVariantList")
    def detectGames(self) -> list:
        """Skyrim installations found in Steam libraries: a list of
        { edition, gameName, path } maps."""
        games = []
        for library, readable in all_steam_libraries():
            if not readable:
                continue
            for edition in EDITIONS:
                game_dir = library / "steamapps/common" / edition.steam_folder
                if contains_file(game_dir, edition.executable):
                    games.append(edition.to_map(game_dir.resolve()))
        return games

    @Slot(result="QStringList")
    def inaccessibleSteamLibraries(self) -> list:
        """Steam libraries listed by Steam that cannot be read, typically on
        drives that are not mounted."""
        return [str(library) for library, readable in all_steam_libraries() if not readable]

    @Slot(str, result="QVariantMap")
    def identifyGame(self, path: str) -> dict:
        """The Skyrim edition installed in path as { edition, gameName, path },
        or an empty map if no Skyrim executable is found there."""
        directory = Path(path)
        for edition in EDITIONS:
            if contains_file(directory, edition.executable):
                return edition.to_map(directory.absolute())
        return {}

    @Slot(str, result=str)
    def validateName(self, name: str) -> str:
        """A user-facing error if name cannot be used, otherwise empty."""
        name = name.strip()
        if not name:
            return i18n("The instance name cannot be empty.")
        if _INVALID_NAME.search(name) or name in (".", ".."):
            return i18n("The name contains invalid characters. It must be a valid folder name.")
        if Path(self.instancePath(name)).exists():
            return i18n("There is already an instance with this name.")
        return ""

    @Slot(str, result=str)
    def instancePath(self, name: str) -> str:
        return str(Path(self._get_instances_directory()) / name.strip())

    @Slot(str, result=bool)
    def isNonEmptyPath(self, path: str) -> bool:
        """True if path exists and is not an empty directory."""
        if not path:
            return False
        target = Path(path)
        if not target.exists():
            return False
        return not target.is_dir() or any(target.iterdir())

    @Slot(str, str, result=str)
    def resolvePath(self, path: str, base_directory: str) -> str:
        """Replaces %BASE_DIR% in path with base_directory."""
        return os.path.normpath(path.replace(BASE_DIR_PLACEHOLDER, base_directory))

    @Slot("QVariantMap", result=str)
    def createInstance(self, settings: dict) -> str:
        """Creates the instance folders, atmora.ini and a Default profile.

        settings keys: name, edition, gameName, gamePath, protonPath, baseDirectory,
        downloadsDirectory, modsDirectory, profilesDirectory,
        overwriteDirectory (these four may use %BASE_DIR%), localSettings,
        localSaves, archiveInvalidation.

        Returns a user-facing error, or an empty string on success.
        """
        name = str(settings.get("name", "")).strip()
        if error := self.validateName(name):
            return error

        instance_dir = Path(self.instancePath(name))
        base_dir = str(settings.get("baseDirectory", "")).strip()
        if not base_dir:
            return i18n("The base directory cannot be empty.")
        base_dir = os.path.normpath(base_dir)

        data_keys = ("downloadsDirectory", "modsDirectory", "profilesDirectory", "overwriteDirectory")
        resolved = {key: Path(self.resolvePath(str(settings.get(key, "")), base_dir)) for key in data_keys}
        profile_dir = resolved["profilesDirectory"] / DEFAULT_PROFILE

        for folder in (instance_dir, Path(base_dir), *resolved.values(), profile_dir):
            try:
                folder.mkdir(parents=True, exist_ok=True)
            except OSError:
                return i18n("Could not create the folder %1.", str(folder))

        # Paths are stored as entered, keeping %BASE_DIR%, so moving the base
        # directory only needs one setting changed.
        instance_config = configparser.ConfigParser(interpolation=None)
        instance_config.optionxform = str
        instance_config["General"] = {
            "gameEdition": str(settings.get("edition", "")),
            "gameName": str(settings.get("gameName", "")),
            "gamePath": str(settings.get("gamePath", "")),
            "selectedProfile": DEFAULT_PROFILE,
            "protonPath": str(settings.get("protonPath", "")),
        }
        instance_config["Paths"] = {"baseDirectory": base_dir, **{key: str(settings.get(key, "")) for key in data_keys}}

        profile_config = configparser.ConfigParser(interpolation=None)
        profile_config.optionxform = str
        profile_config["General"] = {
            "LocalSettings": to_ini(bool(settings.get("localSettings"))),
            "LocalSaves": to_ini(bool(settings.get("localSaves"))),
            "AutomaticArchiveInvalidation": to_ini(bool(settings.get("archiveInvalidation"))),
        }

        for path, config in ((instance_dir / INSTANCE_CONFIG_FILE, instance_config), (profile_dir / "settings.ini", profile_config)):
            try:
                write_ini(path, config)
            except OSError:
                return i18n("Could not write %1.", str(path))

        mod_list = profile_dir / "modlist.txt"
        try:
            mod_list.touch()
        except OSError:
            return i18n("Could not create %1.", str(mod_list))

        return ""
