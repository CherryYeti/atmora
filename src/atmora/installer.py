"""Installs mod archives into the instance's mods folder, like Mod Organizer
2's installers.

Each mod becomes a folder in the mods directory holding what goes into the
game's Data folder, so a virtual file system can lay the enabled mods over the
game in priority order. Files that belong next to the game executable instead
(ENB and SKSE binaries, preloader DLLs) go into the mod's Root folder, the
convention of Mod Organizer 2's Root Builder plugin.

Archives come in a few shapes, all handled here:
- files at the archive root that belong in Data (plugins, BSAs, meshes/, …)
- the same inside a Data folder, or inside one or more wrapper folders
- game root files (DLLs, executables, enbseries/), with or without a Data
  folder next to them
- FOMOD installers (fomod/ModuleConfig.xml), which ask what to install
- anything else, where the user picks the folder that holds the mod's files

Archives are extracted with bsdtar (libarchive), which reads 7z, zip and rar.
"""

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from PySide6.QtCore import Property, QFile, QObject, QUrl, Signal, Slot
from PySide6.QtQml import QmlElement, QmlSingleton

from atmora import fomod
from atmora.background import Background
from atmora.appconfig import read_setting
from atmora.downloads import read_archive_meta, write_archive_meta
from atmora.i18n import i18n
from atmora.instancemanager import EDITIONS, INSTANCE_CONFIG_FILE, instance_directory, instances_directory
from atmora.modlist import PLUGIN_EXTENSIONS, ROOT_FOLDER, read_mods, write_modlist
from atmora.scriptextender import bsdtar_environment, file_version
from atmora.settings import read_ini, write_ini

QML_IMPORT_NAME = "com.cherryyeti.atmora"
QML_IMPORT_MAJOR_VERSION = 1

# Folders and file types that only appear in the game's Data folder.
DATA_FOLDERS = {
    "meshes", "textures", "scripts", "interface", "skse", "sound", "music", "seq", "strings", "video",
    "lodsettings", "grass", "shadersfx", "dialogueviews", "calientetools", "slanims", "nemesis_engine",
    "mcm", "netscriptframework", "distantlod", "lod", "terrain", "trees", "facegen", "source", "shaders",
    "platform", "tools", "actors", "materials", "vis", "skyproc patchers",
}
DATA_EXTENSIONS = (*PLUGIN_EXTENSIONS, ".bsa", ".ba2")
# Files and folders that only appear next to the game executable.
ROOT_EXTENSIONS = (".exe", ".dll", ".asi")
ROOT_NAMES = {"enbseries", "enblocal.ini", "enbseries.ini", "reshade-shaders", "dxgi.ini"}
# Mod Organizer 2 forbids these in mod names, as Windows does in file names.
_INVALID_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
# Nexus Mods names files "<name>-<mod id>-<version>-<timestamp>".
_NEXUS_SUFFIX = re.compile(r"^(.+?)-\d+(?:-[0-9A-Za-z]+)*$")


def child(directory: Path, name: str) -> Path | None:
    """directory's entry called name, ignoring case."""
    try:
        return next((entry for entry in directory.iterdir() if entry.name.lower() == name.lower()), None)
    except OSError:
        return None


def resolve(base: Path, relative: str) -> Path | None:
    """base/relative, matching each component ignoring case, since archives
    made on Windows rarely match the case their installers use."""
    path = base
    for part in filter(None, relative.split("/")):
        found = child(path, part)
        if found is None:
            return None
        path = found
    return path


def is_data_folder(directory: Path) -> bool:
    return any(
        (entry.is_dir() and entry.name.lower() in DATA_FOLDERS) or (entry.is_file() and entry.suffix.lower() in DATA_EXTENSIONS)
        for entry in directory.iterdir()
    )


def is_root_folder(directory: Path) -> bool:
    return any(
        (entry.is_file() and entry.suffix.lower() in ROOT_EXTENSIONS) or entry.name.lower() in ROOT_NAMES
        for entry in directory.iterdir()
    )


def find_fomod(directory: Path) -> Path | None:
    """The shallowest fomod/ModuleConfig.xml below directory."""
    level = [directory]
    while level:
        for folder in level:
            if (fomod_dir := child(folder, "fomod")) and fomod_dir.is_dir() and (config := child(fomod_dir, "ModuleConfig.xml")):
                return config
        level = sorted(entry for folder in level for entry in folder.iterdir() if entry.is_dir())
    return None


