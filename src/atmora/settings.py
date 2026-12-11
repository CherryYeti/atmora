"""INI file helpers matching KConfig's format ("Key=value", true/false)."""

import configparser
from pathlib import Path


def read_ini(path: Path) -> configparser.ConfigParser:
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str  # keep key case
    parser.read(path, encoding="utf-8")
    return parser


def write_ini(path: Path, parser: configparser.ConfigParser) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as file:
        parser.write(file, space_around_delimiters=False)


def to_ini(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)
