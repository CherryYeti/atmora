"""The game's saves and the plugins each one needs, for the Saves tab.

A save (.ess) starts with "TESV_SAVEGAME", a header (version, save number,
player name, level, location, in-game date, race, sex, experience, file time,
screenshot size and, from version 12 on, compression), the screenshot, and
then the game state. Special Edition compresses the game state (LZ4 or zlib);
it starts with the plugins the save was made with, so only its beginning is
decompressed.
"""

import struct
import zlib
from pathlib import Path

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import QmlElement, QmlSingleton

from atmora.appconfig import read_setting
from atmora.background import Background
from atmora.installer import InstanceInfo
from atmora.modlist import prefix_path
from atmora.scriptextender import LOG_FOLDERS

QML_IMPORT_NAME = "com.cherryyeti.atmora"
QML_IMPORT_MAJOR_VERSION = 1

MAGIC = b"TESV_SAVEGAME"
# Enough of the game state for usual plugin lists, and for any (at most
# 254 + 4096 names); the larger amount is only decompressed when needed.
PLUGIN_LIST_BYTES = 64 * 1024
LARGEST_PLUGIN_LIST_BYTES = 1 << 20


def lz4_block_start(data: bytes, limit: int) -> bytes:
    """The first limit bytes (or more) that an LZ4 block decompresses to."""
    out = bytearray()
    position = 0
    while position < len(data) and len(out) < limit:
        token = data[position]
        position += 1
        length = token >> 4
        if length == 15:
            while True:
                extra = data[position]
                position += 1
                length += extra
                if extra != 255:
                    break
        out += data[position:position + length]
        position += length
        if position >= len(data):
            break
        offset = data[position] | data[position + 1] << 8
        position += 2
        length = token & 15
        if length == 15:
            while True:
                extra = data[position]
                position += 1
                length += extra
                if extra != 255:
                    break
        length += 4
        start = len(out) - offset
        if start < 0:
            raise ValueError("invalid LZ4 data")
        # Byte by byte: a match may overlap the bytes it produces.
        for index in range(length):
            out.append(out[start + index])
    return bytes(out)


class Reader:
    def __init__(self, data: bytes, position: int = 0):
        self.data, self.position = data, position

    def take(self, count: int) -> bytes:
        if self.position + count > len(self.data):
            raise ValueError("truncated save")
        value = self.data[self.position:self.position + count]
        self.position += count
        return value

    def number(self, form: str):
        return struct.unpack("<" + form, self.take(struct.calcsize(form)))[0]

    def string(self) -> str:
        return self.take(self.number("H")).decode("cp1252", "replace")


def read_save(path: Path, limit: int = PLUGIN_LIST_BYTES) -> dict:
    """{ file, number, player, level, location, gameDate, plugins } of a
    save, plugins being full then light plugins. Raises ValueError (or
    OSError) for a file that is not a save."""
    with path.open("rb") as file:
        head = file.read(64 * 1024)
        if not head.startswith(MAGIC):
            raise ValueError("not a save")
        reader = Reader(head, len(MAGIC))
        header_size = reader.number("I")
        header = Reader(reader.take(header_size))
        version = header.number("I")
        save = {"file": path.name, "path": str(path), "number": header.number("I"), "player": header.string(), "level": header.number("I")}
        save["location"] = header.string()
        save["gameDate"] = header.string()
        header.string()  # race
        header.take(2 + 4 + 4 + 8)  # sex, experience, level-up experience, file time
        width, height = header.number("I"), header.number("I")
        compression = header.number("H") if version >= 12 else 0
        # Special Edition screenshots are RGBA, Oldrim ones RGB.
        file.seek(len(MAGIC) + 4 + header_size + width * height * (4 if version >= 12 else 3))
        if version >= 12:
            _, compressed_size = struct.unpack("<II", file.read(8))
            body = file.read(compressed_size if compression else limit)
            if compression == 2:
                body = lz4_block_start(body, limit)
            elif compression == 1:
                body = zlib.decompressobj().decompress(body, limit)
        else:
            body = file.read(limit)
    state = Reader(body)
    form_version = state.number("B")
    state.number("I")  # size of the plugin list
    plugins = [state.string() for _ in range(state.number("B"))]
    if form_version >= 78:
        plugins += [state.string() for _ in range(state.number("H"))]
    save["plugins"] = plugins
    return save


def saves_folder(instance: InstanceInfo) -> Path | None:
    """Where the game keeps its saves in the Proton prefix."""
    prefix = prefix_path(instance.game_name, str(instance.game))
    if prefix is None or instance.game_name not in LOG_FOLDERS:
        return None
    return prefix / "drive_c/users/steamuser/Documents/My Games" / LOG_FOLDERS[instance.game_name] / "Saves"


def read_saves(folder: Path) -> list[dict]:
    """The saves in folder, newest first; unreadable ones are skipped."""
    try:
        files = sorted(folder.glob("*.ess"), key=lambda path: path.stat().st_mtime, reverse=True)
    except OSError:
        return []
    saves = []
    for path in files:
        try:
            try:
                save = read_save(path)
            except ValueError:
                # A plugin list longer than the usual amount.
                save = read_save(path, LARGEST_PLUGIN_LIST_BYTES)
        except (OSError, ValueError, struct.error, IndexError):
            continue
        save["modified"] = path.stat().st_mtime
        saves.append(save)
    return saves


@QmlElement
@QmlSingleton
class Saves(QObject):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._background = Background(self)
        self._saves: list[dict] = []
        self._busy = False
        self._folder = ""

    saves = Property("QVariantList", lambda self: self._saves, notify=changed)
    busy = Property(bool, lambda self: self._busy, notify=changed)
    folder = Property(str, lambda self: self._folder, notify=changed)

    @Slot()
    def refresh(self) -> None:
        """Rereads the saves, on a thread (compressed saves take a moment)."""
        if self._busy:
            return
        folder = saves_folder(InstanceInfo(read_setting("CurrentInstance")))
        self._folder = str(folder) if folder else ""
        self._busy = True
        self.changed.emit()

        def done(saves: list[dict] | None, error: str) -> None:
            self._saves, self._busy = saves or [], False
            self.changed.emit()

        self._background.run(lambda: read_saves(folder) if folder else [], done)
