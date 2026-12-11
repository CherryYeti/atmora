"""Checks Nexus Mods for newer files of the installed mods.

Mods whose Nexus Mods file is known (from an nxm:// download or the MD5
lookup of their archive) are checked. To stay well within Nexus Mods' limits,
a check only runs when the user asks for it, at most once every
CHECK_INTERVAL_SECONDS, and asks for the file lists of BATCH_SIZE mods per
request, one request after another. The result is kept in each mod's meta.ini
(newestVersion and newestFileId, as Mod Organizer 2 keeps newestVersion), so
it survives restarts without asking again.
"""

import json
import logging
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply
from PySide6.QtQml import QmlElement, QmlSingleton

from atmora import nexus
from atmora.appconfig import read_setting, write_setting
from atmora.i18n import i18n, i18np
from atmora.installer import InstanceInfo
from atmora.modlist import read_mods
from atmora.settings import read_ini, write_ini

QML_IMPORT_NAME = "com.cherryyeti.atmora"
QML_IMPORT_MAJOR_VERSION = 1

log = logging.getLogger(__name__)

CHECK_INTERVAL_SECONDS = 15 * 60
BATCH_SIZE = 25
# Pause between the requests of one check.
BATCH_DELAY_MS = 1000
# Game domains for meta.ini files that name the edition instead.
EDITION_DOMAINS = {"SkyrimSE": "skyrimspecialedition", "SkyrimVR": "skyrimspecialedition", "Skyrim": "skyrim"}


def installed_nexus_file(mod: Path) -> tuple[str, int, int] | None:
    """(game domain, mod ID, file ID) of the Nexus Mods file a mod was
    installed from, or None if unknown."""
    meta = read_ini(mod / "meta.ini")
    domain = meta.get("General", "gameName", fallback="")
    domain = EDITION_DOMAINS.get(domain, domain)
    try:
        mod_id = int(meta.get("General", "modid", fallback="0") or 0)
        file_id = int(meta.get("installedFiles", "1\\fileid", fallback="0") or 0)
    except ValueError:
        return None
    if domain not in nexus.GAME_IDS or mod_id <= 0 or file_id <= 0:
        return None
    return domain, mod_id, file_id


def save_result(mod: Path, newest: dict | None) -> None:
    meta = read_ini(mod / "meta.ini")
    if not meta.has_section("General"):
        meta.add_section("General")
    meta["General"].update({
        "newestVersion": str(newest.get("version") or "") if newest else "",
        "newestFileId": str(newest.get("fileId") or "") if newest else "",
        "lastNexusQuery": time.strftime("%Y-%m-%dT%H:%M:%S"),
    })
    write_ini(mod / "meta.ini", meta)


@QmlElement
@QmlSingleton
class ModUpdates(QObject):
    busyChanged = Signal()
    # Emitted when a check ends, with a message for the user.
    finished = Signal(str, arguments=["message"])

    def __init__(self, parent=None):
        super().__init__(parent)
        self._network = QNetworkAccessManager(self)
        self._busy = False
        # [(game domain, mod ID)] still to ask about, and the installed mods
        # per Nexus mod: { (domain, mod ID): [(mod folder, file ID)] }.
        self._queue: list[tuple[str, int]] = []
        self._installed: dict[tuple[str, int], list[tuple[Path, int]]] = {}
        self._updates = 0

    busy = Property(bool, lambda self: self._busy, notify=busyChanged)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.busyChanged.emit()

    @Slot()
    def check(self) -> None:
        if self._busy:
            return
        last = float(read_setting("LastModUpdateCheck", "0") or 0)
        wait = CHECK_INTERVAL_SECONDS - (time.time() - last)
        if wait > 0:
            minutes = int(wait // 60) + 1
            self.finished.emit(i18np("Updates were checked recently. To go easy on Nexus Mods, check again in %1 minute.",
                                     "Updates were checked recently. To go easy on Nexus Mods, check again in %1 minutes.", minutes))
            return
        instance = InstanceInfo(read_setting("CurrentInstance"))
        self._installed = {}
        if instance.mods and instance.profile:
            for mod in read_mods(instance.mods, instance.profile):
                if file := installed_nexus_file(instance.mods / mod["name"]):
                    self._installed.setdefault(file[:2], []).append((instance.mods / mod["name"], file[2]))
        if not self._installed:
            self.finished.emit(i18n("None of the installed mods is known on Nexus Mods. Mods are known when downloaded from Nexus Mods or when their archive was found there."))
            return
        write_setting("LastModUpdateCheck", str(int(time.time())))
        self._queue = list(self._installed)
        self._updates = 0
        self._set_busy(True)
        self._send_next()

    def _send_next(self) -> None:
        batch, self._queue = self._queue[:BATCH_SIZE], self._queue[BATCH_SIZE:]
        log.info("Checking %d mods for updates", len(batch))
        request, body = nexus.mod_files_request(batch)
        reply = self._network.post(request, body)
        reply.finished.connect(lambda: self._on_reply(reply, batch))

    def _on_reply(self, reply: QNetworkReply, batch: list[tuple[str, int]]) -> None:
        reply.deleteLater()
        if reply.error() != QNetworkReply.NetworkError.NoError:
            self._set_busy(False)
            self.finished.emit(i18n("Could not check for updates: %1", nexus.reply_error(reply)))
            return
        try:
            data = json.loads(reply.readAll().data()).get("data") or {}
        except ValueError:
            data = {}
        for index, key in enumerate(batch):
            files = data.get(f"m{index}")
            if files is None:
                # Nexus Mods did not answer for this mod; keep what is known.
                continue
            for mod, file_id in self._installed[key]:
                newest = nexus.newest_file(files, file_id)
                self._updates += newest is not None
                try:
                    save_result(mod, newest)
                except OSError as error:
                    log.warning("Could not save the update check for %s: %s", mod, error)
        if self._queue:
            QTimer.singleShot(BATCH_DELAY_MS, self._send_next)
            return
        self._set_busy(False)
        self.finished.emit(
            i18np("%1 mod has an update.", "%1 mods have updates.", self._updates) if self._updates else i18n("All mods known on Nexus Mods are up to date.")
        )
