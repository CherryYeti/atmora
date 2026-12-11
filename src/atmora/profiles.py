"""Profiles: separate mod lists and load orders in one instance, like Mod
Organizer 2's.

A profile is a folder in the instance's profiles directory holding its
modlist.txt and a copy of the game's plugins.txt. The game only reads the
plugins.txt in its Proton prefix, which belongs to the selected profile
(selectedProfile in atmora.ini); switching profiles saves it into the old
profile's folder and puts the new profile's copy in its place.
"""

import shutil
from pathlib import Path

from atmora.i18n import i18n
from atmora.instancemanager import _INVALID_NAME, INSTANCE_CONFIG_FILE, instances_directory
from atmora.settings import read_ini, write_ini

# The game's plugins.txt as kept in a profile, as Mod Organizer 2 names it.
PROFILE_PLUGINS = "plugins.txt"


def list_profiles(profiles_dir: Path | None) -> list[str]:
    try:
        return sorted((entry.name for entry in profiles_dir.iterdir() if entry.is_dir()), key=str.lower) if profiles_dir else []
    except OSError:
        return []


def profile_name_error(profiles_dir: Path, name: str) -> str:
    if not name or _INVALID_NAME.search(name) or name in (".", ".."):
        return i18n("The name contains invalid characters. It must be a valid folder name.")
    if any(existing.lower() == name.lower() for existing in list_profiles(profiles_dir)):
        return i18n("There is already a profile called %1.", name)
    return ""


def save_plugins(plugins_txt: Path | None, profile_dir: Path) -> None:
    """Copies the game's plugins.txt into the profile."""
    if plugins_txt and plugins_txt.is_file():
        shutil.copy2(plugins_txt, profile_dir / PROFILE_PLUGINS)


def load_plugins(plugins_txt: Path | None, profile_dir: Path) -> None:
    """Puts the profile's plugins.txt in the game's place; a profile without
    one (a new, empty profile) gets an empty load order."""
    if plugins_txt is None:
        return
    plugins_txt.parent.mkdir(parents=True, exist_ok=True)
    if (profile_dir / PROFILE_PLUGINS).is_file():
        shutil.copy2(profile_dir / PROFILE_PLUGINS, plugins_txt)
    else:
        plugins_txt.write_text("", encoding="utf-8")


def create_profile(profiles_dir: Path, name: str, copy_from: Path | None) -> None:
    """Creates a profile, empty (every mod disabled) or as a copy of the
    profile copy_from, whose plugins.txt must be saved first. Raises
    OSError."""
    target = profiles_dir / name
    if copy_from is not None:
        shutil.copytree(copy_from, target)
        # Backups belong to the profile they were made of.
        shutil.rmtree(target / "backups", ignore_errors=True)
    else:
        target.mkdir(parents=True)
        (target / "modlist.txt").touch()


def select_profile(instance: str, name: str) -> None:
    path = instances_directory() / instance / INSTANCE_CONFIG_FILE
    config = read_ini(path)
    if not config.has_section("General"):
        config.add_section("General")
    config.set("General", "selectedProfile", name)
    write_ini(path, config)
