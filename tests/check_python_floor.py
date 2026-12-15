#!/usr/bin/env python3
"""Fail when Ruff's or ty's target Python differs from the pinned Python.

Usage: check_python_floor.py MISE_CONFIG RUFF_CONFIG TY_CONFIG

The recipes run the interpreter that MISE_CONFIG pins under [tools], so
Ruff's target-version and ty's environment.python-version must name that
pin's major and minor version. Exits 0 when they do and 1 otherwise, with
one line per problem on stderr.
"""

import re
import sys
import tomllib
from pathlib import Path

USAGE = "usage: check_python_floor.py MISE_CONFIG RUFF_CONFIG TY_CONFIG"
VERSION = re.compile(r"([0-9]+)\.([0-9]+)(?:\.[0-9]+)?")


class FloorError(Exception):
    """A configuration file cannot be read or does not hold a version."""


def read_toml(path: Path) -> dict[str, object]:
    """Parse one TOML file, reporting any failure as a FloorError."""

    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise FloorError(f"cannot read {path}: {exc}") from exc


def table(document: dict[str, object], name: str, path: Path) -> dict[str, object]:
    """Return a TOML table, or fail when the key is absent or not a table."""

    value = document.get(name)
    if not isinstance(value, dict):
        raise FloorError(f"{path} has no [{name}] table")
    return value


def text(mapping: dict[str, object], key: str, path: Path) -> str:
    """Return a string value, or fail when the key is absent or not a string."""

    value = mapping.get(key)
    if not isinstance(value, str):
        raise FloorError(f"{path} sets no string {key}")
    return value


def pinned_minor(mise_config: Path) -> tuple[int, int]:
    """Return the major and minor version of the pinned Python."""

    tools = table(read_toml(mise_config), "tools", mise_config)
    version = text(tools, "python", mise_config)
    match = VERSION.fullmatch(version)
    if match is None:
        raise FloorError(
            f"{mise_config} pins Python {version!r}, not an exact version such as 3.15.3"
        )
    return int(match.group(1)), int(match.group(2))


def check(mise_config: Path, ruff_config: Path, ty_config: Path) -> list[str]:
    """Return one message per configuration that differs from the pin."""

    major, minor = pinned_minor(mise_config)
    problems = []
    ruff_target = text(read_toml(ruff_config), "target-version", ruff_config)
    if ruff_target != f"py{major}{minor}":
        problems.append(
            f"{ruff_config}: target-version is {ruff_target!r}; "
            f"the pinned Python is {major}.{minor}, so set 'py{major}{minor}'"
        )
    environment = table(read_toml(ty_config), "environment", ty_config)
    ty_version = text(environment, "python-version", ty_config)
    if ty_version != f"{major}.{minor}":
        problems.append(
            f"{ty_config}: python-version is {ty_version!r}; "
            f"the pinned Python is {major}.{minor}, so set '{major}.{minor}'"
        )
    return problems


def main(arguments: list[str]) -> int:
    """Check the three files named on the command line."""

    if len(arguments) != 3:
        print(USAGE, file=sys.stderr)
        return 2
    mise_config, ruff_config, ty_config = (Path(argument) for argument in arguments)
    try:
        problems = check(mise_config, ruff_config, ty_config)
    except FloorError as exc:
        print(f"check_python_floor: {exc}", file=sys.stderr)
        return 1
    for problem in problems:
        print(f"check_python_floor: {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
