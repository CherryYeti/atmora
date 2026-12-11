"""The game's INI files, for the INI editor, and backups of the mod list and
load order.

The INI files live in Documents/My Games/<game> in the game's Proton prefix.
Saving one first keeps the previous version next to it (<name>.atmora-backup).

A backup copies the profile's modlist.txt and the game's plugins.txt into the
profile's backups/<date and time> folder; restoring copies them back.
"""

import shutil
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import QmlElement, QmlSingleton

from atmora.appconfig import read_setting
from atmora.i18n import i18n
from atmora.installer import InstanceInfo
from atmora.modlist import plugins_txt_path, prefix_path, read_lines
from atmora.scriptextender import LOG_FOLDERS

QML_IMPORT_NAME = "com.cherryyeti.atmora"
QML_IMPORT_MAJOR_VERSION = 1

# The INI files the game reads, per edition (the Custom one overrides the
# others and is where tweaks are best kept).
INI_FILES = {
    "SkyrimSE": ["Skyrim.ini", "SkyrimPrefs.ini", "SkyrimCustom.ini"],
    "SkyrimVR": ["SkyrimVR.ini", "SkyrimPrefs.ini", "SkyrimCustom.ini"],
    "Skyrim": ["Skyrim.ini", "SkyrimPrefs.ini"],
}
BACKUPS_FOLDER = "backups"


def ini_folder(instance: InstanceInfo) -> Path | None:
    prefix = prefix_path(instance.game_name, str(instance.game))
    if prefix is None or instance.game_name not in LOG_FOLDERS:
        return None
    return prefix / "drive_c/users/steamuser/Documents/My Games" / LOG_FOLDERS[instance.game_name]


def create_backup(instance: InstanceInfo) -> str:
    """Backs up modlist.txt and plugins.txt; returns the backup's name."""
    name = time.strftime("%Y-%m-%d %H.%M.%S")
    folder = instance.profile / BACKUPS_FOLDER / name
    folder.mkdir(parents=True, exist_ok=True)
    if (instance.profile / "modlist.txt").exists():
        shutil.copy2(instance.profile / "modlist.txt", folder / "modlist.txt")
    plugins_txt = plugins_txt_path(instance.game_name, prefix_path(instance.game_name, str(instance.game)))
    if plugins_txt and plugins_txt.exists():
        shutil.copy2(plugins_txt, folder / "plugins.txt")
    return name


def list_backups(instance: InstanceInfo) -> list[dict]:
    """[{ name, mods, plugins }], newest first; mods and plugins count the
    lines the backup has."""
    folder = instance.profile / BACKUPS_FOLDER if instance.profile else None
    try:
        backups = sorted((entry for entry in folder.iterdir() if entry.is_dir()), reverse=True) if folder else []
    except OSError:
        return []
    return [
        {
            "name": backup.name,
            "mods": len([line for line in read_lines(backup / "modlist.txt") if line[:1] in "+-"]),
            "plugins": len(read_lines(backup / "plugins.txt")),
        }
        for backup in backups
    ]


def restore_backup(instance: InstanceInfo, name: str) -> None:
    """Copies a backup's files back, after backing up the current ones."""
    folder = instance.profile / BACKUPS_FOLDER / Path(name).name
    if not folder.is_dir():
        raise OSError(i18n("There is no backup called %1.", name))
    create_backup(instance)
    if (folder / "modlist.txt").exists():
        shutil.copy2(folder / "modlist.txt", instance.profile / "modlist.txt")
    plugins_txt = plugins_txt_path(instance.game_name, prefix_path(instance.game_name, str(instance.game)))
    if plugins_txt and (folder / "plugins.txt").exists():
        plugins_txt.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(folder / "plugins.txt", plugins_txt)


@QmlElement
@QmlSingleton
class GameFiles(QObject):
    changed = Signal()

    def _instance(self) -> InstanceInfo:
        return InstanceInfo(read_setting("CurrentInstance"))

    @Property("QStringList", notify=changed)
    def iniFiles(self) -> list[str]:
        """The INI files the game reads, whether they exist yet or not."""
        return INI_FILES.get(self._instance().game_name, [])

    @Slot(str, result=str)
    def readIni(self, name: str) -> str:
        folder = ini_folder(self._instance())
        try:
            return (folder / Path(name).name).read_text(encoding="utf-8-sig", errors="replace") if folder else ""
        except OSError:
            # Not created yet; saving creates it.
            return ""

    @Slot(str, str, result=str)
    def writeIni(self, name: str, text: str) -> str:
        """Saves an INI file, keeping the previous version as
        <name>.atmora-backup. Returns a user-facing error, or ""."""
        folder = ini_folder(self._instance())
        if folder is None or Path(name).name not in self.iniFiles:
            return i18n("The game's INI folder was not found.")
        path = folder / Path(name).name
        try:
            folder.mkdir(parents=True, exist_ok=True)
            if path.exists():
                shutil.copy2(path, path.with_name(path.name + ".atmora-backup"))
            # The game writes Windows line endings.
            path.write_text(text.replace("\r\n", "\n").replace("\n", "\r\n"), encoding="utf-8")
        except OSError as error:
            return i18n("Could not save %1: %2", path.name, error.strerror or str(error))
        return ""

    @Property("QVariantList", notify=changed)
    def backups(self) -> list[dict]:
        return list_backups(self._instance())

    @Slot(result=str)
    def createBackup(self) -> str:
        """Returns a user-facing error, or ""."""
        try:
            create_backup(self._instance())
        except OSError as error:
            return i18n("Could not create the backup: %1", error.strerror or str(error))
        finally:
            self.changed.emit()
        return ""

    @Slot(str, result=str)
    def restoreBackup(self, name: str) -> str:
        """Returns a user-facing error, or ""."""
        try:
            restore_backup(self._instance(), name)
        except OSError as error:
            return i18n("Could not restore the backup: %1", error.strerror or str(error))
        finally:
            self.changed.emit()
        return ""

    @Slot(str)
    def deleteBackup(self, name: str) -> None:
        profile = self._instance().profile
        if profile:
            shutil.rmtree(profile / BACKUPS_FOLDER / Path(name).name, ignore_errors=True)
        self.changed.emit()
