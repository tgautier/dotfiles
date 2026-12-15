#!/usr/bin/env bash
set -euo pipefail

# Build the setup-acceptance image that tests/run-linux-acceptance.sh and
# tests/run-zsh-linux.sh run. The image carries the Python that
# config/mise/config.toml pins, downloaded from the URL config/mise/mise.lock
# records for linux-x64 and checked against its SHA-256. The lock records no
# other Linux platform, so the image is built for linux/amd64; callers run it
# with the same --platform.
#
# Usage: build-setup-acceptance-image.sh IMAGE_NAME
# JUST names the just binary that runs this repository's `_python` recipe,
# which reads the lock with the pinned interpreter; the recipes set it.

if [[ $# -ne 1 || -z "$1" ]]; then
    echo "usage: build-setup-acceptance-image.sh IMAGE_NAME" >&2
    exit 64
fi
image_name=$1
script_dir="$(cd "$(dirname "$0")" && pwd)"
public_dir="$(cd "$script_dir/.." && pwd)"
just_bin="${JUST:?JUST must name the just binary; run this through a just recipe}"

# Prints the archive URL, then its SHA-256, for the pinned Python on linux-x64.
if ! locked=$("$just_bin" --justfile "$public_dir/Justfile" _python -I -c '
import re
import sys
import tomllib
from pathlib import Path

config, lock = (Path(argument) for argument in sys.argv[1:])
pin = tomllib.loads(config.read_text(encoding="utf-8"))["tools"]["python"]
entries = tomllib.loads(lock.read_text(encoding="utf-8"))["tools"]["python"]
matches = [entry for entry in entries if entry.get("version") == pin]
if len(matches) != 1:
    sys.exit(f"{lock} holds {len(matches)} entries for the pinned Python {pin}")
platform = matches[0].get("platforms.linux-x64") or {}
url = platform.get("url", "")
checksum = platform.get("checksum", "")
prefix = "https://github.com/astral-sh/python-build-standalone/releases/download/"
if not url.startswith(prefix) or re.fullmatch(r"sha256:[0-9a-f]{64}", checksum) is None:
    sys.exit(f"{lock} has no linux-x64 download with a SHA-256 for Python {pin}")
print(url)
print(checksum.removeprefix("sha256:"))
' "$public_dir/config/mise/config.toml" "$public_dir/config/mise/mise.lock"); then
    echo "build-setup-acceptance-image: cannot read the pinned Python from config/mise/mise.lock" >&2
    exit 1
fi
if ! { read -r python_url && read -r python_sha256; } <<<"$locked"; then
    echo "build-setup-acceptance-image: expected a URL and a SHA-256, got: $locked" >&2
    exit 1
fi

docker build \
    --platform linux/amd64 \
    --build-arg "PYTHON_URL=$python_url" \
    --build-arg "PYTHON_SHA256=$python_sha256" \
    --file "$script_dir/setup-acceptance.Dockerfile" \
    --tag "$image_name" \
    --quiet \
    "$script_dir" >/dev/null
