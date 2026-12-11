"""Sorts the plugin load order with LOOT.

LOOT reads the plugins in the game's Data folder and writes the sorted order
to plugins.txt in the game's Proton prefix. It finds Steam games and their
prefix by itself; --game-path is not passed, since LOOT only accepts it for a
game already in its settings, so it fails on LOOT's first start. The mods'
plugins are only in Data while mounted, so Atmora mounts the enabled mods,
runs LOOT with --auto-sort (sort, apply, quit) and unmounts them again. LOOT is used from the PATH (a distribution package) or as the Flathub
app io.github.loot.loot.
"""

import logging
import shutil
import subprocess

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import QmlElement, QmlSingleton

from atmora.appconfig import read_setting
from atmora.background import Background
from atmora.deploy import mount_instance, unmount_instance
from atmora.i18n import i18n
from atmora.installer import InstanceInfo
from atmora.modlist import plugins_txt_path, prefix_path

QML_IMPORT_NAME = "com.cherryyeti.atmora"
QML_IMPORT_MAJOR_VERSION = 1

log = logging.getLogger(__name__)

FLATPAK_ID = "io.github.loot.loot"
# LOOT's game identifiers (its default folder names) per edition.
GAMES = {"SkyrimSE": "Skyrim Special Edition", "Skyrim": "Skyrim", "SkyrimVR": "Skyrim VR"}


def loot_command() -> list[str]:
    """The command that starts LOOT, or [] if it is not installed."""
    if loot := shutil.which("loot"):
        return [loot]
    flatpak = shutil.which("flatpak")
    if flatpak and subprocess.run([flatpak, "info", FLATPAK_ID], capture_output=True).returncode == 0:
        return [flatpak, "run", FLATPAK_ID]
    return []


def sort_load_order(instance_name: str) -> str:
    """Mounts the instance's mods, has LOOT sort and save the load order,
    and unmounts them. Returns a user-facing error, or "". Blocks until LOOT
    exits, which can take a while: run it on a thread."""
    command = loot_command()
    if not command:
        return i18n("LOOT is not installed. Install it from Flathub (io.github.loot.loot) or your distribution, then try again.")
    instance = InstanceInfo(instance_name)
    if instance.game_name not in GAMES:
        return i18n("LOOT does not support this game.")
    error, _ = mount_instance()
    if error:
        return error
    # Mounting adds new plugins to plugins.txt, so compare after it.
    plugins_txt = plugins_txt_path(instance.game_name, prefix_path(instance.game_name, str(instance.game)))
    before = plugins_txt.stat().st_mtime_ns if plugins_txt and plugins_txt.exists() else None
    try:
        arguments = [*command, f"--game={GAMES[instance.game_name]}", "--auto-sort"]
        log.info("Running %s", arguments)
        result = subprocess.run(arguments, capture_output=True, text=True, errors="replace")
    except OSError as exception:
        return i18n("Could not start LOOT: %1", exception.strerror or str(exception))
    finally:
        unmount_instance()
    if result.returncode != 0:
        details = (result.stderr or result.stdout).strip().splitlines()
        return i18n("LOOT could not sort the load order (exit code %1). %2", result.returncode, details[-1] if details else "")
    # When a step fails, LOOT shows the error and stays open instead, and
    # exits normally once closed.
    after = plugins_txt.stat().st_mtime_ns if plugins_txt and plugins_txt.exists() else None
    if plugins_txt is not None and after == before:
        # Also when the order was already sorted, so worded for both.
        return i18n("LOOT did not change the load order. If its window showed an error (e.g. missing masters), fix that and sort again; otherwise the order was already sorted.")
    return ""


@QmlElement
@QmlSingleton
class Loot(QObject):
    busyChanged = Signal()
    # Emitted when sorting ends; error is "" on success.
    finished = Signal(str, arguments=["error"])

    def __init__(self, parent=None):
        super().__init__(parent)
        self._background = Background(self)
        self._busy = False

    busy = Property(bool, lambda self: self._busy, notify=busyChanged)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.busyChanged.emit()

    @Slot()
    def sort(self) -> None:
        if self._busy:
            return
        self._set_busy(True)
        instance = read_setting("CurrentInstance")

        def done(result: str | None, error: str) -> None:
            self._set_busy(False)
            self.finished.emit(result or error)

        self._background.run(lambda: sort_load_order(instance), done)