def find_content(directory: Path) -> Path | None:
    """The folder holding the mod's files: directory itself, its Data folder,
    or the same inside single wrapper folders; None if that is ambiguous."""
    while True:
        data = child(directory, "Data")
        if is_data_folder(directory) or is_root_folder(directory) or (data is not None and data.is_dir()):
            return directory
        folders = [entry for entry in directory.iterdir() if entry.is_dir() and entry.name.lower() != "fomod"]
        if len(folders) != 1:
            return None
        directory = folders[0]


def folder_choices(directory: Path, depth: int = 4) -> list[str]:
    """Folders below directory, as "/"-separated paths, for picking the one
    that holds the mod's files."""
    choices = []
    for path, folders, _ in os.walk(directory):
        relative = Path(path).relative_to(directory)
        if len(relative.parts) >= depth:
            folders.clear()
        folders.sort(key=str.lower)
        # "." for the archive's top level.
        choices.append(relative.as_posix())
    return choices


def place(source: Path, target: Path, relative: str) -> None:
    """Puts source (a file or folder) at target/relative, merging folders and
    replacing files. Hard links make this instant for files extracted next to
    the mods folder; copies are the fallback.

    Existing folders and files are matched ignoring case, as the game does on
    Windows, so "Meshes" and "meshes" from different parts of an archive end
    up in one folder."""
    if source.is_dir():
        for path, folders, files in os.walk(source):
            folders.sort()
            for name in sorted(files):
                file = Path(path) / name
                place(file, target, "/".join(filter(None, (relative, file.relative_to(source).as_posix()))))
        return
    destination = target
    for part in filter(None, relative.split("/")):
        destination = (child(destination, part) if destination.is_dir() else None) or destination / part
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.is_dir():
        shutil.rmtree(destination)
    destination.unlink(missing_ok=True)
    try:
        os.link(source, destination)
    except OSError:
        shutil.copy2(source, destination)


def place_content(content: Path, target: Path) -> None:
    """Installs a folder found by find_content(): Data files at the mod's
    top level and game root files in its Root folder."""
    if not is_root_folder(content):
        data = child(content, "Data")
        # A lone Data folder (next to readmes at most) is the Data folder.
        if data is not None and data.is_dir() and not is_data_folder(content):
            content = data
        for entry in sorted(content.iterdir()):
            if entry.name.lower() != "fomod":
                place(entry, target, entry.name)
        return
    for entry in sorted(content.iterdir()):
        if entry.is_dir() and entry.name.lower() == "data":
            place(entry, target, "")
        else:
            place(entry, target, f"{ROOT_FOLDER}/{entry.name}")


def place_fomod(base: Path, files: list[fomod.InstallFile], target: Path) -> str:
    """Installs the files a FOMOD installer chose; returns a user-facing
    error, or ""."""
    for install_file in files:
        source = resolve(base, install_file.source)
        if source is None:
            # Like Mod Organizer 2, a missing source is an error in the
            # installer, so stop instead of installing half a mod.
            return i18n("The installer refers to %1, which is not in the archive.", install_file.source)
        if not (target / install_file.destination).resolve().is_relative_to(target.resolve()):
            return i18n("The installer tries to install files outside the mod folder.")
        place(source, target, install_file.destination)
    return ""


def archive_files(archive: Path) -> list[str]:
    """The files in an archive, as "/"-separated paths, without extracting
    it. Raises OSError if bsdtar is missing or cannot read the archive."""
    bsdtar = shutil.which("bsdtar")
    if not bsdtar:
        raise OSError(i18n("bsdtar is needed to read archives but was not found. Install bsdtar: the libarchive-tools package on Debian and Ubuntu, bsdtar on Fedora and openSUSE, libarchive on Arch."))
    result = subprocess.run([bsdtar, "-tf", str(archive)], capture_output=True, text=True, errors="replace", env=bsdtar_environment())
    if result.returncode != 0:
        raise OSError(i18n("Could not read %1: %2", archive.name, result.stderr.strip()))
    entries = {line.replace("\\", "/").removeprefix("./") for line in result.stdout.splitlines() if line.strip()}
    # Folders are listed with a trailing "/", except in some rar archives,
    # where they are only recognisable as parents of other entries.
    parents = {entry.rsplit("/", 1)[0] for entry in entries if "/" in entry.rstrip("/")}
    return sorted((entry for entry in entries if not entry.endswith("/") and entry not in parents), key=str.lower)


