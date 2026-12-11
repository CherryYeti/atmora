"""Downloads mods from nxm:// links into the current instance's downloads
folder, and adds archives the user downloaded elsewhere.

Like Mod Organizer 2, each archive's Nexus Mods details are kept next to it in
"<archive>.meta" (an INI file with a [General] section). Archives from nxm://
links know their mod and file; other archives are looked up on Nexus Mods by
their MD5 hash, the only hash Nexus Mods indexes.
"""

import configparser
import hashlib
import json
import logging
import os
import shutil
import time
from pathlib import Path

from PySide6.QtCore import Property, QFile, QIODevice, QLocale, QObject, QStandardPaths, QUrl, Signal, Slot
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtQml import QmlElement, QmlSingleton
from PySide6.QtWidgets import QFileDialog

from atmora import nexus
from atmora.appconfig import read_setting
from atmora.background import Background
from atmora.i18n import i18n
from atmora.instancemanager import downloads_directory, instance_directory
from atmora.settings import read_ini, write_ini

QML_IMPORT_NAME = "com.cherryyeti.atmora"
QML_IMPORT_MAJOR_VERSION = 1

log = logging.getLogger(__name__)

# How often the shown download speed is recalculated.
SPEED_INTERVAL_SECONDS = 0.5


def data_size(size: int) -> str:
    """size in bytes as e.g. "6.3 MB", following the UI language."""
    return QLocale().formattedDataSize(size, 1, QLocale.DataSizeFormat.DataSizeSIFormat)


def meta_path(archive: Path) -> Path:
    return archive.with_name(archive.name + ".meta")


def read_archive_meta(archive: Path) -> configparser.ConfigParser:
    return read_ini(meta_path(archive))


def write_archive_meta(archive: Path, values: dict) -> None:
    """Adds values to the [General] section of the archive's .meta file."""
    meta = read_archive_meta(archive)
    if not meta.has_section("General"):
        meta.add_section("General")
    meta["General"].update(values)
    write_ini(meta_path(archive), meta)


def installed_archives() -> set[str]:
    """The archives the current instance's mods were installed from, by file
    name, as each mod's meta.ini records it (installationFile). This rather
    than the archives' own "installed" flags decides what shows as
    installed: a flag goes stale when a mod is replaced by another version
    or removed outside Atmora."""
    mods = instance_directory(read_setting("CurrentInstance"), "modsDirectory")
    try:
        folders = [entry for entry in mods.iterdir() if entry.is_dir()] if mods else []
    except OSError:
        return set()
    names = (read_ini(folder / "meta.ini").get("General", "installationFile", fallback="") for folder in folders)
    return {Path(name).name for name in names if name}


def file_md5(path: Path) -> str:
    digest = hashlib.md5(usedforsecurity=False)
    with path.open("rb") as file:
        while chunk := file.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def unique_path(directory: Path, name: str) -> Path:
    """directory/name, or directory/"stem (n).suffix" if that exists."""
    path = directory / name
    stem, suffix = path.stem, path.suffix
    counter = 1
    while path.exists() or path.with_name(path.name + ".part").exists():
        path = directory / f"{stem} ({counter}){suffix}"
        counter += 1
    return path


