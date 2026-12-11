"""Steam integration: Steam's text VDF files, installed Proton versions, the
Steam Linux Runtime, and which compatibility tool each game uses (the
CompatToolMapping in config/config.vdf).

Steam keeps config.vdf in memory and rewrites it on exit, so it can only be
changed while Steam is closed.
"""

import os
import re
from pathlib import Path

from atmora.instancemanager import steam_libraries, steam_roots

STEAM_APP_IDS = {"SkyrimSE": 489830, "Skyrim": 72850, "SkyrimVR": 611670}

# A VDF node is a list of (key, value) pairs, where value is a string or a
# nested node. Lists keep Steam's key order and allow duplicate keys. Strings
# are kept exactly as written in the file (Steam writes some values with raw
# newlines), so files round-trip byte for byte.
Node = list[tuple[str, "str | Node"]]

_TOKEN = re.compile(r'\s*(?:"((?:[^"\\]|\\.)*)"|([{}])|//[^\n]*)', re.S)


class VdfError(Exception):
    pass


def escape(text: str) -> str:
    """Escapes a plain string for use as a VDF value."""
    return text.replace("\\", "\\\\").replace('"', '\\"')


def parse_vdf(text: str) -> Node:
    tokens = []
    position = 0
    while position < len(text):
        match = _TOKEN.match(text, position)
        if not match or match.end() == position:
            if text[position:].strip():
                raise VdfError(f"unexpected text at offset {position}")
            break
        position = match.end()
        if match.group(1) is not None:
            tokens.append(("string", match.group(1)))
        elif match.group(2):
            tokens.append((match.group(2), match.group(2)))

    def parse_node(index: int, nested: bool) -> tuple[Node, int]:
        node: Node = []
        while index < len(tokens):
            kind, value = tokens[index]
            if kind == "}":
                if not nested:
                    raise VdfError("unbalanced '}'")
                return node, index + 1
            if kind != "string" or index + 1 >= len(tokens):
                raise VdfError("expected a key")
            next_kind, next_value = tokens[index + 1]
            if next_kind == "string":
                node.append((value, next_value))
                index += 2
            elif next_kind == "{":
                child, index = parse_node(index + 2, True)
                node.append((value, child))
            else:
                raise VdfError("expected a value")
        if nested:
            raise VdfError("missing '}'")
        return node, index

    return parse_node(0, False)[0]


def dump_vdf(node: Node, depth: int = 0) -> str:
    indent = "\t" * depth
    lines = []
    for key, value in node:
        if isinstance(value, list):
            lines.append(f'{indent}"{key}"\n{indent}{{\n{dump_vdf(value, depth + 1)}{indent}}}\n')
        else:
            lines.append(f'{indent}"{key}"\t\t"{value}"\n')
    return "".join(lines)


def child(node: Node, key: str, create: bool = False) -> Node | None:
    """The nested node under key (case-insensitive, like Steam)."""
    for name, value in node:
        if name.lower() == key.lower() and isinstance(value, list):
            return value
    if not create:
        return None
    new: Node = []
    node.append((key, new))
    return new


def get_value(node: Node, key: str) -> str | None:
    for name, value in node:
        if name.lower() == key.lower() and isinstance(value, str):
            return value
    return None


def set_value(node: Node, key: str, value: str) -> None:
    for index, (name, old) in enumerate(node):
        if name.lower() == key.lower() and isinstance(old, str):
            node[index] = (name, value)
            return
    node.append((key, value))


def steam_root_for(game_path: str) -> Path | None:
    """The Steam install whose libraries contain game_path."""
    game = Path(game_path).resolve()
    for root in steam_roots():
        for library in steam_libraries(root):
            try:
                game.relative_to((library / "steamapps/common").resolve())
            except (ValueError, OSError):
                continue
            return root.resolve()
    return None


FLATPAK_STEAM_DIR = Path.home() / ".var/app/com.valvesoftware.Steam"


def steam_home(root: Path) -> Path:
    """The home folder a Steam install runs with: Flatpak Steam uses its own
    ~/.var/app/com.valvesoftware.Steam."""
    return FLATPAK_STEAM_DIR if root.resolve().is_relative_to(FLATPAK_STEAM_DIR.resolve()) else Path.home()


def steam_is_running(root: Path) -> bool:
    """Whether this Steam install is running.

    Steam reads commands from the FIFO ~/.steam/steam.pipe (in its home) while
    it runs. Opening a FIFO for writing without blocking fails with ENXIO
    when nobody has it open for reading, so no process list is needed.
    """
    try:
        descriptor = os.open(steam_home(root) / ".steam/steam.pipe", os.O_WRONLY | os.O_NONBLOCK)
    except OSError:
        return False
    os.close(descriptor)
    return True