def remove_symlinks(directory: Path) -> None:
    """Archives can hold symbolic links; following one could copy files from
    outside the archive into the mod."""
    for path, folders, files in os.walk(directory):
        for name in folders + files:
            if (Path(path) / name).is_symlink():
                (Path(path) / name).unlink()


def default_mod_name(archive: Path, meta) -> str:
    name = meta.get("General", "modName", fallback="") or meta.get("General", "name", fallback="")
    if not name:
        name = archive.name.rsplit(".", 1)[0]
        if match := _NEXUS_SUFFIX.match(name):
            name = match.group(1)
    return _INVALID_NAME.sub("_", name).strip(" .")


def upgraded_mod(instance: "InstanceInfo", archive: Path) -> str:
    """The installed mod that archive is another version of, so installing
    it replaces that mod; "" if there is none or it is ambiguous.

    Only archives known on Nexus Mods qualify. Among the installed mods of
    the same Nexus Mods mod, the match is the one installed from this very
    archive, then the one whose update check found this file, then the one
    installed from a file of the same name (Nexus Mods keeps the name across
    versions). Other files of the same mod (optional files, patches) are
    separate mods, so nothing less certain counts."""
    meta = read_archive_meta(archive)
    mod_id = meta.get("General", "modID", fallback="")
    if instance.mods is None or instance.profile is None or mod_id in ("", "0"):
        return ""
    file_id = meta.get("General", "fileID", fallback="")
    file_name = meta.get("General", "name", fallback="")
    candidates = []
    for mod in read_mods(instance.mods, instance.profile):
        mod_meta = read_ini(instance.mods / mod["name"] / "meta.ini")
        if mod_meta.get("General", "modid", fallback="") == mod_id:
            candidates.append((mod["name"], mod_meta))

    def installed_file_name(mod_meta) -> str:
        installed = mod_meta.get("General", "installationFile", fallback="")
        if not installed or instance.downloads is None:
            return ""
        return read_archive_meta(instance.downloads / Path(installed).name).get("General", "name", fallback="")

    tests = [
        lambda mod_meta: mod_meta.get("General", "installationFile", fallback="") == archive.name,
        lambda mod_meta: bool(file_id) and mod_meta.get("General", "newestFileId", fallback="") == file_id,
        lambda mod_meta: bool(file_name) and installed_file_name(mod_meta) == file_name,
    ]
    for test in tests:
        matches = [name for name, mod_meta in candidates if test(mod_meta)]
        if len(matches) == 1:
            return matches[0]
    return ""


def free_mod_name(mods: Path, name: str) -> str:
    """name, or "name (2)", "name (3)" and so on if a mod has it."""
    taken = {entry.name.lower() for entry in mods.iterdir()} if mods.is_dir() else set()
    candidate, number = name, 2
    while candidate.lower() in taken:
        candidate, number = f"{name} ({number})", number + 1
    return candidate


def add_to_modlist(modlist: Path, name: str) -> None:
    """Lists a new mod as enabled with the highest priority; a replaced mod
    keeps its place."""
    try:
        lines = modlist.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    if any(line[1:] == name for line in lines if line[:1] in "+-*"):
        return
    position = next((index for index, line in enumerate(lines) if not line.startswith("#")), len(lines))
    lines.insert(position, f"+{name}")
    modlist.parent.mkdir(parents=True, exist_ok=True)
    modlist.write_text("".join(line + "\n" for line in lines), encoding="utf-8")


