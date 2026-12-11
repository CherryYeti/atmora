"""Installs the Skyrim Script Extender (SKSE) into the game folder.

Each SKSE build supports exactly one game version, so the build is chosen from
the version of the game executable. Builds with a direct download are fetched
automatically; builds only published on Nexus Mods have to be downloaded by the
user and installed from the archive.

SKSE archives are .7z files, extracted with bsdtar (libarchive), which most
distributions install by default.
"""

import mmap
import os
import re
import shutil
import struct
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtQml import QmlElement, QmlSingleton

from atmora.i18n import i18n

QML_IMPORT_NAME = "com.cherryyeti.atmora"
QML_IMPORT_MAJOR_VERSION = 1


@dataclass(frozen=True)
class SkseBuild:
    version: str
    # None when the build is only published on Nexus Mods.
    url: str | None


# File name prefix of the SKSE loader and DLL, and the game executable, per
# edition (see instancemanager.EDITIONS).
PREFIXES = {"SkyrimSE": "skse64", "Skyrim": "skse", "SkyrimVR": "sksevr"}
EXECUTABLES = {"SkyrimSE": "SkyrimSE.exe", "Skyrim": "TESV.exe", "SkyrimVR": "SkyrimVR.exe"}

# Current builds from https://skse.silverlock.org/, keyed by (edition, game
# version). Update when a new game or SKSE version is released.
BUILDS = {
    ("SkyrimSE", "1.7.104"): SkseBuild("2.3.1", None),
    ("SkyrimSE", "1.6.1179"): SkseBuild("2.2.6", "https://skse.silverlock.org/beta/skse64_2_02_06_gog.7z"),
    ("SkyrimSE", "1.6.1170"): SkseBuild("2.2.6", "https://github.com/ianpatt/skse64/releases/download/v2.2.6/skse64_2_02_06.7z"),
    ("SkyrimSE", "1.5.97"): SkseBuild("2.0.20", "https://skse.silverlock.org/beta/skse64_2_00_20.7z"),
    ("Skyrim", "1.9.32"): SkseBuild("1.7.3", "https://skse.silverlock.org/beta/skse_1_07_03.7z"),
    ("SkyrimVR", "1.4.15"): SkseBuild("2.0.12", "https://skse.silverlock.org/beta/sksevr_2_00_12.7z"),
}

MANUAL_DOWNLOAD_URLS = {
    "SkyrimSE": "https://www.nexusmods.com/skyrimspecialedition/mods/30379?tab=files",
}
SKSE_WEBSITE = "https://skse.silverlock.org/"

# VS_FIXEDFILEINFO signature in a Windows executable's version resource.
_FIXED_FILE_INFO = b"\xbd\x04\xef\xfe"


# The SKSE log's folder under Documents/My Games in the Proton prefix.
LOG_FOLDERS = {"SkyrimSE": "Skyrim Special Edition", "Skyrim": "Skyrim", "SkyrimVR": "Skyrim VR"}
# "plugin <file> (<info>) <result> (handle <n>)", as SKSE logs each plugin.
_PLUGIN_RESULT = re.compile(r"^plugin (?P<file>.+?\.dll) \([^)]*\) (?P<result>.+?)(?: \(handle \d+\))?$", re.IGNORECASE)


def log_path(edition: str, prefix: Path) -> Path | None:
    """SKSE's log in the game's Proton prefix, e.g. .../SKSE/skse64.log."""
    if edition not in LOG_FOLDERS:
        return None
    return prefix / "drive_c/users/steamuser/Documents/My Games" / LOG_FOLDERS[edition] / "SKSE" / f"{PREFIXES[edition]}.log"


def failed_plugins(log: str) -> list[tuple[str, str]]:
    """The SKSE plugins a log reports as not loaded, as (file, SKSE's
    reason), e.g. ("mfgfix.dll", "disabled, fatal error occurred while
    loading plugin 0")."""
    failures = []
    for line in log.splitlines():
        match = _PLUGIN_RESULT.match(line.strip())
        if match and match["result"] != "loaded correctly":
            failures.append((match["file"], match["result"]))
    return failures


def bsdtar_environment() -> dict:
    """The environment to run bsdtar in. It converts file names to the
    locale's encoding and skips the ones it cannot convert, so it needs a
    UTF-8 locale, which programs started from Steam do not always have."""
    return {**os.environ, "LC_ALL": "C.UTF-8"}


def file_version(path: Path) -> str:
    """The file version of a Windows executable, e.g. "1.6.1170" (trailing
    ".0" components dropped), or "" if it cannot be read."""
    try:
        with path.open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as data:
            offset = data.find(_FIXED_FILE_INFO)
            if offset < 0:
                return ""
            most, least = struct.unpack_from("<II", data, offset + 8)
    except (OSError, ValueError, struct.error):
        return ""
    parts = [most >> 16, most & 0xFFFF, least >> 16, least & 0xFFFF]
    while len(parts) > 3 and parts[-1] == 0:
        parts.pop()
    return ".".join(map(str, parts))


def dll_name(edition: str, game_version: str) -> str:
    """The SKSE DLL that supports game_version, e.g. skse64_1_6_1170.dll."""
    return f"{PREFIXES[edition]}_{game_version.replace('.', '_')}.dll"


def find_case_insensitive(directory: Path, name: str) -> Path | None:
    try:
        return next((entry for entry in directory.iterdir() if entry.name.lower() == name.lower()), None)
    except OSError:
        return None


