"""Runs SKSE, the Skyrim launcher or the game through Steam, inside the
game's Proton prefix, with the executable and Proton version picked in Atmora.

Atmora cannot start Proton itself, so it has Steam do it, the way SteamTinkerLaunch does: Atmora
installs a Steam compatibility tool in compatibilitytools.d/atmora and makes
Skyrim use it (Properties > Compatibility). Steam then runs the tool's script
instead of Proton:

    atmora-proton <verb> <executable> [arguments]

If Atmora has just asked Steam to start the game (by writing a launch request
next to the script and opening steam://rungameid/<app id>), the script swaps
the executable for the one picked in Atmora and runs the picked Proton inside
its Steam Linux Runtime, exactly like Steam would, so the game keeps its
prefix, overlay and playtime tracking. If instead the user pressed Play in
Steam, the script opens Atmora, like Mod Organizer 2 set up as the game's
launcher.
"""

import configparser
import shlex
import sys
import time
from pathlib import Path

from PySide6.QtCore import Property, QCoreApplication, QObject, QTimer, Signal, Slot
from PySide6.QtQml import QmlElement, QmlSingleton

from atmora import steam
from atmora.appconfig import read_setting
from atmora.background import Background
from atmora.deploy import mount_instance, unmount_instance
from atmora.installer import InstanceInfo, resolve
from atmora.modlist import mount_path, prefix_path, read_mods
from atmora.scriptextender import failed_plugins, log_path
from atmora.i18n import i18n, i18np
from atmora.instancemanager import INSTANCE_CONFIG_FILE, contains_file, instances_directory
from atmora.settings import read_ini, write_ini

QML_IMPORT_NAME = "com.cherryyeti.atmora"
QML_IMPORT_MAJOR_VERSION = 1

# What can be run, per edition: (id, executable). The first available one is
# the default.
TARGETS = {
    "SkyrimSE": [("skse", "skse64_loader.exe"), ("launcher", "SkyrimSELauncher.exe"), ("game", "SkyrimSE.exe")],
    "Skyrim": [("skse", "skse_loader.exe"), ("launcher", "SkyrimLauncher.exe"), ("game", "TESV.exe")],
    "SkyrimVR": [("skse", "sksevr_loader.exe"), ("game", "SkyrimVR.exe")],
}
# Programs that come with mods and only work with the mods mounted, as
# (id, name, candidate paths relative to Data, preferred first). Offered in the
# run dropdown when an enabled mod (or the game's Data folder) has one.
MOD_TOOLS = [
    ("bodyslide", "BodySlide", ["CalienteTools/BodySlide/BodySlide x64.exe", "CalienteTools/BodySlide/BodySlide.exe"]),
    ("fnis", "FNIS", ["tools/GenerateFNIS_for_Users/GenerateFNISforUsers.exe"]),
]
# A request older than this is ignored, so a stale one never hijacks a later
# Play click in Steam.
REQUEST_TIMEOUT_SECONDS = 120
TOOL_NAME = "atmora"
TOOL_SCRIPT = "atmora-proton"
# How long Run waits for Steam to start the program before giving up.
START_TIMEOUT_SECONDS = 90
# Proton version recommended in onboarding.
RECOMMENDED_PROTON = "proton-10.0-4"


def tool_dir(root: Path) -> Path:
    """Inside the Steam install, so Steam (also Flatpak Steam, in its own
    sandbox) can run the script and read launch requests."""
    return root / "compatibilitytools.d" / TOOL_NAME


def launch_request(root: Path) -> Path:
    return tool_dir(root) / "launch-request"


def running_file(root: Path) -> Path:
    """Holds the executable the tool is running; removed when it exits."""
    return tool_dir(root) / "running"


def session_file(root: Path) -> Path:
    """Exists while Play in Steam has opened Atmora and the tool waits in that
    Steam session for programs to run."""
    return tool_dir(root) / "session"


# Passed to Atmora when the tool starts it from Play in Steam. Outside of
# that, Atmora (after onboarding) only hands over to Steam.
STEAM_SESSION_ARGUMENT = "--steam-session"