class InstanceInfo:
    """The parts of the current instance an installation needs."""

    def __init__(self, instance: str):
        config = read_ini(instances_directory() / instance / INSTANCE_CONFIG_FILE)
        self.mods = instance_directory(instance, "modsDirectory")
        self.overwrite = instance_directory(instance, "overwriteDirectory")
        self.downloads = instance_directory(instance, "downloadsDirectory")
        profiles = instance_directory(instance, "profilesDirectory")
        profile = config.get("General", "selectedProfile", fallback="Default")
        self.profile = profiles / profile if profiles else None
        self.game = Path(config.get("General", "gamePath", fallback=""))
        edition = config.get("General", "gameEdition", fallback="")
        self.game_name = edition
        executable = next((item.executable for item in EDITIONS if item.id == edition), "")
        self.game_version = file_version(self.game / executable) if executable else ""

    def file_state(self, path: str) -> str:
        """For FOMOD file conditions: Active if the file is in the game's
        Data folder or an enabled mod, Inactive if only in disabled mods."""
        if resolve(self.game / "Data", path) is not None:
            return fomod.ACTIVE
        state = fomod.MISSING
        if self.mods and self.profile:
            for mod in read_mods(self.mods, self.profile):
                if resolve(self.mods / mod["name"], path) is not None:
                    if mod["enabled"]:
                        return fomod.ACTIVE
                    state = fomod.INACTIVE
        return state


