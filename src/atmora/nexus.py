"""Nexus Mods integration: the user's API key and nxm:// download links.

The "Mod Manager Download" button on Nexus Mods opens a link such as
nxm://skyrimspecialedition/mods/266/files/552651?key=...&expires=...
The key/expires pair lets free accounts download that one file; the API call
that turns it into a download URL still needs the user's personal API key.
"""

import json
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from PySide6.QtCore import Property, QObject, QStandardPaths, QUrl, QUrlQuery, Signal, Slot
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtQml import QmlElement, QmlSingleton

from atmora import __version__
from atmora.i18n import i18n

QML_IMPORT_NAME = "com.cherryyeti.atmora"
QML_IMPORT_MAJOR_VERSION = 1

API_URL = "https://api.nexusmods.com/v1"
GRAPHQL_URL = "https://api.nexusmods.com/v2/graphql"
FILE_HASH_QUERY = (
    "query($md5: String!) { fileHash(md5: $md5) { fileName"
    " modFile { fileId name version mod { modId name author game { domainName } } } } }"
)
# Nexus Mods' numeric game IDs, which the v2 API uses, by game domain.
GAME_IDS = {"skyrimspecialedition": 1704, "skyrim": 110}
# File categories of files that are not outdated.
CURRENT_CATEGORIES = ("MAIN", "UPDATE", "OPTIONAL", "MISCELLANEOUS")
API_KEY_PAGE = "https://next.nexusmods.com/settings/api-keys"
# Nexus game domains whose mods work with the Skyrim editions Atmora manages.
SKYRIM_DOMAINS = ("skyrimspecialedition", "skyrim")


@dataclass(frozen=True)
class NxmLink:
    game: str
    mod_id: int
    file_id: int
    key: str
    expires: str

    @staticmethod
    def parse(url: str) -> "NxmLink | None":
        parts = urlsplit(url)
        segments = parts.path.strip("/").split("/")
        if parts.scheme.lower() != "nxm" or len(segments) != 4 or segments[0] != "mods" or segments[2] != "files":
            return None
        if not (segments[1].isdigit() and segments[3].isdigit()):
            return None
        query = parse_qs(parts.query)
        return NxmLink(
            game=parts.netloc.lower(),
            mod_id=int(segments[1]),
            file_id=int(segments[3]),
            key=query.get("key", [""])[0],
            expires=query.get("expires", [""])[0],
        )


def api_request(path: str, api_key: str, query: dict | None = None) -> QNetworkRequest:
    url = QUrl(API_URL + path)
    if query:
        url_query = QUrlQuery()
        for name, value in query.items():
            url_query.addQueryItem(name, value)
        url.setQuery(url_query)
    request = QNetworkRequest(url)
    request.setRawHeader(b"apikey", api_key.encode())
    request.setRawHeader(b"Application-Name", b"Atmora")
    request.setRawHeader(b"Application-Version", __version__.encode())
    request.setHeader(QNetworkRequest.KnownHeaders.UserAgentHeader, f"Atmora/{__version__}")
    return request


def file_hash_request(md5: str) -> tuple[QNetworkRequest, bytes]:
    """A request for the Nexus Mods files whose MD5 hash is md5, and its body.

    Nexus Mods indexes files by MD5 only. The v2 GraphQL API answers this
    without an API key."""
    return graphql_request(FILE_HASH_QUERY, {"md5": md5})


def parse_file_hash(data: bytes, file_name: str) -> dict | None:
    """The archive's Nexus Mods details from a file_hash_request() reply, in
    the keys Mod Organizer 2 uses for a download's .meta file, or None if
    Nexus has no such Skyrim file. Identical files are sometimes uploaded
    again to other mods, so the original name is preferred."""
    try:
        matches = json.loads(data)["data"]["fileHash"] or []
    except (ValueError, KeyError, TypeError):
        return None
    matches = [match for match in matches if (((match.get("modFile") or {}).get("mod") or {}).get("game") or {}).get("domainName") in SKYRIM_DOMAINS]
    if not matches:
        return None
    match = next((match for match in matches if match.get("fileName") == file_name), matches[0])
    mod_file = match["modFile"]
    mod = mod_file["mod"]
    domain = mod["game"]["domainName"]
    return {
        "gameName": domain,
        "modID": str(mod.get("modId", "")),
        "fileID": str(mod_file.get("fileId", "")),
        "url": f"https://www.nexusmods.com/{domain}/mods/{mod.get('modId', '')}",
        "name": str(mod_file.get("name") or ""),
        "modName": str(mod.get("name") or ""),
        "version": str(mod_file.get("version") or ""),
        "author": str(mod.get("author") or ""),
    }


