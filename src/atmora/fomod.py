"""FOMOD installers: reads fomod/ModuleConfig.xml and works out which files
to install from the choices made in its install steps.

Follows the FOMOD ModuleConfig schema as Mod Organizer 2 and Vortex implement
it: install steps made of groups of plugins (options), flags set by the chosen
plugins, steps and plugin types that depend on flags, files and the game
version, and conditional file installs evaluated once all choices are made.

Paths in the result use "/" and are relative to the installer's folder (the
one holding fomod/) and to the mod's Data folder.
"""

import codecs
import re
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass, field

from atmora.i18n import i18n

# Plugin types.
REQUIRED = "Required"
RECOMMENDED = "Recommended"
OPTIONAL = "Optional"
NOT_USABLE = "NotUsable"
COULD_BE_USABLE = "CouldBeUsable"

# Group types.
SELECT_AT_LEAST_ONE = "SelectAtLeastOne"
SELECT_AT_MOST_ONE = "SelectAtMostOne"
SELECT_EXACTLY_ONE = "SelectExactlyOne"
SELECT_ALL = "SelectAll"
SELECT_ANY = "SelectAny"

# File states for file dependencies.
ACTIVE = "Active"
INACTIVE = "Inactive"
MISSING = "Missing"


class FomodError(Exception):
    pass


@dataclass
class Context:
    """What conditions are checked against besides flags."""

    # The state (ACTIVE, INACTIVE or MISSING) of a file in the game's Data
    # folder, given its path relative to Data.
    file_state: Callable[[str], str] = lambda path: MISSING
    # The game executable's version, e.g. "1.6.1170", or "" if unknown.
    game_version: str = ""


@dataclass
class Condition:
    operator: str = "And"
    flags: list[tuple[str, str]] = field(default_factory=list)
    files: list[tuple[str, str]] = field(default_factory=list)
    game_versions: list[str] = field(default_factory=list)
    children: list["Condition"] = field(default_factory=list)

    def holds(self, flags: dict[str, str], context: Context) -> bool:
        results = [flags.get(name, "") == value for name, value in self.flags]
        results += [context.file_state(path) == state for path, state in self.files]
        results += [version_at_least(context.game_version, version) for version in self.game_versions]
        results += [child.holds(flags, context) for child in self.children]
        if not results:
            return True
        return any(results) if self.operator == "Or" else all(results)


@dataclass
class InstallFile:
    source: str
    destination: str
    is_folder: bool
    priority: int = 0
    always_install: bool = False
    install_if_usable: bool = False


@dataclass
class Plugin:
    name: str
    description: str
    image: str
    files: list[InstallFile]
    flags: list[tuple[str, str]]
    default_type: str
    patterns: list[tuple[Condition, str]]

    def type(self, flags: dict[str, str], context: Context) -> str:
        for condition, plugin_type in self.patterns:
            if condition.holds(flags, context):
                return plugin_type
        return self.default_type


@dataclass
class Group:
    name: str
    type: str
    plugins: list[Plugin]


@dataclass
class Step:
    name: str
    visible: Condition | None
    groups: list[Group]


@dataclass
class ModuleConfig:
    name: str
    image: str
    required_files: list[InstallFile]
    steps: list[Step]
    conditional_files: list[tuple[Condition, list[InstallFile]]]


def version_at_least(version: str, required: str) -> bool:
    """Whether version >= required, comparing numeric components; an unknown
    version passes, since the installer cannot check it."""
    if not version:
        return True

    def parts(text: str) -> list[int]:
        return [int(part) for part in re.findall(r"\d+", text)]

    have, need = parts(version), parts(required)
    length = max(len(have), len(need))
    return have + [0] * (length - len(have)) >= need + [0] * (length - len(need))


def clean_path(path: str) -> str:
    """A path from the XML with "/" separators, no leading "/" or "./", and
    without ".." components, which could point outside the mod."""
    parts = [part for part in path.replace("\\", "/").split("/") if part not in ("", ".")]
    if ".." in parts:
        raise FomodError(i18n("The installer refers to the invalid path %1.", path))
    return "/".join(parts)


def decode_xml(data: bytes) -> str:
    """Installers are saved as UTF-8 or UTF-16, sometimes with an encoding
    declaration that does not match, so decode by the byte order mark or
    content and drop the declaration."""
    if data.startswith(codecs.BOM_UTF8):
        text = data.decode("utf-8-sig", "replace")
    elif data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        text = data.decode("utf-16", "replace")
    elif data[1:2] == b"\0":
        text = data.decode("utf-16-le", "replace")
    elif data[:1] == b"\0":
        text = data.decode("utf-16-be", "replace")
    else:
        text = data.decode("utf-8", "replace")
    return re.sub(r"^\s*<\?xml[^>]*\?>", "", text)


def ordered(items: list, element: ET.Element | None, name: Callable) -> list:
    """items in the element's order: "Explicit" keeps the document order;
    "Ascending" (the schema's default) and "Descending" sort by name."""
    order = element.get("order", "Ascending") if element is not None else "Ascending"
    if order == "Explicit":
        return items
    return sorted(items, key=lambda item: name(item).lower(), reverse=order == "Descending")