def atmora_command() -> str:
    """Command that starts this Atmora from Play in Steam, with the same
    Python and package, whether installed or run from source."""
    package_parent = str(Path(__file__).resolve().parent.parent)
    return f"env PYTHONPATH={shlex.quote(package_parent)} {shlex.quote(sys.executable)} -m atmora {STEAM_SESSION_ARGUMENT}"


def tool_script(root: Path, proton: dict, runtime: Path | None) -> str:
    executables = sorted({exe.lower() for targets in TARGETS.values() for _, exe in targets})
    # The Proton tool's own command line, e.g. "/proton %verb%".
    proton_command = " ".join(
        '"$verb"' if word == "%verb%" else shlex.quote(proton["path"] + word if index == 0 else word)
        for index, word in enumerate(shlex.split(proton["commandline"]))
    )
    runtime_dir = str(runtime.parent) if runtime else ""
    run_proton = (
        f'STEAM_COMPAT_TOOL_PATHS={shlex.quote(proton["path"] + ":" + runtime_dir)}"${{STEAM_COMPAT_TOOL_PATHS:+:$STEAM_COMPAT_TOOL_PATHS}}" \\\n'
        f'        {shlex.quote(str(runtime))} --verb="$verb" -- {proton_command} "$@"'
        if runtime
        else f'{proton_command} "$@"'
    )
    return f"""#!/bin/bash
# Generated by Atmora; changes are overwritten. Steam runs this compatibility
# tool for Skyrim as: atmora-proton <verb> <executable> [arguments]
# Proton: {proton["name"]} ({proton["version"]})
request={shlex.quote(str(launch_request(root)))}
session={shlex.quote(str(session_file(root)))}
running={shlex.quote(str(running_file(root)))}
verb="$1"
shift

# Runs Steam's command with Proton, like Steam would.
run_proton() {{
    {run_proton}
}}

# Reads and removes Atmora's launch request: the program (relative to the
# game folder, or an absolute path), its working folder (or an empty line),
# then one extra argument per line.
read_request() {{
    mapfile -t request_lines < "$request"
    rm -f "$request"
    target="${{request_lines[0]}}"
    workdir="${{request_lines[1]}}"
    extra=("${{request_lines[@]:2}}")
}}

# Runs Steam's command with the game executable replaced by $1, adding the
# request's extra arguments, in its working folder if it has one.
run_target() {{
    target="$1"
    shift
    for arg do
        shift
        case "$(basename -- "$arg" | tr '[:upper:]' '[:lower:]')" in
            {"|".join(executables)})
                if [ "${{target#/}}" != "$target" ]; then arg="$target"; else arg="$(dirname -- "$arg")/$target"; fi ;;
        esac
        set -- "$@" "$arg"
    done
    set -- "$@" "${{extra[@]}}"
    # Tells Atmora what runs, so it can lock itself until it exits.
    printf '%s\\n' "$target" > "$running"
    if [ -n "$workdir" ]; then
        (cd "$workdir" && run_proton "$@")
    else
        run_proton "$@"
    fi
    status=$?
    rm -f "$running"
    return $status
}}

is_game() {{
    case "$(basename -- "$1" | tr '[:upper:]' '[:lower:]')" in
        {"|".join(executables)}) return 0 ;;
    esac
    return 1
}}

if [ -f "$request" ] && [ $(( $(date +%s) - $(stat -c %Y "$request") )) -le {REQUEST_TIMEOUT_SECONDS} ]; then
    # Atmora asked Steam to start the game.
    read_request
    trap 'rm -f "$running"' EXIT
    trap 'exit 1' INT TERM
    run_target "$target" "$@"
    exit $?
fi

if [ "$verb" = waitforexitandrun ] && is_game "$1"; then
    # The user pressed Play in Steam: open Atmora instead of the game, and
    # keep this Steam session (shown as running) open while Atmora runs. Run
    # in Atmora then starts programs right here, inside the session. Atmora
    # runs as a systemd user service, not as a child of this script. systemd's
    # environment lacks the display and desktop session, so pass those along
    # (without the desktop, Qt falls back to the Fusion style). That includes
    # the session bus: some desktops run their own (e.g. dbus-run-session), and
    # only that one reaches the desktop's portals.
    unit="atmora-steam-$$"
    passed=
    for name in DBUS_SESSION_BUS_ADDRESS WAYLAND_DISPLAY DISPLAY XAUTHORITY XDG_CURRENT_DESKTOP XDG_SESSION_DESKTOP XDG_SESSION_TYPE \\
        KDE_FULL_SESSION KDE_SESSION_VERSION QT_QPA_PLATFORMTHEME QT_STYLE_OVERRIDE LANG LANGUAGE LC_ALL LC_MESSAGES; do
        [ -n "$(printenv "$name")" ] && passed="$passed -E $name"
    done
    if systemd-run --user --quiet --collect --unit="$unit" $passed \\
        {atmora_command()} 2>/dev/null; then
        trap 'rm -f "$session" "$running"' EXIT
        trap 'exit 0' INT TERM
        # Only requests made during this session count.
        rm -f "$request"
        : > "$session"
        # Steam tracks (and preloads its overlay into) every process started
        # in the session, so the loop below only uses shell builtins: it
        # watches Atmora's process in /proc and waits on a pipe nobody writes
        # to instead of running systemctl and sleep every second.
        pid=$(systemctl --user show --property=MainPID --value "$unit")
        pause=$(mktemp -u)
        mkfifo "$pause" && exec 3<>"$pause"
        rm -f "$pause"
        while if [ "${{pid:-0}}" -gt 0 ]; then [ -d "/proc/$pid" ]; else systemctl --user --quiet is-active "$unit"; fi; do
            if [ -f "$request" ]; then
                read_request
                run_target "$target" "$@"
            fi
            read -r -t 1 -u 3 _
        done
    else
        # No systemd (e.g. inside Flatpak Steam): open Atmora through the
        # desktop, without a session.
        env -u LD_PRELOAD -u LD_LIBRARY_PATH xdg-open atmora://open >/dev/null 2>&1
    fi
    exit 0
fi

# Anything else, such as Steam's first-run install scripts, runs normally.
run_proton "$@"
"""


