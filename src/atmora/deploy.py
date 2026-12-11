"""Mounts the enabled mods over the game folder while a program started with
Run uses it, then restores the game folder.

Like Mod Organizer 2's virtual file system, the game sees the mods' files in
its folder, in mod priority order, and its own files stay untouched: Atmora
places the mods' files into the game folder (each mod's top level into Data,
its Root folder next to the executable), moves game files a mod replaces aside
into .atmora-backup, and undoes all of it when the program exits. Files the
program creates or changes meanwhile (FNIS or BodySlide output, for example)
are moved into the instance's overwrite folder, which is mounted with the
highest priority, as in Mod Organizer 2; the mods themselves stay unchanged.

Files are placed as reflinks: copy-on-write clones that share the mod file's
data, so they take no time or space, and changing or deleting the clone leaves
the mod's file alone (btrfs, XFS, bcachefs). Where the file system cannot
clone, hard links are used, and copies where the game and the mods are on
different file systems. Never symbolic links: Wine deletes the file a link
points to rather than the link, so a program that deletes and recreates a
file (FNIS does for every behavior file) would delete the mod's file.

Not an overlay file system (fuse-overlayfs) because Wine looks files up
ignoring case: an overlay would show "Textures" from one mod and "textures"
from another as two folders, and the game would only see one of them. Here
every path is matched ignoring case against the game folder and the mods
placed before it.

The game folder records an ongoing deployment in .atmora-deployment.json, so
one left behind by a crash is undone the next time Atmora starts.
"""

import errno
import fcntl
import filecmp
import json
import logging
import os
import shutil
from pathlib import Path

from atmora.appconfig import read_setting
from atmora.i18n import i18n
from atmora.installer import InstanceInfo, child
from atmora.instancemanager import instance_directory
from atmora.modlist import ROOT_FOLDER, activate_plugins, mod_plugins, mount_path, prefix_path, read_mods

log = logging.getLogger(__name__)

MANIFEST = ".atmora-deployment.json"
BACKUP_FOLDER = ".atmora-backup"
# The Linux ioctl that clones a file's data (FICLONE).
FICLONE = 0x40049409


def place_file(source: Path, destination: Path, methods: list[str]) -> str:
    """Puts a copy of source at destination with the first of methods
    ("reflink", "hardlink", "copy") that works, and drops the ones that do
    not from methods, so later files skip them. Returns the method used."""
    for method in list(methods):
        try:
            if method == "reflink":
                with source.open("rb") as original, destination.open("xb") as clone:
                    fcntl.ioctl(clone.fileno(), FICLONE, original.fileno())
                # Like a copy, keep the time stamps (Oldrim orders plugins by them).
                status = source.stat()
                os.utime(destination, ns=(status.st_atime_ns, status.st_mtime_ns))
            elif method == "hardlink":
                os.link(source, destination)
            else:
                shutil.copy2(source, destination)
            return method
        except OSError:
            destination.unlink(missing_ok=True)
            if method == "copy":
                raise
            # File systems report missing clone or link support with
            # different errors (EOPNOTSUPP on ext4, EXDEV across drives,
            # EPERM on FAT, ENOSYS or ENOTTY through FUSE, e.g. NTFS); a real
            # problem such as a full disk still shows up when copying.
            methods.remove(method)
    raise OSError(errno.EIO, "no way to place files")


def file_state(path: Path) -> list[int]:
    """What tells whether a program changed or replaced a placed file."""
    status = path.lstat()
    return [status.st_ino, status.st_mtime_ns, status.st_size]


def mod_layout(game_relative: str) -> str:
    """The inverse of mount_path(): where a file at game_relative (relative
    to the game folder) belongs in a mod folder."""
    top, _, rest = game_relative.partition("/")
    return rest if top.lower() == "data" and rest else f"{ROOT_FOLDER}/{game_relative}"