def parse_condition(element: ET.Element) -> Condition:
    condition = Condition(operator=element.get("operator", "And"))
    for child in element:
        if child.tag == "flagDependency":
            condition.flags.append((child.get("flag", ""), child.get("value", "")))
        elif child.tag == "fileDependency":
            condition.files.append((clean_path(child.get("file", "")), child.get("state", ACTIVE)))
        elif child.tag == "gameDependency":
            condition.game_versions.append(child.get("version", ""))
        elif child.tag == "dependencies":
            condition.children.append(parse_condition(child))
        # fommDependency, foseDependency and similar check the installer
        # program itself, which is never what limits Atmora.
    return condition


def parse_files(element: ET.Element | None) -> list[InstallFile]:
    if element is None:
        return []
    files = []
    for child in element:
        if child.tag not in ("file", "folder"):
            continue
        source = clean_path(child.get("source", ""))
        destination = child.get("destination")
        destination = source if destination is None else clean_path(destination)
        if child.tag == "file" and (not destination or child.get("destination", "").endswith(("/", "\\"))):
            destination = "/".join(filter(None, (destination, source.rsplit("/", 1)[-1])))
        try:
            priority = int(child.get("priority", "0"))
        except ValueError:
            priority = 0
        files.append(InstallFile(
            source=source,
            destination=destination,
            is_folder=child.tag == "folder",
            priority=priority,
            always_install=child.get("alwaysInstall", "false") == "true",
            install_if_usable=child.get("installIfUsable", "false") == "true",
        ))
    return files


def parse_plugin(element: ET.Element) -> Plugin:
    image = element.find("image")
    flags = [(flag.get("name", ""), (flag.text or "").strip()) for flag in element.iterfind("conditionFlags/flag")]
    descriptor = element.find("typeDescriptor")
    default_type, patterns = OPTIONAL, []
    if descriptor is not None:
        if (simple := descriptor.find("type")) is not None:
            default_type = simple.get("name", OPTIONAL)
        elif (dependent := descriptor.find("dependencyType")) is not None:
            if (default := dependent.find("defaultType")) is not None:
                default_type = default.get("name", OPTIONAL)
            for pattern in dependent.iterfind("patterns/pattern"):
                dependencies, pattern_type = pattern.find("dependencies"), pattern.find("type")
                if dependencies is not None and pattern_type is not None:
                    patterns.append((parse_condition(dependencies), pattern_type.get("name", OPTIONAL)))
    return Plugin(
        name=element.get("name", ""),
        description=(element.findtext("description") or "").strip(),
        image=clean_path(image.get("path", "")) if image is not None else "",
        files=parse_files(element.find("files")),
        flags=flags,
        default_type=default_type,
        patterns=patterns,
    )


def parse_module_config(data: bytes) -> ModuleConfig:
    try:
        root = ET.fromstring(decode_xml(data))
    except ET.ParseError as error:
        raise FomodError(i18n("The installer's ModuleConfig.xml cannot be read: %1", str(error))) from error
    # Some installers put the elements in the schema's namespace.
    for element in root.iter():
        element.tag = element.tag.rsplit("}", 1)[-1]

    steps = []
    install_steps = root.find("installSteps")
    for step in install_steps.iterfind("installStep") if install_steps is not None else []:
        groups_element = step.find("optionalFileGroups")
        groups = []
        for group in groups_element.iterfind("group") if groups_element is not None else []:
            plugins_element = group.find("plugins")
            plugins = [parse_plugin(plugin) for plugin in plugins_element.iterfind("plugin")] if plugins_element is not None else []
            groups.append(Group(group.get("name", ""), group.get("type", SELECT_ANY), ordered(plugins, plugins_element, lambda plugin: plugin.name)))
        visible = step.find("visible")
        steps.append(Step(step.get("name", ""), parse_condition(visible) if visible is not None else None, ordered(groups, groups_element, lambda group: group.name)))

    conditional = []
    for pattern in root.iterfind("conditionalFileInstalls/patterns/pattern"):
        dependencies = pattern.find("dependencies")
        conditional.append((parse_condition(dependencies) if dependencies is not None else Condition(), parse_files(pattern.find("files"))))

    image = root.find("moduleImage")
    return ModuleConfig(
        name=(root.findtext("moduleName") or "").strip(),
        image=clean_path(image.get("path", "")) if image is not None else "",
        required_files=parse_files(root.find("requiredInstallFiles")),
        steps=ordered(steps, install_steps, lambda step: step.name),
        conditional_files=conditional,
    )