@QmlElement
@QmlSingleton
class Installer(QObject):
    """Installs one archive at a time: install() extracts it and works out
    its layout; if the user has to choose (a FOMOD installer, or which folder
    to install), the dialog shows the choices, and confirm() installs."""

    changed = Signal()
    # Emitted when an installation ends or fails; error is "" on success.
    finished = Signal(str, str, str, arguments=["archivePath", "archiveName", "error"])
    # Emitted when uninstall() ends; archivePath is "" if the mod's archive
    # is not in the downloads folder, error is "" on success.
    uninstalled = Signal(str, str, str, arguments=["modName", "archivePath", "error"])

    def __init__(self, parent=None):
        super().__init__(parent)
        self._background = Background(self)
        self._reset()

    def _reset(self) -> None:
        # "idle", "extracting", "ready" (waiting for confirm()) or "installing".
        self._state = "idle"
        self._archive: Path | None = None
        self._temp: Path | None = None
        self._instance: InstanceInfo | None = None
        self._mod_name = ""
        # "simple", "fomod" or "manual".
        self._kind = ""
        self._content: Path | None = None
        self._folders: list[str] = []
        self._fomod_base: Path | None = None
        self._wizard: fomod.Wizard | None = None
        # The installed mod this archive is another version of, and the
        # versions involved, for the dialog.
        self._upgrade = {"mod": "", "from": "", "to": ""}
        # Installing over a mod of the same name adds to its files instead
        # of replacing them, like Mod Organizer 2's Merge.
        self._merge = False

    def _set_state(self, state: str) -> None:
        self._state = state
        self.changed.emit()

    state = Property(str, lambda self: self._state, notify=changed)
    kind = Property(str, lambda self: self._kind, notify=changed)
    archiveName = Property(str, lambda self: self._archive.name if self._archive else "", notify=changed)
    modName = Property(str, lambda self: self._mod_name, notify=changed)
    # { mod, from, to }: the installed mod (and versions) this archive
    # replaces as a newer or other version; mod is "" if none.
    upgrade = Property("QVariantMap", lambda self: self._upgrade, notify=changed)
    folders = Property("QVariantList", lambda self: self._folders, notify=changed)
    # The folder, relative to the archive ("." for its top level), whose files
    # will be installed, or "" if none is selected yet.
    selectedFolder = Property(
        str, lambda self: self._content.relative_to(self._temp).as_posix() if self._content and self._temp else "", notify=changed
    )

    def _get_mod_exists(self) -> bool:
        name = self._mod_name.strip()
        return bool(name and self._instance and self._instance.mods and (self._instance.mods / name).exists())

    modExists = Property(bool, _get_mod_exists, notify=changed)
    merge = Property(bool, lambda self: self._merge, notify=changed)

    @Slot(bool)
    def setMerge(self, merge: bool) -> None:
        self._merge = merge
        self.changed.emit()

    @Slot()
    def renameToFreeName(self) -> None:
        """Picks a name no mod has, e.g. "SkyUI (2)", like Mod Organizer 2's
        Rename."""
        if self._instance and self._instance.mods:
            self.setModName(free_mod_name(self._instance.mods, self._mod_name.strip()))

    def _get_name_error(self) -> str:
        name = self._mod_name.strip()
        if not name:
            return i18n("The mod name cannot be empty.")
        if _INVALID_NAME.search(name) or name in (".", ".."):
            return i18n("The name contains invalid characters. It must be a valid folder name.")
        return ""

    nameError = Property(str, _get_name_error, notify=changed)

    def _get_module_name(self) -> str:
        return self._wizard.config.name if self._wizard else ""

    moduleName = Property(str, _get_module_name, notify=changed)

    def _image_url(self, path: str) -> str:
        image = resolve(self._fomod_base, path) if path and self._fomod_base else None
        return QUrl.fromLocalFile(str(image)).toString() if image and image.is_file() else ""

    def _get_step(self) -> dict:
        """The FOMOD step shown: { index, name, groups: [{ name, type, plugins:
        [{ name, description, image, selected, enabled }] }], canGoBack,
        isLast, valid }."""
        wizard = self._wizard
        if wizard is None or wizard.current is None:
            return {}
        step = wizard.config.steps[wizard.current]
        groups = []
        for group_index, group in enumerate(step.groups):
            chosen = wizard.selections[(wizard.current, group_index)]
            groups.append({
                "name": group.name,
                "type": group.type,
                "plugins": [
                    {
                        "name": plugin.name,
                        "description": plugin.description,
                        "image": self._image_url(plugin.image),
                        "selected": plugin_index in chosen,
                        "enabled": wizard.is_enabled(group_index, plugin_index),
                    }
                    for plugin_index, plugin in enumerate(group.plugins)
                ],
            })
        return {
            "index": wizard.current,
            "name": step.name,
            "groups": groups,
            "canGoBack": len(wizard.history) > 1,
            "isLast": wizard.is_last(),
            "valid": wizard.is_valid(),
        }

    step = Property("QVariantMap", _get_step, notify=changed)

    def _get_can_confirm(self) -> bool:
        if self._state != "ready" or self._get_name_error():
            return False
        if self._kind == "fomod":
            return self._wizard is not None and self._wizard.is_last() and self._wizard.is_valid()
        return self._content is not None

    canConfirm = Property(bool, _get_can_confirm, notify=changed)

    @Slot(str)
    def install(self, archive_path: str) -> None:
        """Extracts the archive and prepares its installation."""
        if self._state != "idle":
            return
        instance = InstanceInfo(read_setting("CurrentInstance"))
        archive = Path(archive_path)
        if instance.mods is None or instance.profile is None:
            self.finished.emit(str(archive), archive.name, i18n("Create an instance before installing mods."))
            return
        bsdtar = shutil.which("bsdtar")
        if not bsdtar:
            self.finished.emit(str(archive), archive.name, i18n("bsdtar is needed to extract mods but was not found. Install bsdtar: the libarchive-tools package on Debian and Ubuntu, bsdtar on Fedora and openSUSE, libarchive on Arch."))
            return
        try:
            instance.mods.mkdir(parents=True, exist_ok=True)
            # Next to the mods folder, so files are hard linked, not copied.
            temp = Path(tempfile.mkdtemp(prefix=".atmora-install-", dir=instance.mods.parent))
        except OSError:
            temp = Path(tempfile.mkdtemp(prefix="atmora-install-"))
        self._archive, self._temp, self._instance = archive, temp, instance
        self._mod_name = default_mod_name(archive, read_archive_meta(archive))
        if upgraded := upgraded_mod(instance, archive):
            # Installed over it, so its old files go and its place stays.
            self._mod_name = upgraded
            self._upgrade = {
                "mod": upgraded,
                "from": read_ini(instance.mods / upgraded / "meta.ini").get("General", "version", fallback=""),
                "to": read_archive_meta(archive).get("General", "version", fallback=""),
            }
        self._set_state("extracting")

        def extract() -> str:
            (temp / "archive").mkdir()
            result = subprocess.run([bsdtar, "-xf", str(archive), "-C", str(temp / "archive")], capture_output=True, text=True, env=bsdtar_environment())
            if result.returncode != 0:
                return i18n("Could not extract %1: %2", archive.name, result.stderr.strip())
            remove_symlinks(temp / "archive")
            return ""

        self._background.run(extract, self._on_extracted)

    def _on_extracted(self, result: str | None, error: str) -> None:
        error = result or error
        if error:
            self._fail(error)
            return
        extracted = self._temp / "archive"
        try:
            if config := find_fomod(extracted):
                self._fomod_base = config.parent.parent
                context = fomod.Context(file_state=self._instance.file_state, game_version=self._instance.game_version)
                self._wizard = fomod.Wizard(fomod.parse_module_config(config.read_bytes()), context)
                self._kind = "fomod"
            elif content := find_content(extracted):
                self._content = content
                self._kind = "simple"
            else:
                self._folders = folder_choices(extracted)
                self._kind = "manual"
        except (OSError, fomod.FomodError) as error:
            self._fail(str(error))
            return
        self._set_state("ready")

    def _fail(self, error: str) -> None:
        archive = self._archive
        self._cleanup()
        self.finished.emit(str(archive), archive.name, error)

    def _cleanup(self) -> None:
        if self._temp:
            shutil.rmtree(self._temp, ignore_errors=True)
        self._reset()
        self.changed.emit()

    @Slot(str)
    def setModName(self, name: str) -> None:
        # Kept as typed, so spaces can be typed; trimmed when installing.
        self._mod_name = name
        self.changed.emit()

    @Slot(str)
    def selectFolder(self, folder: str) -> None:
        """For archives without a recognised layout: installs the files in
        folder (relative to the archive)."""
        if self._kind == "manual" and folder in self._folders:
            self._content = self._temp / "archive" / folder
            self.changed.emit()

    @Slot(int, int, bool)
    def selectPlugin(self, group: int, plugin: int, selected: bool) -> None:
        if self._wizard:
            self._wizard.select(group, plugin, selected)
            self.changed.emit()

    @Slot()
    def nextStep(self) -> None:
        if self._wizard and self._wizard.next():
            self.changed.emit()

    @Slot()
    def previousStep(self) -> None:
        if self._wizard and self._wizard.back():
            self.changed.emit()

    @Slot(str)
    def uninstall(self, name: str) -> None:
        """Removes an installed mod from the mods folder and the mod list.
        Its archive stays in the downloads folder, to install again."""
        self.uninstallMany([name])

    @Slot("QStringList")
    def uninstallMany(self, names: list[str]) -> None:
        """Uninstalls mods one after another (each rewrites modlist.txt), then
        emits uninstalled once, with the names joined."""
        instance_name = read_setting("CurrentInstance")

        def work() -> str:
            archive = ""
            for name in names:
                archive = uninstall_mod(instance_name, name)
            return archive if len(names) == 1 else ""

        self._background.run(work, lambda archive, error: self.uninstalled.emit(", ".join(names), archive or "", error))

    @Slot(str, result=str)
    def createModFromOverwrite(self, name: str) -> str:
        """Moves the loose files in the overwrite folder into a new mod;
        returns a user-facing error, or ""."""
        try:
            create_mod_from_overwrite(read_setting("CurrentInstance"), name.strip())
        except OSError as error:
            return error.strerror or str(error)
        return ""

    @Slot(result=str)
    def clearOverwrite(self) -> str:
        """Moves the loose files in the overwrite folder to the trash;
        returns a user-facing error, or ""."""
        overwrite = InstanceInfo(read_setting("CurrentInstance")).overwrite
        for entry in sorted(overwrite.iterdir()) if overwrite and overwrite.is_dir() else []:
            if not QFile.moveToTrash(str(entry)):
                return i18n("Could not move %1 to the trash.", entry.name)
        return ""

    @Slot()
    def cancel(self) -> None:
        if self._state == "ready":
            self._cleanup()

    @Slot()
    def confirm(self) -> None:
        """Installs with the current choices, replacing a mod of the same
        name, or adding to its files when merging."""
        if not self._get_can_confirm():
            return
        name, archive, instance, temp, merge = self._mod_name.strip(), self._archive, self._instance, self._temp, self._merge
        content, base = self._content, self._fomod_base
        files = self._wizard.files() if self._wizard else None
        self._set_state("installing")

        def work() -> str:
            # Built next to the mods folder first, so a failure never leaves a
            # half installed mod, and an existing one is only replaced once
            # the new one is complete.
            staging = temp / "mod"
            staging.mkdir()
            target = instance.mods / name
            try:
                if merge and target.is_dir():
                    # The installed files first, so the archive's replace them.
                    place(target, staging, "")
                if files is not None:
                    if error := place_fomod(base, files, staging):
                        return error
                else:
                    place_content(content, staging)
                write_mod_meta(staging, archive, instance)
                replaced = temp / "replaced"
                old_archive = read_ini(target / "meta.ini").get("General", "installationFile", fallback="") if target.exists() else ""
                if target.exists():
                    shutil.move(target, replaced)
                try:
                    shutil.move(staging, target)
                except OSError:
                    if replaced.exists():
                        shutil.rmtree(target, ignore_errors=True)
                        shutil.move(replaced, target)
                    raise
                add_to_modlist(instance.profile / "modlist.txt", name)
                write_archive_meta(archive, {"installed": "true", "uninstalled": "false"})
                # The version it replaced no longer is installed.
                if old_archive and old_archive != archive.name and instance.downloads and (instance.downloads / old_archive).is_file():
                    write_archive_meta(instance.downloads / old_archive, {"installed": "false", "uninstalled": "true"})
            except OSError as error:
                return i18n("Could not install %1: %2", name, error.strerror or str(error))
            return ""

        def done(result: str | None, error: str) -> None:
            self._cleanup()
            self.finished.emit(str(archive), archive.name, result or error)

        self._background.run(work, done)