def install_tool(root: Path, proton: dict, runtime: Path | None) -> None:
    directory = tool_dir(root)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "compatibilitytool.vdf").write_text(
        steam.dump_vdf([("compatibilitytools", [("compat_tools", [(TOOL_NAME, [
            ("install_path", "."),
            ("display_name", "Atmora"),
            ("from_oslist", "windows"),
            ("to_oslist", "linux"),
        ])])])]),
        encoding="utf-8",
    )
    (directory / "toolmanifest.vdf").write_text(
        steam.dump_vdf([("manifest", [("version", "2"), ("commandline", f"/{TOOL_SCRIPT} %verb%")])]),
        encoding="utf-8",
    )
    script = directory / TOOL_SCRIPT
    script.write_text(tool_script(root, proton, runtime), encoding="utf-8")
    script.chmod(0o755)


def resolve_proton(root: Path, proton_path: str) -> tuple[dict | None, Path | None, str]:
    """The installed Proton at proton_path and the Steam Linux Runtime entry
    point it needs, or a user-facing error."""
    proton = next((proton for proton in steam.installed_protons(root, exclude=TOOL_NAME) if proton["path"] == proton_path), None)
    if proton is None:
        return None, None, i18n("The selected Proton version is not installed. Install it in Steam first.")
    runtime = steam.runtime_entry_point(root, proton["runtimeAppId"]) if proton["runtimeAppId"] else None
    if proton["runtimeAppId"] and runtime is None:
        return None, None, i18n("The Steam Linux Runtime that %1 needs is not installed. Start any game with this Proton version in Steam once to install it.", proton["name"])
    return proton, runtime, ""


def current_steam_game() -> tuple[Path, str] | None:
    """Steam install and edition of the current instance's game, if Skyrim
    is set up to run through Atmora's tool there."""
    name = read_setting("CurrentInstance")
    if not name:
        return None
    _, config = instance_config(name)
    edition = config.get("General", "gameEdition", fallback="")
    game_path = config.get("General", "gamePath", fallback="")
    root = steam.steam_root_for(game_path) if game_path else None
    if root is None or edition not in steam.STEAM_APP_IDS:
        return None
    if not (tool_dir(root) / TOOL_SCRIPT).exists() or steam.compat_tool(root, steam.STEAM_APP_IDS[edition]) != TOOL_NAME:
        return None
    return root, edition


