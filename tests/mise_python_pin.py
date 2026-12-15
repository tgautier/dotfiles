#!/usr/bin/env python3
"""Read the Python that config/mise/config.toml pins and its locked download.

The setup acceptance image installs that Python from the linux-x64 URL and
SHA-256 in config/mise/mise.lock, and the acceptance harness refuses any other
interpreter. Both use this module, so a pin means the same thing to both: an
exact version such as 3.15.3, or a prefix such as 3.15 that matches 3.15.x but
not 3.150.

Usage: mise_python_pin.py CONFIG LOCK
Prints the locked version, the download URL, then its SHA-256, one per line.
"""

from __future__ import annotations

import re
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

DOWNLOAD_PREFIX = (
    "https://github.com/astral-sh/python-build-standalone/releases/download/"
)
# The URL is printed on its own line, so it must be printable ASCII with no
# space or line break that could shift the checksum line after it.
CHECKSUM = re.compile(r"sha256:([0-9a-f]{64})")


class PinError(ValueError):
    """The config or lock does not name one usable pinned Python."""


@dataclass(frozen=True)
class LockedDownload:
    """The locked linux-x64 archive of the pinned Python."""

    version: str
    url: str
    sha256: str


def pin_matches(pin: str, version: str) -> bool:
    """Return whether VERSION satisfies the mise pin PIN.

    A full major.minor.patch pin names one release exactly. A shorter pin
    such as 3.15 is a prefix of whole components, so it matches 3.15.3 but
    not 3.150.1.
    """

    if version == pin:
        return True
    return pin.count(".") < 2 and version.startswith(f"{pin}.")


def read_pin(config_text: str) -> str:
    """Return the Python version string from a mise config document."""

    try:
        pin = tomllib.loads(config_text)["tools"]["python"]
    except (KeyError, TypeError, tomllib.TOMLDecodeError) as exc:
        raise PinError(f"the config pins no Python: {exc}") from exc
    if not isinstance(pin, str) or not pin:
        raise PinError(f"the config pins Python as {pin!r}, not a version")
    return pin


def locked_download(config_text: str, lock_text: str) -> LockedDownload:
    """Return the one lock entry that satisfies the pin, with its download."""

    pin = read_pin(config_text)
    try:
        entries = tomllib.loads(lock_text)["tools"]["python"]
    except (KeyError, TypeError, tomllib.TOMLDecodeError) as exc:
        raise PinError(f"the lock records no Python: {exc}") from exc
    if not isinstance(entries, list):
        raise PinError("the lock's Python entry is not a list")
    matches = [
        entry
        for entry in entries
        if isinstance(entry, dict)
        and isinstance(entry.get("version"), str)
        and pin_matches(pin, entry["version"])
    ]
    if len(matches) != 1:
        raise PinError(
            f"the lock holds {len(matches)} entries for the pinned Python {pin}"
        )
    entry = matches[0]
    platform = entry.get("platforms.linux-x64")
    if not isinstance(platform, dict):
        raise PinError(
            f"the lock has no linux-x64 download for Python {entry['version']}"
        )
    url = platform.get("url")
    checksum = CHECKSUM.fullmatch(str(platform.get("checksum", "")))
    if (
        not isinstance(url, str)
        or not url.startswith(DOWNLOAD_PREFIX)
        or re.fullmatch(r"[!-~]+", url) is None
        or checksum is None
    ):
        raise PinError(
            f"the lock has no linux-x64 download with a SHA-256 for Python {entry['version']}"
        )
    return LockedDownload(version=entry["version"], url=url, sha256=checksum.group(1))


def main(arguments: list[str]) -> int:
    """Print the locked download for the pin in CONFIG and LOCK."""

    if len(arguments) != 2:
        print("usage: mise_python_pin.py CONFIG LOCK", file=sys.stderr)
        return 64
    config, lock = (Path(argument) for argument in arguments)
    try:
        download = locked_download(
            config.read_text(encoding="utf-8"), lock.read_text(encoding="utf-8")
        )
    except (OSError, PinError) as exc:
        print(f"mise_python_pin: {exc}", file=sys.stderr)
        return 1
    print(download.version)
    print(download.url)
    print(download.sha256)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