def install_from_archive(archive: Path, game_path: Path, edition: str, game_version: str) -> str:
    """Extracts archive and copies the SKSE loader, DLLs and Data folder into
    game_path. Returns a user-facing error, or "" on success."""
    bsdtar = shutil.which("bsdtar")
    if not bsdtar:
        return i18n("bsdtar is needed to extract SKSE but was not found. Install bsdtar: the libarchive-tools package on Debian and Ubuntu, bsdtar on Fedora and openSUSE, libarchive on Arch.")

    with tempfile.TemporaryDirectory(prefix="atmora-skse-") as temp:
        extracted = Path(temp)
        result = subprocess.run([bsdtar, "-xf", str(archive), "-C", temp], capture_output=True, text=True, env=bsdtar_environment())
        if result.returncode != 0:
            return i18n("Could not extract %1: %2", archive.name, result.stderr.strip())

        # Archives contain one top-level folder (e.g. skse64_2_02_06/) with
        # the loader next to the DLLs.
        loader_name = f"{PREFIXES[edition]}_loader.exe"
        loader = next((path for path in extracted.rglob("*") if path.name.lower() == loader_name), None)
        if loader is None:
            return i18n("This archive does not contain %1.", loader_name)
        source = loader.parent
        if find_case_insensitive(source, dll_name(edition, game_version)) is None:
            return i18n("This SKSE archive does not support game version %1.", game_version)

        try:
            for entry in source.iterdir():
                if entry.is_file() and entry.suffix.lower() in (".exe", ".dll"):
                    shutil.copy2(entry, game_path / entry.name)
            if (source / "Data").is_dir():
                shutil.copytree(source / "Data", game_path / "Data", dirs_exist_ok=True)
        except OSError as error:
            return i18n("Could not copy SKSE into the game folder: %1", error.strerror or str(error))
    return ""


@QmlElement
@QmlSingleton
class ScriptExtender(QObject):
    busyChanged = Signal()
    progressChanged = Signal()
    # Emitted when an installation ends; error is "" on success.
    finished = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._busy = False
        self._progress = -1.0
        self._network = QNetworkAccessManager(self)
        self._reply: QNetworkReply | None = None

    def _get_busy(self) -> bool:
        return self._busy

    busy = Property(bool, _get_busy, notify=busyChanged)

    # Download progress from 0 to 1, or -1 when unknown.
    def _get_progress(self) -> float:
        return self._progress

    progress = Property(float, _get_progress, notify=progressChanged)

    def _set_state(self, busy: bool, progress: float = -1.0) -> None:
        if busy != self._busy:
            self._busy = busy
            self.busyChanged.emit()
        if progress != self._progress:
            self._progress = progress
            self.progressChanged.emit()

    @Slot(str, str, result="QVariantMap")
    def status(self, game_path: str, edition: str) -> dict:
        """SKSE state for a game install: { gameVersion, installed (any SKSE
        loader present), upToDate (DLL for this game version present),
        skseVersion, downloadUrl, manualUrl }."""
        game_dir = Path(game_path)
        game_version = file_version(game_dir / EXECUTABLES.get(edition, ""))
        build = BUILDS.get((edition, game_version))
        installed = edition in PREFIXES and find_case_insensitive(game_dir, f"{PREFIXES[edition]}_loader.exe") is not None
        return {
            "gameVersion": game_version,
            "installed": installed,
            "upToDate": bool(game_version) and installed and find_case_insensitive(game_dir, dll_name(edition, game_version)) is not None,
            "skseVersion": build.version if build else "",
            "downloadUrl": (build.url or "") if build else "",
            "manualUrl": MANUAL_DOWNLOAD_URLS.get(edition, SKSE_WEBSITE) if build else SKSE_WEBSITE,
        }

    @Slot(str, str)
    def download(self, game_path: str, edition: str) -> None:
        """Downloads the SKSE build for this game version and installs it."""
        if self._busy:
            return
        info = self.status(game_path, edition)
        if not info["downloadUrl"]:
            self.finished.emit(i18n("SKSE for game version %1 cannot be downloaded automatically.", info["gameVersion"]))
            return

        self._set_state(True)
        request = QNetworkRequest(QUrl(info["downloadUrl"]))
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.NoLessSafeRedirectPolicy)
        self._reply = self._network.get(request)
        self._reply.downloadProgress.connect(self._on_download_progress)
        self._reply.finished.connect(lambda: self._on_downloaded(game_path, edition, info["gameVersion"]))

    def _on_download_progress(self, received: int, total: int) -> None:
        self._set_state(True, received / total if total > 0 else -1.0)

    def _on_downloaded(self, game_path: str, edition: str, game_version: str) -> None:
        reply, self._reply = self._reply, None
        reply.deleteLater()
        if reply.error() != QNetworkReply.NetworkError.NoError:
            self._set_state(False)
            self.finished.emit(i18n("Could not download SKSE: %1", reply.errorString()))
            return

        file_name = Path(reply.url().path()).name or "skse.7z"
        with tempfile.TemporaryDirectory(prefix="atmora-download-") as temp:
            archive = Path(temp) / file_name
            archive.write_bytes(reply.readAll().data())
            self._set_state(True)
            error = install_from_archive(archive, Path(game_path), edition, game_version)
        self._set_state(False)
        self.finished.emit(error)

    @Slot(str, str, str)
    def installArchive(self, game_path: str, edition: str, archive_path: str) -> None:
        """Installs SKSE from an archive the user downloaded, e.g. from Nexus."""
        if self._busy:
            return
        self._set_state(True)
        game_version = self.status(game_path, edition)["gameVersion"]
        error = install_from_archive(Path(archive_path), Path(game_path), edition, game_version)
        self._set_state(False)
        self.finished.emit(error)