def plan(game: Path, sources: list[Path]) -> tuple[dict[str, tuple[str, Path]], set[str]]:
    """The files to place for the mod folders in sources (lowest priority
    first), { lowercase game-relative path: (game-relative path, file) },
    and the mods' empty folders as game-relative paths. Programs expect
    those to exist: FNIS writes its character files into empty folders it
    ships.

    Each path takes the case of the folder or file already in the game
    folder, or of the first mod that has it."""
    cased: dict[str, str] = {}

    def case(relative: str) -> str:
        parent = ""
        for part in relative.split("/"):
            key = f"{parent}/{part}".lower() if parent else part.lower()
            if key not in cased:
                existing = child(game / parent, part) if (game / parent).is_dir() else None
                name = existing.name if existing else part
                cased[key] = f"{parent}/{name}" if parent else name
            parent = cased[key]
        return parent

    links: dict[str, tuple[str, Path]] = {}
    empty: set[str] = set()
    for source in sources:
        for path, folders, files in os.walk(source):
            folders.sort()
            relative_dir = Path(path).relative_to(source).as_posix()
            if not folders and not files and relative_dir not in (".", ROOT_FOLDER):
                empty.add(case(mount_path(relative_dir)))
            for name in sorted(files):
                file = Path(path) / name
                relative = file.relative_to(source).as_posix()
                if relative == "meta.ini":
                    continue
                destination = case(mount_path(relative))
                links[destination.lower()] = (destination, file)
    return links, empty


def game_files(game: Path) -> set[str]:
    """The real (not linked) files in the game folder, relative to it."""
    files = set()
    for path, folders, names in os.walk(game):
        relative_dir = Path(path).relative_to(game)
        if relative_dir == Path("."):
            folders[:] = [folder for folder in folders if folder != BACKUP_FOLDER]
        for name in names:
            if not (Path(path) / name).is_symlink():
                files.add((relative_dir / name).as_posix())
    files.discard(MANIFEST)
    return files


def deploy(game: Path, sources: list[Path], overwrite: Path) -> set[str]:
    """Mounts sources (mod folders, lowest priority first) and overwrite over
    game; returns how files were placed ("reflink", "hardlink", "copy").
    Raises OSError; the caller then calls undeploy()."""
    undeploy(game, overwrite)
    links, empty = plan(game, [*sources, overwrite])
    before = game_files(game)
    backups = sorted(destination for destination, _ in links.values() if destination in before)
    folders = sorted({
        parent.as_posix()
        # An empty folder's path gets a dummy child, so it is among the parents.
        for path in [*(destination for destination, _ in links.values()), *(f"{folder}/-" for folder in empty)]
        for parent in Path(path).parents
        if parent != Path(".") and not (game / parent).is_dir()
    })
    # Written before anything changes, so a crash halfway can be undone;
    # placed files without a state yet are then compared by content.
    manifest = {
        "sources": [str(source) for source in sources] + [str(overwrite)],
        "backups": backups,
        "folders": folders,
        "files": sorted(before),
        "placed": {destination: [str(file), None] for destination, file in links.values()},
    }
    write_manifest(game, manifest)
    for folder in folders:
        (game / folder).mkdir(parents=True, exist_ok=True)
    for backup in backups:
        (game / BACKUP_FOLDER / backup).parent.mkdir(parents=True, exist_ok=True)
        os.replace(game / backup, game / BACKUP_FOLDER / backup)
    methods = ["reflink", "hardlink", "copy"]
    used = set()
    for destination, file in links.values():
        used.add(place_file(file, game / destination, methods))
        manifest["placed"][destination][1] = file_state(game / destination)
    write_manifest(game, manifest)
    return used


def write_manifest(game: Path, manifest: dict) -> None:
    (game / MANIFEST).write_text(json.dumps(manifest), encoding="utf-8")


def is_deployed(game: Path) -> bool:
    return (game / MANIFEST).exists()