def play_in_steam(root: Path, edition: str) -> bool:
    """Has the running Steam start the game, which opens Atmora through the
    tool. Returns False if Steam is not running."""
    return steam.send_command(root, f"steam://rungameid/{steam.STEAM_APP_IDS[edition]}")


def start_through_steam(root: Path, edition: str, exe: str, working_directory: str = "", arguments: list[str] | None = None) -> str:
    """Has Steam run exe (relative to the game folder, or absolute) in the
    game's Proton prefix through Atmora's tool, with arguments added to the
    game's and in working_directory if given. Returns a user-facing error,
    or "" on success."""
    in_session = session_file(root).exists()
    if not in_session and not steam.steam_is_running(root):
        return i18n("Steam is not running. Start Steam, then try again.")
    try:
        # One line each, read by the tool's read_request.
        lines = [exe, working_directory, *(arguments or [])]
        if any("\n" in line for line in lines):
            return i18n("Programs, folders and arguments cannot contain line breaks.")
        launch_request(root).write_text("".join(line + "\n" for line in lines), encoding="utf-8")
    except OSError:
        return i18n("Could not write %1.", str(launch_request(root)))
    # Inside a session (Atmora was opened with Play in Steam) the waiting tool
    # picks the request up. Otherwise ask Steam to start the game. This goes
    # through Steam's command pipe rather than a steam:// link, which some
    # desktop setups open without passing the link on.
    if not in_session and not steam.send_command(root, f"steam://rungameid/{steam.STEAM_APP_IDS[edition]}"):
        return i18n("Could not reach Steam. Start Steam, then try again.")
    return ""


# Mod Organizer 2's section for custom executables (title, binary, arguments,
# workingDirectory per entry, numbered from 1, with a size key).
EXECUTABLES_SECTION = "customExecutables"


def read_executables(config: configparser.ConfigParser) -> list[dict]:
    """The custom executables of an instance's atmora.ini."""
    if not config.has_section(EXECUTABLES_SECTION):
        return []
    section = config[EXECUTABLES_SECTION]
    try:
        size = int(section.get("size", "0"))
    except ValueError:
        size = 0
    return [
        {key: section.get(f"{index}\\{key}", "") for key in ("title", "binary", "arguments", "workingDirectory")}
        for index in range(1, size + 1)
        if section.get(f"{index}\\binary")
    ]


def write_executables(config: configparser.ConfigParser, executables: list[dict]) -> None:
    config.remove_section(EXECUTABLES_SECTION)
    config.add_section(EXECUTABLES_SECTION)
    config.set(EXECUTABLES_SECTION, "size", str(len(executables)))
    for index, executable in enumerate(executables, 1):
        for key in ("title", "binary", "arguments", "workingDirectory"):
            config.set(EXECUTABLES_SECTION, f"{index}\\{key}", executable.get(key, ""))


def split_arguments(text: str) -> list[str]:
    """Command line arguments, split like a shell does but keeping
    backslashes, which Windows paths are full of."""
    lexer = shlex.shlex(text, posix=True)
    lexer.whitespace_split = True
    lexer.escape = ""
    try:
        return list(lexer)
    except ValueError:
        return text.split()


def game_relative(instance: InstanceInfo, path: Path) -> str:
    """Where path is when the mods are mounted, relative to the game folder:
    a file in a mod (or the overwrite folder) is mounted into Data. "" for
    a path outside the game, the mods and the overwrite folder."""
    for folder, in_mod in ((instance.mods, True), (instance.overwrite, False), (instance.game, None)):
        if folder is None or not path.is_relative_to(folder):
            continue
        relative = path.relative_to(folder)
        if in_mod:
            # Inside mods/<mod>/: drop the mod's folder.
            relative = Path(*relative.parts[1:])
        return relative.as_posix() if in_mod is None else mount_path(relative.as_posix())
    return ""