def graphql_request(query: str, variables: dict | None = None) -> tuple[QNetworkRequest, bytes]:
    request = QNetworkRequest(QUrl(GRAPHQL_URL))
    request.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, "application/json")
    request.setRawHeader(b"Application-Name", b"Atmora")
    request.setRawHeader(b"Application-Version", __version__.encode())
    request.setHeader(QNetworkRequest.KnownHeaders.UserAgentHeader, f"Atmora/{__version__}")
    return request, json.dumps({"query": query, "variables": variables or {}}).encode()


def mod_files_request(mods: list[tuple[str, int]]) -> tuple[QNetworkRequest, bytes]:
    """One request for the file lists of several mods, given as (game
    domain, mod ID); the answer has them as m0, m1, … in the same order."""
    fields = "fileId name version category date groupId"
    query = " ".join(
        f'm{index}: modFiles(modId: "{int(mod_id)}", gameId: "{GAME_IDS[domain]}") {{ {fields} }}'
        for index, (domain, mod_id) in enumerate(mods)
    )
    return graphql_request(f"{{ {query} }}")


def newest_file(files: list[dict], installed_file_id: int) -> dict | None:
    """The file that replaces the installed one, or None if it is current.

    Nexus Mods moves replaced files to OLD_VERSION or ARCHIVED (or REMOVED);
    later versions of a file share its groupId. Without one there, a current
    file with the same name, then the newest main file, is the update."""
    installed = next((file for file in files if file.get("fileId") == installed_file_id), None)
    if installed is not None and installed.get("category") in CURRENT_CATEGORIES:
        return None
    current = sorted((file for file in files if file.get("category") in CURRENT_CATEGORIES), key=lambda file: file.get("date") or 0, reverse=True)
    if installed is not None:
        for same in ("groupId", "name"):
            match = next((file for file in current if installed.get(same) and file.get(same) == installed.get(same)), None)
            if match:
                return match
    return next((file for file in current if file.get("category") == "MAIN"), None)


def reply_error(reply: QNetworkReply) -> str:
    """The message from a failed API reply, preferring Nexus' own."""
    try:
        message = json.loads(reply.readAll().data()).get("message", "")
    except (ValueError, AttributeError):
        message = ""
    return message or reply.errorString()


def api_key_file() -> Path:
    """$XDG_CONFIG_HOME/atmora/nexus-api-key, readable only by the user."""
    config = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericConfigLocation)
    return Path(config) / "atmora/nexus-api-key"


def stored_api_key() -> str:
    try:
        return api_key_file().read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def store_api_key(api_key: str) -> None:
    path = api_key_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    # Created with owner-only permissions, so the key is never readable by
    # other users, not even briefly.
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        file.write(api_key)
    path.chmod(0o600)


@QmlElement
@QmlSingleton
class Nexus(QObject):
    busyChanged = Signal()
    accountChanged = Signal()
    # Emitted when connectAccount() ends; error is "" on success.
    connectFinished = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._network = QNetworkAccessManager(self)
        self._busy = False
        self._account = ""

    def _get_busy(self) -> bool:
        return self._busy

    busy = Property(bool, _get_busy, notify=busyChanged)

    # "<name> (Premium)" or "<name>" once connectAccount() succeeded in this session.
    def _get_account(self) -> str:
        return self._account

    account = Property(str, _get_account, notify=accountChanged)

    apiKeyPage = Property(str, lambda self: API_KEY_PAGE, constant=True)

    def _set_busy(self, busy: bool) -> None:
        if busy != self._busy:
            self._busy = busy
            self.busyChanged.emit()

    @Slot(result=bool)
    def hasApiKey(self) -> bool:
        return bool(stored_api_key())

    @Slot(str)
    def connectAccount(self, api_key: str) -> None:
        """Checks api_key with Nexus and saves it if valid."""
        api_key = api_key.strip()
        if self._busy or not api_key:
            return
        self._set_busy(True)
        reply = self._network.get(api_request("/users/validate.json", api_key))
        reply.finished.connect(lambda: self._on_validated(reply, api_key))

    def _on_validated(self, reply: QNetworkReply, api_key: str) -> None:
        reply.deleteLater()
        self._set_busy(False)
        if reply.error() != QNetworkReply.NetworkError.NoError:
            self.connectFinished.emit(i18n("Could not connect to Nexus Mods: %1", reply_error(reply)))
            return
        user = json.loads(reply.readAll().data())
        try:
            store_api_key(api_key)
        except OSError as error:
            self.connectFinished.emit(i18n("Could not save the API key: %1", error.strerror or str(error)))
            return
        name = user.get("name", "")
        self._account = i18n("%1 (Premium)", name) if user.get("is_premium") else name
        self.accountChanged.emit()
        self.connectFinished.emit("")

    @Slot()
    def disconnectAccount(self) -> None:
        """Removes the stored API key."""
        api_key_file().unlink(missing_ok=True)
        self._account = ""
        self.accountChanged.emit()