@QmlElement
@QmlSingleton
class Downloads(QObject):
    downloadsChanged = Signal()
    # An archive added with addArchiveToInstall() is ready to install.
    readyToInstall = Signal(str, arguments=["path"])

    def __init__(self, parent=None):
        super().__init__(parent)
        self._network = QNetworkAccessManager(self)
        self._background = Background(self)
        # Added archives to emit readyToInstall for once looked up.
        self._install_after: set[str] = set()
        # Per entry id: how to retry it ("retry") and, while a download
        # transfers or is paused, its reply, part file, target and offset.
        self._jobs: dict[int, dict] = {}
        self._next_id = 0
        # Each entry: { id, name, state, progress, detail, error, path,
        # modName, version, url, installed, status, hidden, lookup, added }, where state is "resolving",
        # "downloading", "paused", "copying", "done" or "failed", detail is the size
        # and speed text, the next four come from the .meta file, and lookup
        # is "", "busy" or "notFound" for the Nexus Mods lookup. added is when
        # the archive arrived, in seconds since the epoch (the file's time).
        self._downloads: list[dict] = []
        self._load_existing()

    def _load_existing(self) -> None:
        """Lists archives already in the downloads folder, like Mod Organizer
        2's Downloads tab, newest first."""
        directory = downloads_directory(read_setting("CurrentInstance"))
        try:
            files = [entry for entry in directory.iterdir() if entry.is_file() and entry.suffix not in (".part", ".meta")] if directory else []
        except OSError:
            files = []
        installed = installed_archives()
        for file in sorted(files, key=lambda entry: entry.stat().st_mtime, reverse=True):
            status = file.stat()
            entry = {"id": self._new_id(), "name": file.name, "state": "done", "progress": 1.0, "detail": data_size(status.st_size), "error": "", "path": str(file), "added": status.st_mtime}
            self._downloads.append(self._with_meta(entry, installed))

    @staticmethod
    def _with_meta(entry: dict, installed: set[str] | None = None) -> dict:
        """entry with the details from its archive's .meta file, and whether
        a mod is installed from it (installed: from installed_archives(),
        read here if not given)."""
        if installed is None:
            installed = installed_archives()
        is_installed = bool(entry["path"]) and Path(entry["path"]).name in installed
        meta = read_archive_meta(Path(entry["path"])) if entry["path"] else None
        get = (lambda key: meta.get("General", key, fallback="")) if meta else (lambda key: "")
        entry.update({
            "modName": get("modName") or get("name"),
            "version": get("version"),
            "url": get("url"),
            "installed": is_installed,
            # Like Mod Organizer 2: "installed", "uninstalled" (installed
            # once, since removed or replaced) or "downloaded" (never).
            "status": "installed" if is_installed else "uninstalled" if "true" in (get("uninstalled"), get("installed")) else "downloaded",
            "lookup": entry.get("lookup", ""),
            # Hidden from the list without deleting the archive, like Mod
            # Organizer 2's "removed" downloads.
            "hidden": get("removed") == "true",
        })
        return entry

    def _new_id(self) -> int:
        self._next_id += 1
        return self._next_id

    def _get_downloads(self) -> list:
        return self._downloads

    downloads = Property("QVariantList", _get_downloads, notify=downloadsChanged)

    def _add(self, name: str) -> dict:
        entry = self._with_meta({"id": self._new_id(), "name": name, "state": "resolving", "progress": -1.0, "detail": "", "error": "", "path": "", "added": time.time()})
        self._downloads.insert(0, entry)
        self.downloadsChanged.emit()
        return entry

    def _update(self, entry: dict, **changes) -> None:
        entry.update(changes)
        self.downloadsChanged.emit()
        if entry["path"] in self._install_after and entry["state"] == "done" and entry.get("lookup") != "busy":
            self._install_after.discard(entry["path"])
            self.readyToInstall.emit(entry["path"])

    def _fail(self, entry: dict, error: str) -> None:
        log.warning("%s failed: %s", entry["name"], error)
        self._update(entry, state="failed", error=error)

    @Slot(str)
    def handleNxmLink(self, url: str) -> None:
        link = nexus.NxmLink.parse(url)
        if link is None:
            self._fail(self._add(url), i18n("This is not a valid Nexus Mods download link."))
            return
        entry = self._add(i18n("Mod %1, file %2", link.mod_id, link.file_id))
        self._jobs[entry["id"]] = {"retry": lambda: self.handleNxmLink(url)}
        if link.game not in nexus.SKYRIM_DOMAINS:
            self._fail(entry, i18n("This link is for %1, but Atmora only manages Skyrim.", link.game))
            return
        target_dir = downloads_directory(read_setting("CurrentInstance"))
        if target_dir is None:
            self._fail(entry, i18n("Create an instance before downloading mods."))
            return
        api_key = nexus.stored_api_key()
        if not api_key:
            self._fail(entry, i18n("Connect your Nexus Mods account first, from the menu's Nexus Mods Account item."))
            return

        # The CDN serves files under random names, so ask Nexus for the file's
        # name and version first.
        info = self._network.get(nexus.api_request(f"/games/{link.game}/mods/{link.mod_id}/files/{link.file_id}.json", api_key))
        info.finished.connect(lambda: self._on_file_info(info, link, api_key, entry, target_dir))

    @Slot(result=int)
    def chooseArchives(self) -> int:
        """Asks for archives to add and adds them; returns how many."""
        start = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
        paths, _ = QFileDialog.getOpenFileNames(
            None, i18n("Add Mod Archives"), start, ";;".join((i18n("Archives (*.7z *.zip *.rar)"), i18n("All files (*)")))
        )
        log.info("Add Archives: chosen %s", paths)
        for path in paths:
            self.addArchive(path)
        return len(paths)

    @Slot(str)
    def addArchive(self, url: str) -> None:
        """Copies an archive the user picked into the downloads folder, then
        looks it up on Nexus Mods."""
        self._add_archive(url, install=False)

    @Slot(str)
    def addArchiveToInstall(self, url: str) -> None:
        """Like addArchive(), then emits readyToInstall once the archive is
        copied and looked up (so the install dialog has its Nexus Mods
        name), e.g. for archives dropped onto the window."""
        self._add_archive(url, install=True)

    def _add_archive(self, url: str, install: bool) -> None:
        source = Path(QUrl(url).toLocalFile() or url)
        log.info("Adding archive %s (from %r)", source, url)
        entry = self._add(source.name)
        self._jobs[entry["id"]] = {"retry": lambda: self._add_archive(url, install)}
        log.debug("%s exists: %s, readable: %s", source, source.exists(), os.access(source, os.R_OK))
        if not os.access(source, os.R_OK) or not source.is_file():
            self._fail(entry, i18n("Cannot read %1.", str(source)))
            return
        target_dir = downloads_directory(read_setting("CurrentInstance"))
        log.debug("Downloads folder: %s", target_dir)
        if target_dir is None:
            self._fail(entry, i18n("Create an instance before adding mods."))
            return
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            self._fail(entry, i18n("Could not create the folder %1.", str(target_dir)))
            return
        target = unique_path(target_dir, source.name)
        self._update(entry, state="copying", name=target.name)

        def copied(_, error: str) -> None:
            if error:
                self._fail(entry, i18n("Could not copy %1: %2", source.name, error))
                return
            log.info("Copied %s to %s", source, target)
            self._update(entry, state="done", progress=1.0, path=str(target), detail=data_size(target.stat().st_size))
            self.lookUp(str(target))
            if install:
                # Emitted by _update() once the lookup ends, however it ends.
                self._install_after.add(str(target))

        def copy() -> None:
            shutil.copy2(source, target)
            # The file's time is when it was added, as for downloads.
            os.utime(target)

        self._background.run(copy, copied)

    @Slot(str)
    def lookUp(self, path: str) -> None:
        """Identifies an archive on Nexus Mods by its MD5 hash and saves the
        details in its .meta file."""
        entry = next((item for item in self._downloads if item["path"] == path), None)
        if entry is None or entry["lookup"] == "busy":
            log.debug("Not looking up %s: %s", path, "unknown archive" if entry is None else "lookup running")
            return
        log.info("Looking up %s on Nexus Mods", path)
        self._update(entry, lookup="busy", error="")

        def hashed(md5: str | None, error: str) -> None:
            if error:
                self._update(entry, lookup="", error=i18n("Could not read %1: %2", Path(path).name, error))
                return
            log.debug("MD5 of %s: %s", path, md5)
            request, body = nexus.file_hash_request(md5)
            reply = self._network.post(request, body)
            reply.finished.connect(lambda: self._on_looked_up(reply, entry))

        self._background.run(lambda: file_md5(Path(path)), hashed)

    def _on_looked_up(self, reply: QNetworkReply, entry: dict) -> None:
        reply.deleteLater()
        if entry not in self._downloads:
            # Deleted while the lookup ran.
            return
        if reply.error() != QNetworkReply.NetworkError.NoError:
            log.warning("Nexus Mods lookup of %s failed: %s", entry["path"], reply.errorString())
            self._update(entry, lookup="", error=i18n("Could not reach Nexus Mods: %1", reply.errorString()))
            return
        archive = Path(entry["path"])
        details = nexus.parse_file_hash(reply.readAll().data(), archive.name)
        log.info("Nexus Mods lookup of %s: %s", archive.name, details)
        if details is None:
            self._update(entry, lookup="notFound")
            return
        try:
            write_archive_meta(archive, details)
        except OSError as error:
            self._update(entry, lookup="", error=i18n("Could not write %1: %2", str(meta_path(archive)), error.strerror or str(error)))
            return
        self._update(entry, **self._with_meta(dict(entry, lookup="")))

    @Slot()
    def refreshAll(self) -> None:
        """Rereads every finished archive's details and install state, e.g.
        after installing or uninstalling mods."""
        installed = installed_archives()
        for entry in self._downloads:
            if entry["state"] == "done":
                entry.update(self._with_meta(dict(entry), installed))
        self.downloadsChanged.emit()

    @Slot(str)
    def refreshArchive(self, path: str) -> None:
        """Rereads an archive's .meta file, e.g. after installing it."""
        for entry in self._downloads:
            if entry["path"] == path:
                self._update(entry, **self._with_meta(dict(entry)))

    @Slot(str, result=str)
    def deleteArchive(self, path: str) -> str:
        """Moves a downloaded archive and its .meta file to the trash and
        removes it from the list; mods installed from it stay. Returns a
        user-facing error, or "" on success."""
        entry = next((item for item in self._downloads if item["path"] == path and item["state"] == "done"), None)
        if entry is None:
            return ""
        archive = Path(path)
        log.info("Moving %s to the trash", archive)
        if archive.exists() and not QFile.moveToTrash(str(archive)):
            return i18n("Could not move %1 to the trash.", archive.name)
        if meta_path(archive).exists():
            QFile.moveToTrash(str(meta_path(archive)))
        self._downloads.remove(entry)
        self.downloadsChanged.emit()
        return ""

    def _on_file_info(self, reply: QNetworkReply, link: "nexus.NxmLink", api_key: str, entry: dict, target_dir: Path) -> None:
        reply.deleteLater()
        file_name = ""
        details = {"gameName": link.game, "modID": str(link.mod_id), "fileID": str(link.file_id), "url": f"https://www.nexusmods.com/{link.game}/mods/{link.mod_id}"}
        if reply.error() == QNetworkReply.NetworkError.NoError:
            try:
                info = json.loads(reply.readAll().data())
                file_name = Path(str(info.get("file_name") or "")).name
                name = str(info.get("name") or "").strip()
                version = str(info.get("version") or "").strip()
                details.update(name=name, version=version)
                if name:
                    self._update(entry, name=i18n("%1 %2", name, version) if version else name)
            except (ValueError, AttributeError):
                pass
        # Without the file info the download still works, just named after
        # the CDN's file.
        query = {"key": link.key, "expires": link.expires} if link.key else None
        request = nexus.api_request(f"/games/{link.game}/mods/{link.mod_id}/files/{link.file_id}/download_link.json", api_key, query)
        resolved = self._network.get(request)
        resolved.finished.connect(lambda: self._on_link_resolved(resolved, entry, target_dir, file_name, details))

    def _on_link_resolved(self, reply: QNetworkReply, entry: dict, target_dir: Path, file_name: str, details: dict) -> None:
        reply.deleteLater()
        if reply.error() != QNetworkReply.NetworkError.NoError:
            self._fail(entry, i18n("Nexus Mods refused the download: %1", nexus.reply_error(reply)))
            return
        try:
            mirrors = json.loads(reply.readAll().data())
            url = QUrl(mirrors[0]["URI"])
        except (ValueError, LookupError, TypeError):
            self._fail(entry, i18n("Nexus Mods returned no download location."))
            return

        try:
            target_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            self._fail(entry, i18n("Could not create the folder %1.", str(target_dir)))
            return
        target = unique_path(target_dir, file_name or url.fileName() or "download")
        job = self._jobs.setdefault(entry["id"], {})
        job.update(url=url, part=QFile(str(target) + ".part"), target=target, details=details)
        self._transfer(entry)

    def _transfer(self, entry: dict) -> None:
        """Downloads the entry's file into its .part file, continuing after
        what the part file has, e.g. after a pause."""
        job = self._jobs[entry["id"]]
        part: QFile = job["part"]
        offset = part.size() if part.exists() else 0
        if not part.open(QIODevice.OpenModeFlag.Append if offset else QIODevice.OpenModeFlag.WriteOnly):
            self._fail(entry, i18n("Could not write %1.", part.fileName()))
            return
        job.update(offset=offset, pausing=False)
        self._update(entry, state="downloading", progress=-1.0, error="")

        request = QNetworkRequest(job["url"])
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.NoLessSafeRedirectPolicy)
        if offset:
            request.setRawHeader(b"Range", f"bytes={offset}-".encode())
        download = self._network.get(request)
        job["reply"] = download

        def received_data() -> None:
            # A server that ignores the range sends the whole file again.
            if job["offset"] and download.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute) == 200:
                part.resize(0)
                part.seek(0)
                job["offset"] = 0
            part.write(download.readAll())

        download.readyRead.connect(received_data)
        speed = {"time": time.monotonic(), "bytes": 0, "rate": 0.0}
        download.downloadProgress.connect(
            lambda received, total: self._on_progress(entry, speed, job["offset"] + received, job["offset"] + total if total > 0 else total)
        )
        download.finished.connect(lambda: self._on_downloaded(download, entry))

    @Slot(int)
    def pause(self, entry_id: int) -> None:
        """Stops a download, keeping what it has for resume()."""
        job = self._jobs.get(entry_id, {})
        if job.get("reply") is not None:
            job["pausing"] = True
            job["reply"].abort()

    @Slot(int)
    def resume(self, entry_id: int) -> None:
        entry = self._entry(entry_id)
        if entry is not None and entry["state"] in ("paused", "failed") and "part" in self._jobs.get(entry_id, {}):
            self._transfer(entry)

    @Slot(int)
    def retry(self, entry_id: int) -> None:
        """Retries a failed entry: continues a download that broke off,
        otherwise starts over (a new download link, or copying again)."""
        entry, job = self._entry(entry_id), self._jobs.get(entry_id, {})
        if entry is None or entry["state"] != "failed":
            return
        if job.get("part") is not None and job["part"].exists() and not job.get("resumed_once"):
            # The download location may have expired; then start over next time.
            job["resumed_once"] = True
            self._transfer(entry)
            return
        if "retry" in job:
            self._remove(entry)
            job["retry"]()

    @Slot(int)
    def cancel(self, entry_id: int) -> None:
        """Removes an unfinished or failed entry and its partial file."""
        entry, job = self._entry(entry_id), self._jobs.get(entry_id, {})
        if entry is None or entry["state"] == "done":
            return
        if job.get("reply") is not None and entry["state"] == "downloading":
            job["pausing"] = True
            job["reply"].abort()
        if job.get("part") is not None:
            job["part"].remove()
        self._remove(entry)

    @Slot(str, bool)
    def setHidden(self, path: str, hidden: bool) -> None:
        """Hides a finished archive from the list (or shows it again) without
        deleting it; kept in its .meta file as Mod Organizer 2 does."""
        entry = next((item for item in self._downloads if item["path"] == path), None)
        if entry is None:
            return
        try:
            write_archive_meta(Path(path), {"removed": "true" if hidden else "false"})
        except OSError as error:
            self._update(entry, error=error.strerror or str(error))
            return
        self._update(entry, hidden=hidden)

    def _entry(self, entry_id: int) -> dict | None:
        return next((item for item in self._downloads if item["id"] == entry_id), None)

    def _remove(self, entry: dict) -> None:
        self._downloads.remove(entry)
        self._jobs.pop(entry["id"], None)
        self.downloadsChanged.emit()

    def _on_progress(self, entry: dict, speed: dict, received: int, total: int) -> None:
        now = time.monotonic()
        elapsed = now - speed["time"]
        if elapsed < SPEED_INTERVAL_SECONDS and received != total:
            return
        if elapsed > 0:
            speed["rate"] = (received - speed["bytes"]) / elapsed
        speed["time"], speed["bytes"] = now, received
        rate = data_size(int(speed["rate"]))
        detail = (
            i18n("%1 of %2, %3/s", data_size(received), data_size(total), rate)
            if total > 0
            else i18n("%1, %2/s", data_size(received), rate)
        )
        self._update(entry, progress=received / total if total > 0 else -1.0, detail=detail)

    def _on_downloaded(self, reply: QNetworkReply, entry: dict) -> None:
        reply.deleteLater()
        job = self._jobs.get(entry["id"])
        if job is None or entry not in self._downloads:
            # Cancelled.
            return
        part, target, details = job["part"], job["target"], job["details"]
        job["reply"] = None
        part.write(reply.readAll())
        part.close()
        if job.get("pausing"):
            self._update(entry, state="paused", detail=i18n("%1 downloaded", data_size(part.size())))
            return
        if reply.error() != QNetworkReply.NetworkError.NoError:
            # The part file stays, so retry() can continue it.
            self._fail(entry, i18n("Could not download %1: %2", target.name, reply.errorString()))
            return
        if not part.rename(str(target)):
            self._fail(entry, i18n("Could not write %1.", str(target)))
            return
        self._jobs.pop(entry["id"], None)
        self._update(entry, state="done", progress=1.0, path=str(target), detail=data_size(target.stat().st_size))
        try:
            write_archive_meta(target, details)
        except OSError:
            pass
        self.refreshArchive(str(target))
        # The file info lacks the mod's name, which the lookup adds.
        self.lookUp(str(target))
