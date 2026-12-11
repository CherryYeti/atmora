"""The files in a downloaded archive, or the files an installed mod adds to
the game folder and how they conflict with other mods, for the file list
dialog."""

from pathlib import Path

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import QmlElement, QmlSingleton

from atmora.appconfig import read_setting
from atmora.background import Background
from atmora.i18n import i18n
from atmora.installer import InstanceInfo, archive_files
from atmora.modlist import OVERWRITE, conflict_indexes, display_name, file_providers, label_mod, load_order, mod_files, read_mods

QML_IMPORT_NAME = "com.cherryyeti.atmora"
QML_IMPORT_MAJOR_VERSION = 1


@QmlElement
@QmlSingleton
class FileListing(QObject):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._background = Background(self)
        # "archive" or "mod" (paths relative to the game folder).
        self._kind = ""
        self._name = ""
        # [{ path, archive, note, overridden }]: archive is the .bsa the
        # file is in ("" for a loose file); note says which mods the file
        # overrides or is overridden by.
        self._files: list[dict] = []
        self._busy = False
        self._error = ""
        # Results of a listing that was replaced by a newer one are dropped.
        self._request = 0

    kind = Property(str, lambda self: self._kind, notify=changed)
    name = Property(str, lambda self: self._name, notify=changed)
    files = Property("QVariantList", lambda self: self._files, notify=changed)
    busy = Property(bool, lambda self: self._busy, notify=changed)
    error = Property(str, lambda self: self._error, notify=changed)

    def _list(self, kind: str, name: str, work) -> None:
        self._request += 1
        request = self._request
        self._kind, self._name, self._files, self._busy, self._error = kind, name, [], True, ""
        self.changed.emit()

        def done(files: list[str] | None, error: str) -> None:
            if request == self._request:
                self._files, self._busy, self._error = files or [], False, error
                self.changed.emit()

        self._background.run(work, done)

    @Slot(str)
    def listArchive(self, path: str) -> None:
        """Lists the files inside a downloaded archive."""
        archive = Path(path)
        self._list("archive", archive.name, lambda: [{"path": path, "archive": "", "note": "", "overridden": False} for path in archive_files(archive)])

    @Slot(str)
    def listMod(self, name: str) -> None:
        """Lists the files an installed mod of the current instance adds to
        the game folder; OVERWRITE lists the loose files in the overwrite
        folder."""
        instance = InstanceInfo(read_setting("CurrentInstance"))
        self._list("mod", display_name(name), lambda: mod_conflicts(instance, name))


def mod_conflicts(instance: InstanceInfo, name: str) -> list[dict]:
    """The files of the mod called name, loose and in the archives its
    plugins load, each with the enabled mods it overrides or is overridden
    by, counting the mod as enabled."""
    if instance.mods is None or instance.profile is None:
        return []
    mods = [dict(mod, enabled=True) if mod["name"] == name else mod for mod in read_mods(instance.mods, instance.profile)]
    loose = [(mod["name"], {path.lower(): path for path in mod_files(instance.mods / mod["name"])}) for mod in mods if mod["enabled"]]
    # The overwrite folder is mounted above every mod.
    if instance.overwrite is not None:
        loose.append((OVERWRITE, {path.lower(): path for path in mod_files(instance.overwrite)}))
    plugins = load_order(instance.game_name, str(instance.game), instance.mods, mods, instance.overwrite) if instance.game.is_absolute() else []
    indexes = conflict_indexes(instance.mods, loose, plugins)
    providers = file_providers(indexes)
    files = []
    for label, index in indexes:
        if label_mod(label) != name:
            continue
        archive = label.partition("/")[2]
        for key, path in index.items():
            names = providers[key]
            others = [other for other in names if label_mod(other) != name]
            if not others:
                note, overridden = "", False
            elif label != names[-1]:
                note, overridden = i18n("Overridden by %1", display_name(names[-1])), True
            else:
                note, overridden = i18n("Overrides %1", ", ".join(display_name(other) for other in others)), False
            files.append({"path": path, "archive": archive, "note": note, "overridden": overridden})
    return sorted(files, key=lambda file: (file["archive"].lower(), file["path"].lower()))