def send_command(root: Path, *arguments: str) -> bool:
    """Passes a command line to the running Steam through its command pipe,
    the way a second `steam <arguments>` would. Returns False if Steam is not
    running."""
    line = " ".join("'" + argument.replace("'", "") + "'" for argument in ("~/.steam/root/ubuntu12_32/steam", *arguments))
    try:
        descriptor = os.open(steam_home(root) / ".steam/steam.pipe", os.O_WRONLY | os.O_NONBLOCK)
    except OSError:
        return False
    try:
        os.write(descriptor, (line + "\n").encode())
    except OSError:
        return False
    finally:
        os.close(descriptor)
    return True


def read_vdf(path: Path) -> Node:
    return parse_vdf(path.read_text(encoding="utf-8"))


def write_vdf(path: Path, node: Node) -> None:
    """Replaces path atomically, keeping a one-time backup of the original
    next to it as <name>.atmora-backup."""
    backup = path.with_name(path.name + ".atmora-backup")
    if path.exists() and not backup.exists():
        backup.write_bytes(path.read_bytes())
    temporary = path.with_name(path.name + ".atmora-tmp")
    temporary.write_text(dump_vdf(node), encoding="utf-8")
    temporary.replace(path)


def library_of(game_path: str) -> Path | None:
    """The Steam library (folder containing steamapps) of a game."""
    game = Path(game_path).resolve()
    for root in steam_roots():
        for library in steam_libraries(root):
            try:
                game.relative_to((library / "steamapps/common").resolve())
            except (ValueError, OSError):
                continue
            return library
    return None


def prefix_exists(game_path: str, app_id: int) -> bool:
    """Whether Proton created the game's prefix, which happens the first
    time the game runs."""
    library = library_of(game_path)
    return library is not None and (library / f"steamapps/compatdata/{app_id}/pfx").is_dir()


def _tool_manifest(directory: Path) -> Node | None:
    try:
        return child(read_vdf(directory / "toolmanifest.vdf"), "manifest")
    except (OSError, VdfError):
        return None


def installed_protons(root: Path, exclude: str = "") -> list[dict]:
    """Proton versions installed for a Steam install: Valve's in each library's
    steamapps/common and custom ones (e.g. GE-Proton) in compatibilitytools.d.

    Each is { name, path, version, commandline, runtimeAppId }, where
    commandline is the tool's command relative to path (e.g.
    "/proton %verb%") and runtimeAppId the Steam Linux Runtime it needs.
    """
    candidates = []
    for library in steam_libraries(root):
        candidates += [(path, path.name) for path in sorted((library / "steamapps/common").glob("*"))]
    for path in sorted((root / "compatibilitytools.d").glob("*")):
        if path.name == exclude:
            continue
        name = path.name
        try:
            tools = child(child(read_vdf(path / "compatibilitytool.vdf"), "compatibilitytools") or [], "compat_tools") or []
            name = next((get_value(tool, "display_name") or key for key, tool in tools if isinstance(tool, list)), name)
        except (OSError, VdfError):
            pass
        candidates.append((path, name))

    protons = []
    seen = set()
    for path, name in candidates:
        manifest = _tool_manifest(path)
        if manifest is None or not (path / "proton").is_file() or path.resolve() in seen:
            continue
        seen.add(path.resolve())
        try:
            version = (path / "version").read_text(encoding="utf-8").split()[-1]
        except (OSError, IndexError):
            version = ""
        protons.append({
            "name": name,
            "path": str(path),
            "version": version,
            "commandline": get_value(manifest, "commandline") or "/proton %verb%",
            "runtimeAppId": get_value(manifest, "require_tool_appid") or "",
        })
    return protons


def runtime_entry_point(root: Path, app_id: str) -> Path | None:
    """The _v2-entry-point of an installed Steam Linux Runtime (e.g. 1628350,
    "sniper"), which Steam wraps Proton in."""
    for library in steam_libraries(root):
        try:
            manifest = child(read_vdf(library / f"steamapps/appmanifest_{app_id}.acf"), "AppState") or []
        except (OSError, VdfError):
            continue
        entry_point = library / "steamapps/common" / (get_value(manifest, "installdir") or "") / "_v2-entry-point"
        if entry_point.is_file():
            return entry_point
    return None


def _mapping_node(config: Node, create: bool = False) -> Node | None:
    node = config
    for key in ("InstallConfigStore", "Software", "Valve", "Steam", "CompatToolMapping"):
        node = child(node, key, create)
        if node is None:
            return None
    return node


def compat_tool(root: Path, app_id: int) -> str:
    """Internal name of the compatibility tool forced for app_id, or ""."""
    try:
        mapping = _mapping_node(read_vdf(root / "config/config.vdf"))
    except (OSError, VdfError):
        return ""
    app = child(mapping, str(app_id)) if mapping is not None else None
    return (get_value(app, "name") if app is not None else None) or ""


def set_compat_tool(root: Path, app_id: int, tool_name: str) -> None:
    """Forces app_id to use tool_name, like Properties > Compatibility."""
    path = root / "config/config.vdf"
    config = read_vdf(path)
    app = child(_mapping_node(config, create=True), str(app_id), create=True)
    set_value(app, "name", escape(tool_name))
    set_value(app, "config", "")
    set_value(app, "priority", "250")
    write_vdf(path, config)