def write_mod_meta(mod: Path, archive: Path, instance: InstanceInfo) -> None:
    """The mod's meta.ini in Mod Organizer 2's format, from the archive's
    Nexus Mods information."""
    archive_meta = read_archive_meta(archive)
    meta = read_ini(mod / "meta.ini")
    if not meta.has_section("General"):
        meta.add_section("General")
    general = archive_meta["General"] if archive_meta.has_section("General") else {}
    meta["General"].update({
        "gameName": general.get("gameName", "") or instance.game_name,
        "modid": general.get("modID", "0") or "0",
        "version": general.get("version", ""),
        "installationFile": archive.name,
    })
    if general.get("fileID"):
        meta["installedFiles"] = {"size": "1", "1\\modid": meta["General"]["modid"], "1\\fileid": general["fileID"]}
    write_ini(mod / "meta.ini", meta)


def uninstall_mod(instance_name: str, name: str) -> str:
    """Deletes the mod's folder, removes it from modlist.txt and marks its
    archive as not installed. Returns the archive's path, or "" if it is not
    in the downloads folder. Raises OSError."""
    instance = InstanceInfo(instance_name)
    if instance.mods is None or instance.profile is None:
        raise OSError(i18n("Create an instance first."))
    mod = instance.mods / name
    # Only ever a folder directly inside the mods folder.
    if not name or _INVALID_NAME.search(name) or name in (".", "..") or not mod.is_dir() or mod.is_symlink():
        raise OSError(i18n("There is no installed mod called %1.", name))
    installation_file = read_ini(mod / "meta.ini").get("General", "installationFile", fallback="")
    write_modlist(instance.profile, [entry for entry in read_mods(instance.mods, instance.profile) if entry["name"] != name])
    shutil.rmtree(mod)
    downloads = instance_directory(instance_name, "downloadsDirectory")
    archive = downloads / Path(installation_file).name if downloads and installation_file else None
    if archive is None or not archive.is_file():
        return ""
    # As Mod Organizer 2 marks it.
    write_archive_meta(archive, {"installed": "false", "uninstalled": "true"})
    return str(archive)


def create_mod_from_overwrite(instance_name: str, name: str) -> None:
    """Moves everything in the overwrite folder into a new, enabled mod
    called name, with the highest priority. Raises OSError."""
    instance = InstanceInfo(instance_name)
    if instance.mods is None or instance.profile is None or instance.overwrite is None:
        raise OSError(i18n("Create an instance first."))
    if not name or _INVALID_NAME.search(name) or name in (".", ".."):
        raise OSError(i18n("The name contains invalid characters. It must be a valid folder name."))
    entries = sorted(instance.overwrite.iterdir()) if instance.overwrite.is_dir() else []
    if not entries:
        raise OSError(i18n("The overwrite folder is empty."))
    mod = instance.mods / name
    if mod.exists():
        raise OSError(i18n("There is already a mod called %1.", name))
    mod.mkdir(parents=True)
    for entry in entries:
        shutil.move(entry, mod / entry.name)
    add_to_modlist(instance.profile / "modlist.txt", name)