def mod_tools(instance_name: str, game: Path) -> list[dict]:
    """The MOD_TOOLS present in the enabled mods or the game's Data folder,
    as run targets whose exe is relative to the game folder."""
    instance = InstanceInfo(instance_name)
    folders = [game / "Data"]
    if instance.mods and instance.profile:
        folders += [instance.mods / mod["name"] for mod in read_mods(instance.mods, instance.profile) if mod["enabled"]]
    tools = []
    for tool_id, name, candidates in MOD_TOOLS:
        # Links in Data belong to mods still mounted after Unlock, which may
        # be disabled by now, so only real files there count.
        path = next(
            (candidate for candidate in candidates if any((found := resolve(folder, candidate)) and not found.is_symlink() for folder in folders)),
            None,
        )
        if path:
            tools.append({"id": tool_id, "name": i18n("%1 (%2)", name, path.rsplit("/", 1)[-1]), "exe": f"Data/{path}", "tool": True})
    return tools


def plugin_failures(instance_name: str, since: float) -> str:
    """A message listing the SKSE plugins that failed to load, from the log
    SKSE wrote after since (a time.time()), or "" if all loaded or SKSE did
    not run. Names the mod each plugin comes from."""
    instance = InstanceInfo(instance_name)
    prefix = prefix_path(instance.game_name, str(instance.game))
    log = log_path(instance.game_name, prefix) if prefix else None
    try:
        if log is None or log.stat().st_mtime < since:
            return ""
        failures = failed_plugins(log.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return ""
    if not failures:
        return ""
    mods = read_mods(instance.mods, instance.profile) if instance.mods and instance.profile else []
    lines = []
    for file, reason in failures:
        # The enabled mod with the highest priority that has the file won.
        mod = next((mod["name"] for mod in reversed(mods) if mod["enabled"] and resolve(instance.mods / mod["name"], f"SKSE/Plugins/{file}")), "")
        lines.append(i18n("%1 from %2: %3", file, mod, reason) if mod else i18n("%1: %2", file, reason))
    return i18np(
        "SKSE could not load %1 plugin:\n%2\nThis usually means the plugin does not support game version %3. Check its Nexus Mods page, or disable it.",
        "SKSE could not load %1 plugins:\n%2\nThis usually means the plugins do not support game version %3. Check their Nexus Mods pages, or disable them.",
        len(failures), "\n".join(lines), instance.game_version or "?",
    )


def instance_config(name: str) -> tuple[Path, configparser.ConfigParser]:
    path = instances_directory() / name / INSTANCE_CONFIG_FILE
    return path, read_ini(path)


@QmlElement
@QmlSingleton
class GameLauncher(QObject):
    changed = Signal()
    stateChanged = Signal()
    # Emitted when a program could not be started after Run.
    runFailed = Signal(str)
    # Emitted after a program exited if SKSE could not load some plugins.
    pluginsFailed = Signal(str)
    # Something the user should know about a Run that went ahead.
    notice = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._instance = ""
        self._edition = ""
        self._game_path = ""
        self._targets: list[dict] = []
        self._executables: list[dict] = []
        self._target = ""
        # Like Mod Organizer 2, Atmora locks itself while a program it started
        # runs: "idle", "mounting" (mounting the mods), "starting" (waiting
        # for Steam) or "running".
        self._state = "idle"
        self._running_name = ""
        self._waited = 0
        # When the last Run started, to tell its SKSE log from older ones.
        self._run_started = 0.0
        self._watch = QTimer(self)
        self._watch.setInterval(1000)
        self._watch.timeout.connect(self._check_running)
        self._background = Background(self)
        if app := QCoreApplication.instance():
            app.aboutToQuit.connect(self._unmount_unless_running)
        self.refresh()
        # Mods left mounted by a crash.
        self._unmount_unless_running()

    def _unmount_unless_running(self) -> None:
        """Restores the game folder, unless a program started with Run
        (possibly after Unlock) still uses the mounted mods."""
        root = steam.steam_root_for(self._game_path) if self._game_path else None
        if root is None or not running_file(root).exists():
            unmount_instance()

    def _get_state(self) -> str:
        return self._state

    state = Property(str, _get_state, notify=stateChanged)

    # Display name of the program being started or running.
    runningName = Property(str, lambda self: self._running_name, notify=stateChanged)

    def _set_state(self, state: str, name: str | None = None) -> None:
        if name is not None:
            self._running_name = name
        if state != self._state or name is not None:
            self._state = state
            if state == "idle":
                self._watch.stop()
            else:
                self._watch.start()
            self.stateChanged.emit()

    def _check_running(self) -> None:
        if self._state == "mounting":
            return
        root = steam.steam_root_for(self._game_path) if self._game_path else None
        if root is None:
            self._set_state("idle")
            return
        if running_file(root).exists():
            if self._state != "running":
                self._set_state("running")
            return
        if self._state == "running":
            # The program exited.
            self._set_state("idle")
            unmount_instance()
            if report := plugin_failures(self._instance, self._run_started):
                self.pluginsFailed.emit(report)
            return
        # Still starting: give up once Steam had enough time.
        self._waited += 1
        if self._waited >= START_TIMEOUT_SECONDS and launch_request(root).exists():
            launch_request(root).unlink(missing_ok=True)
            self._set_state("idle")
            unmount_instance()
            self.runFailed.emit(i18n("Steam did not start %1. Check that Steam is running and that Skyrim uses Atmora's compatibility tool.", self._running_name))

    @Slot()
    def unlock(self) -> None:
        """Stops waiting for the program, like Mod Organizer 2's Unlock. The
        mods stay mounted, since the program may still run; the next Run or
        quitting Atmora unmounts them."""
        self._set_state("idle")

    @Slot()
    def refresh(self) -> None:
        """Reloads the current instance's game and saved choice."""
        self._instance = read_setting("CurrentInstance")
        _, config = instance_config(self._instance) if self._instance else (None, None)
        self._edition = config.get("General", "gameEdition", fallback="") if config else ""
        self._game_path = config.get("General", "gamePath", fallback="") if config else ""
        if config:
            self._update_tool(config.get("General", "protonPath", fallback=""))
        self.refreshTargets()

    @Slot()
    def refreshTargets(self) -> None:
        """Rereads which programs can be run, e.g. after mods changed."""
        names = {"skse": i18n("SKSE"), "launcher": i18n("Skyrim Launcher"), "game": i18n("Skyrim")}
        game_dir = Path(self._game_path)
        self._targets = [
            {"id": target_id, "name": i18n("%1 (%2)", names[target_id], exe), "exe": exe}
            for target_id, exe in TARGETS.get(self._edition, [])
            if contains_file(game_dir, exe)
        ]
        if self._game_path:
            self._targets += mod_tools(self._instance, game_dir)
        _, config = instance_config(self._instance) if self._instance else (None, None)
        self._executables = read_executables(config) if config else []
        self._targets += [
            {
                "id": f"custom-{index}",
                "name": executable["title"] or Path(executable["binary"]).name,
                "exe": executable["binary"],
                "arguments": executable["arguments"],
                "workingDirectory": executable["workingDirectory"],
                "custom": True,
            }
            for index, executable in enumerate(self._executables)
        ]
        saved = config.get("General", "launchTarget", fallback="") if config else ""
        ids = [target["id"] for target in self._targets]
        self._target = saved if saved in ids else (ids[0] if ids else "")
        self.changed.emit()

    def _update_tool(self, proton_path: str) -> None:
        """Rewrites the tool installed during onboarding, so fixes in newer
        versions of Atmora reach it. Never installs it or changes Steam's
        settings; that only happens in onboarding."""
        root = steam.steam_root_for(self._game_path) if self._game_path else None
        if root is None or not (tool_dir(root) / TOOL_SCRIPT).exists():
            return
        proton, runtime, error = resolve_proton(root, proton_path)
        if not error:
            try:
                install_tool(root, proton, runtime)
            except OSError:
                pass

    # The executables that exist in the game folder: [{ id, name, exe }].
    targets = Property("QVariantList", lambda self: self._targets, notify=changed)

    # The picked executable's id; saved in the instance's atmora.ini.
    def _get_target(self) -> str:
        return self._target

    def _set_target(self, target: str) -> None:
        if target == self._target or not self._instance:
            return
        path, config = instance_config(self._instance)
        if not config.has_section("General"):
            config.add_section("General")
        config.set("General", "launchTarget", target)
        write_ini(path, config)
        self._target = target
        self.changed.emit()

    target = Property(str, _get_target, _set_target, notify=changed)

    gamePath = Property(str, lambda self: self._game_path, notify=changed)
    edition = Property(str, lambda self: self._edition, notify=changed)

    @Slot(result=str)
    def run(self) -> str:
        """Starts the picked executable through Steam. Returns a user-facing
        error, or "" on success."""
        target = next((target for target in self._targets if target["id"] == self._target), None)
        if target is None:
            return i18n("Nothing to run. Create an instance first.")
        root = steam.steam_root_for(self._game_path)
        if root is None or self._edition not in steam.STEAM_APP_IDS:
            return i18n("This game was not installed through Steam.")
        # The tool is installed and selected for Skyrim during onboarding.
        if not (tool_dir(root) / TOOL_SCRIPT).exists():
            return i18n("Atmora's compatibility tool is not installed. Create the instance again to install it.")
        if steam.compat_tool(root, steam.STEAM_APP_IDS[self._edition]) != TOOL_NAME:
            return i18n("Skyrim is not set to use Atmora's compatibility tool. In Steam, open Skyrim's Properties, then Compatibility, and select Atmora.")
        self._run_started = time.time()
        # Mounted before Steam starts the program, so it sees the mods. That
        # can take seconds for large mod lists, so it runs on a thread.
        self._set_state("mounting", target["name"])

        def mounted(result: tuple[str, str] | None, error: str) -> None:
            if self._state != "mounting":
                # Unlocked meanwhile: run nothing.
                unmount_instance()
                return
            result, notice = result or ("", "")
            if notice:
                self.notice.emit(notice)
            exe = target["exe"]
            if not (result or error) and target.get("custom") and Path(exe).is_absolute() and not Path(exe).is_file():
                error = i18n("%1 does not exist.", exe)
            if not (result or error) and (target.get("tool") or (target.get("custom") and not Path(exe).is_absolute())):
                # A mod's program: its path as mounted, which takes the case
                # of the game's folders.
                mounted_exe = resolve(Path(self._game_path), exe)
                exe = mounted_exe.relative_to(self._game_path).as_posix() if mounted_exe else ""
                error = "" if exe else i18n("%1 is not in the mounted mods. Enable the mod that contains it.", target["name"])
            error = result or error or start_through_steam(
                root, self._edition, exe, target.get("workingDirectory", ""), split_arguments(target.get("arguments", ""))
            )
            if error:
                unmount_instance()
                self._set_state("idle")
                self.runFailed.emit(error)
                return
            self._waited = 0
            self._set_state("starting")

        self._background.run(mount_instance, mounted)
        return ""

    # The instance's custom executables: [{ title, binary, arguments,
    # workingDirectory }]; binary is relative to the game folder or absolute.
    executables = Property("QVariantList", lambda self: self._executables, notify=changed)

    @Slot(int, str, str, str, str, result=str)
    def saveExecutable(self, index: int, title: str, binary: str, arguments: str, working_directory: str) -> str:
        """Adds (index -1) or changes a custom executable; returns a
        user-facing error, or ""."""
        binary = binary.strip()
        if not binary:
            return i18n("Choose the program to run.")
        if not self._instance:
            return i18n("Create an instance first.")
        executable = {"title": title.strip(), "binary": binary, "arguments": arguments.strip(), "workingDirectory": working_directory.strip()}
        path, config = instance_config(self._instance)
        executables = read_executables(config)
        if 0 <= index < len(executables):
            executables[index] = executable
        else:
            executables.append(executable)
        write_executables(config, executables)
        write_ini(path, config)
        self.refreshTargets()
        return ""

    @Slot(int)
    def removeExecutable(self, index: int) -> None:
        path, config = instance_config(self._instance)
        executables = read_executables(config)
        if 0 <= index < len(executables):
            del executables[index]
            write_executables(config, executables)
            write_ini(path, config)
            self.refreshTargets()

    @Slot(result=str)
    def chooseExecutable(self) -> str:
        """Asks for a program; one inside the game, a mod or the overwrite
        folder is returned as its mounted path relative to the game folder,
        any other as an absolute path. "" if cancelled."""
        from PySide6.QtWidgets import QFileDialog

        instance = InstanceInfo(self._instance)
        start = str(instance.mods or instance.game)
        chosen, _ = QFileDialog.getOpenFileName(None, i18n("Choose a Program"), start, i18n("Programs (*.exe *.bat *.cmd *.jar)") + ";;" + i18n("All files (*)"))
        if not chosen:
            return ""
        return game_relative(instance, Path(chosen)) or chosen

    @Slot(result=str)
    def chooseFolder(self) -> str:
        from PySide6.QtWidgets import QFileDialog

        return QFileDialog.getExistingDirectory(None, i18n("Choose the Working Folder"), self._game_path)

    @Slot(str, result="QVariantList")
    def protons(self, game_path: str) -> list:
        """Proton versions installed for the game's Steam:
        [{ name, path, recommended }], recommended first."""
        root = steam.steam_root_for(game_path) if game_path else None
        if root is None:
            return []
        protons = [
            {
                "name": i18n("%1 (%2)", proton["name"], proton["version"]) if proton["version"] else proton["name"],
                "path": proton["path"],
                "recommended": proton["version"].startswith(RECOMMENDED_PROTON),
            }
            for proton in steam.installed_protons(root, exclude=TOOL_NAME)
        ]
        return sorted(protons, key=lambda proton: not proton["recommended"])

    @Slot(str, str, result=bool)
    def prefixExists(self, game_path: str, edition: str) -> bool:
        return edition in steam.STEAM_APP_IDS and steam.prefix_exists(game_path, steam.STEAM_APP_IDS[edition])

    @Slot(str, result=bool)
    def steamRunning(self, game_path: str) -> bool:
        root = steam.steam_root_for(game_path) if game_path else None
        return root is not None and steam.steam_is_running(root)

    @Slot(result=bool)
    def playNow(self) -> bool:
        """Starts the game in Steam (opening Atmora there); False if that is
        not possible, e.g. because Steam is not running."""
        game = current_steam_game()
        return game is not None and play_in_steam(*game)

    @Slot(str, str, result=bool)
    def toolSelected(self, game_path: str, edition: str) -> bool:
        """Whether Atmora's tool is installed and selected for the game."""
        root = steam.steam_root_for(game_path) if game_path else None
        return (
            root is not None
            and edition in steam.STEAM_APP_IDS
            and (tool_dir(root) / TOOL_SCRIPT).exists()
            and steam.compat_tool(root, steam.STEAM_APP_IDS[edition]) == TOOL_NAME
        )

    @Slot(str, str, result=str)
    def createPrefix(self, game_path: str, edition: str) -> str:
        """Starts the game's launcher once through Atmora's tool, so the
        selected Proton creates the game's prefix. Returns a user-facing
        error, or "" on success."""
        if not self.toolSelected(game_path, edition):
            return i18n("Set up Steam first.")
        exe = next((exe for target_id, exe in TARGETS[edition] if target_id != "skse" and contains_file(Path(game_path), exe)), None)
        if exe is None:
            return i18n("The game's launcher was not found.")
        return start_through_steam(steam.steam_root_for(game_path), edition, exe)

    @Slot(str, str, str, result=str)
    def setUpSteam(self, game_path: str, edition: str, proton_path: str) -> str:
        """Installs Atmora's compatibility tool for the given Proton and makes
        Steam use it for the game. Called by onboarding. Returns a
        user-facing error, or "" on success."""
        root = steam.steam_root_for(game_path) if game_path else None
        if root is None or edition not in steam.STEAM_APP_IDS:
            return i18n("This game was not installed through Steam.")
        proton, runtime, error = resolve_proton(root, proton_path)
        if error:
            return error
        app_id = steam.STEAM_APP_IDS[edition]
        try:
            # The script can be updated while Steam runs; it is read at launch.
            install_tool(root, proton, runtime)
            if steam.compat_tool(root, app_id) != TOOL_NAME:
                if steam.steam_is_running(root):
                    return i18n("Close Steam once so Atmora can make Skyrim use its compatibility tool, then try again.")
                steam.set_compat_tool(root, app_id, TOOL_NAME)
        except steam.VdfError as error:
            return i18n("Could not read Steam's settings: %1", str(error))
        except OSError as error:
            return i18n("Could not change Steam's settings: %1", error.strerror or str(error))
        return ""