class Wizard:
    """The user's way through an installer's steps.

    Selections are kept per step, so going back and forward again keeps
    them; flags come from the selections on the steps visited so far.
    """

    def __init__(self, config: ModuleConfig, context: Context):
        self.config = config
        self.context = context
        # Indices of the visited steps, the last one being the current step.
        self.history: list[int] = []
        # Selected plugin indices per (step, group).
        self.selections: dict[tuple[int, int], set[int]] = {}
        first = self._next_visible(-1)
        if first is not None:
            self._enter(first)

    @property
    def current(self) -> int | None:
        return self.history[-1] if self.history else None

    def flags(self, before: int | None = None) -> dict[str, str]:
        """Flags set on the visited steps, or only on those visited before
        the step with index before."""
        steps = self.history[: self.history.index(before)] if before in self.history else self.history
        flags: dict[str, str] = {}
        for step_index in steps:
            for group_index, group in enumerate(self.config.steps[step_index].groups):
                for plugin_index in sorted(self.selections.get((step_index, group_index), ())):
                    flags.update(group.plugins[plugin_index].flags)
        return flags

    def _next_visible(self, after: int) -> int | None:
        flags = self.flags()
        for index in range(after + 1, len(self.config.steps)):
            visible = self.config.steps[index].visible
            if visible is None or visible.holds(flags, self.context):
                return index
        return None

    def plugin_types(self, step_index: int, group_index: int) -> list[str]:
        # Types in a step depend on the flags set before it.
        flags = self.flags(before=step_index)
        return [plugin.type(flags, self.context) for plugin in self.config.steps[step_index].groups[group_index].plugins]

    def _enter(self, step_index: int) -> None:
        self.history.append(step_index)
        for group_index, group in enumerate(self.config.steps[step_index].groups):
            key = (step_index, group_index)
            types = self.plugin_types(step_index, group_index)
            if key not in self.selections:
                selected = {index for index, plugin_type in enumerate(types) if plugin_type in (REQUIRED, RECOMMENDED)}
                if group.type == SELECT_ALL:
                    selected = set(range(len(group.plugins)))
                elif group.type in (SELECT_EXACTLY_ONE, SELECT_AT_MOST_ONE) and len(selected) > 1:
                    selected = {min(selected)}
                if group.type in (SELECT_EXACTLY_ONE, SELECT_AT_LEAST_ONE) and not selected:
                    usable = [index for index, plugin_type in enumerate(types) if plugin_type != NOT_USABLE]
                    selected = set(usable[:1])
                self.selections[key] = selected
            # Types may have changed since the step was last shown.
            self.selections[key] -= {index for index, plugin_type in enumerate(types) if plugin_type == NOT_USABLE}
            self.selections[key] |= {index for index, plugin_type in enumerate(types) if plugin_type == REQUIRED}

    def is_enabled(self, group_index: int, plugin_index: int) -> bool:
        """Whether the user can change the plugin's selection."""
        group = self.config.steps[self.current].groups[group_index]
        plugin_type = self.plugin_types(self.current, group_index)[plugin_index]
        return group.type != SELECT_ALL and plugin_type not in (REQUIRED, NOT_USABLE)

    def select(self, group_index: int, plugin_index: int, selected: bool) -> None:
        if self.current is None or not self.is_enabled(group_index, plugin_index):
            return
        group = self.config.steps[self.current].groups[group_index]
        chosen = self.selections[(self.current, group_index)]
        if not selected:
            if group.type != SELECT_EXACTLY_ONE:
                chosen.discard(plugin_index)
            return
        if group.type in (SELECT_EXACTLY_ONE, SELECT_AT_MOST_ONE):
            chosen.clear()
        chosen.add(plugin_index)

    def is_valid(self) -> bool:
        """Whether every group on the current step has an allowed selection."""
        if self.current is None:
            return True
        for group_index, group in enumerate(self.config.steps[self.current].groups):
            count = len(self.selections[(self.current, group_index)])
            if group.type == SELECT_EXACTLY_ONE and count != 1 and group.plugins:
                return False
            if group.type == SELECT_AT_LEAST_ONE and count < 1 and group.plugins:
                return False
        return True

    def is_last(self) -> bool:
        return self.current is None or self._next_visible(self.current) is None

    def next(self) -> bool:
        """Moves to the next visible step; False if there is none."""
        if self.current is None or not self.is_valid():
            return False
        following = self._next_visible(self.current)
        if following is None:
            return False
        self._enter(following)
        return True

    def back(self) -> bool:
        if len(self.history) < 2:
            return False
        self.history.pop()
        return True

    def files(self) -> list[InstallFile]:
        """The files to install, lowest priority first; later entries
        overwrite earlier ones."""
        files = list(self.config.required_files)
        for step_index in self.history:
            for group_index, group in enumerate(self.config.steps[step_index].groups):
                chosen = self.selections.get((step_index, group_index), set())
                types = self.plugin_types(step_index, group_index)
                for plugin_index, plugin in enumerate(group.plugins):
                    for install_file in plugin.files:
                        if (
                            plugin_index in chosen
                            or install_file.always_install
                            or (install_file.install_if_usable and types[plugin_index] != NOT_USABLE)
                        ):
                            files.append(install_file)
        flags = self.flags()
        for condition, conditional_files in self.config.conditional_files:
            if condition.holds(flags, self.context):
                files += conditional_files
        # sorted() is stable, so equal priorities keep the document order.
        return sorted(files, key=lambda install_file: install_file.priority)
