"""The files inside Bethesda archives (.bsa), for archive conflicts.

The game loads a plugin's archives (named after it: "<plugin>.bsa" and
"<plugin> - Textures.bsa" and the like) with the plugin, so archives
override each other in plugin load order, and loose files override every
archive. Only the names are read: the header, the folder records, the
folder names with the file records, and the file name block.
"""

import struct
from pathlib import Path

MAGIC = b"BSA\0"
# Archive flags: folder names and file names are stored.
HAS_FOLDER_NAMES = 0x1
HAS_FILE_NAMES = 0x2
FILE_RECORD_SIZE = 16

_cache: dict[tuple[Path, int, int], list[str]] = {}


def read_bsa(path: Path) -> list[str]:
    """The paths of the files in a .bsa (Oblivion to Special Edition, versions
    103 to 105), lowercase with "/", relative to the Data folder. Raises
    OSError or ValueError for a file that is not such an archive."""
    with path.open("rb") as file:
        header = file.read(36)
        if len(header) < 36 or header[:4] != MAGIC:
            raise ValueError("not a BSA archive")
        version, _, flags, folder_count, file_count, folder_names_length, file_names_length = struct.unpack_from("<7I", header, 4)
        if version not in (103, 104, 105):
            raise ValueError(f"unsupported BSA version {version}")
        if flags & (HAS_FOLDER_NAMES | HAS_FILE_NAMES) != HAS_FOLDER_NAMES | HAS_FILE_NAMES:
            return []
        folder_record_size = 24 if version == 105 else 16
        folders = file.read(folder_count * folder_record_size)
        # Each folder's name (a length byte, then the name with its 0), then
        # its file records.
        blocks = file.read(folder_count + folder_names_length + file_count * FILE_RECORD_SIZE)
        names = file.read(file_names_length).split(b"\0")
    if len(folders) < folder_count * folder_record_size or len(names) < file_count:
        raise ValueError("truncated BSA archive")
    paths = []
    position = 0
    for index in range(folder_count):
        count = struct.unpack_from("<I", folders, index * folder_record_size + 8)[0]
        length = blocks[position]
        folder = blocks[position + 1:position + length].rstrip(b"\0").decode("cp1252").replace("\\", "/").lower()
        position += 1 + length + count * FILE_RECORD_SIZE
        for _ in range(count):
            name = names[len(paths)].decode("cp1252").lower()
            paths.append(f"{folder}/{name}" if folder and folder != "." else name)
    return paths


def bsa_files(path: Path) -> list[str]:
    """read_bsa(), cached per file version; [] for an unreadable archive."""
    try:
        stat = path.stat()
    except OSError:
        return []
    key = (path, stat.st_mtime_ns, stat.st_size)
    if key not in _cache:
        try:
            _cache[key] = read_bsa(path)
        except (OSError, ValueError, IndexError, struct.error, UnicodeDecodeError):
            _cache[key] = []
    return _cache[key]


def archive_plugin(archive: str, plugins: dict[str, int]) -> int | None:
    """The load order position of the plugin that loads archive (a file
    name), from plugins: { lowercase plugin name without extension:
    position }; None if no enabled plugin loads it."""
    stem = archive.lower().removesuffix(".bsa")
    while True:
        if stem in plugins:
            return plugins[stem]
        # "<plugin> - Textures": try the part before the last " - ".
        stem, separator, _ = stem.rpartition(" - ")
        if not separator:
            return None