def undeploy(game: Path, overwrite: Path) -> list[str]:
    """Restores the game folder after deploy(); returns the files the
    program created or changed, which were moved into overwrite
    (game-relative)."""
    try:
        manifest = json.loads((game / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    # Placed files the program left alone are removed; ones it changed or
    # replaced are kept in overwrite, like the files it created.
    changed = []
    for destination, (source, state) in manifest.get("placed", {}).items():
        path = game / destination
        if not path.is_file() or path.is_symlink():
            continue
        unchanged = file_state(path) == state if state else Path(source).is_file() and filecmp.cmp(path, source, shallow=False)
        if unchanged:
            path.unlink()
        else:
            changed.append(destination)
    # Mounts by earlier versions of Atmora used symbolic links.
    sources = [Path(source) for source in manifest.get("sources", [])]
    for path, folders, names in os.walk(game):
        for name in folders + names:
            link = Path(path) / name
            if link.is_symlink() and any(Path(os.readlink(link)).is_relative_to(source) for source in sources):
                link.unlink()
    before = set(manifest.get("files", []))
    kept_folders = {parent for file in before for parent in Path(file).parents}
    created = sorted((game_files(game) - before) | set(changed))
    for relative in created:
        target = overwrite / mod_layout(relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(game / relative, target)
        # Folders the program created for it.
        for parent in Path(relative).parents:
            if parent in kept_folders:
                break
            try:
                (game / parent).rmdir()
            except OSError:
                break
    for backup in manifest.get("backups", []):
        if (game / BACKUP_FOLDER / backup).exists():
            (game / backup).parent.mkdir(parents=True, exist_ok=True)
            os.replace(game / BACKUP_FOLDER / backup, game / backup)
    for folder in sorted(manifest.get("folders", []), key=lambda folder: folder.count("/"), reverse=True):
        try:
            (game / folder).rmdir()
        except OSError:
            pass
    if (game / BACKUP_FOLDER).is_dir():
        for path, _, _ in sorted(os.walk(game / BACKUP_FOLDER), key=lambda entry: len(entry[0]), reverse=True):
            try:
                Path(path).rmdir()
            except OSError:
                pass
    (game / MANIFEST).unlink(missing_ok=True)
    return created


def mount_instance() -> tuple[str, str]:
    """Mounts the current instance's enabled mods over its game folder and
    enables their plugins in plugins.txt. Returns a user-facing error (""
    on success) and a notice for the user, or ""."""
    name = read_setting("CurrentInstance")
    instance = InstanceInfo(name)
    overwrite = instance_directory(name, "overwriteDirectory")
    if instance.mods is None or instance.profile is None or overwrite is None:
        return i18n("Create an instance before running a program."), ""
    if not instance.game.is_absolute() or not instance.game.is_dir():
        return i18n("The game folder %1 does not exist.", str(instance.game)), ""
    mods = read_mods(instance.mods, instance.profile)
    try:
        methods = deploy(instance.game, [instance.mods / mod["name"] for mod in mods if mod["enabled"]], overwrite)
        plugins = mod_plugins(instance.mods, mods) | mod_plugins(overwrite.parent, [{"name": overwrite.name, "enabled": True}])
        activate_plugins(instance.game_name, prefix_path(instance.game_name, str(instance.game)), sorted(plugins.values(), key=str.lower))
    except OSError as error:
        unmount_instance()
        return i18n("Could not mount the mods in the game folder: %1", error.strerror or str(error)), ""
    if "copy" in methods:
        # Clones and hard links only work within one file system.
        log.warning("Mods in %s were copied into %s", instance.mods, instance.game)
        return "", i18n("The mods were copied into the game folder because they are on a different drive, which takes long for many mods. Move the instance's base directory to the drive the game is on to mount instantly.")
    return "", ""


def unmount_instance() -> None:
    """Restores the current instance's game folder if mods are mounted."""
    name = read_setting("CurrentInstance")
    overwrite = instance_directory(name, "overwriteDirectory")
    instance = InstanceInfo(name)
    if overwrite is not None and instance.game.is_absolute() and is_deployed(instance.game):
        undeploy(instance.game, overwrite)
