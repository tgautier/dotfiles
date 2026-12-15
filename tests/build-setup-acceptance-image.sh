#!/usr/bin/env bash
set -euo pipefail

# Build the setup-acceptance image that tests/run-linux-acceptance.sh and
# tests/run-zsh-linux.sh run. The image carries the Python that
# config/mise/config.toml pins in REV, downloaded from the URL
# config/mise/mise.lock in REV records for linux-x64 and checked against its
# SHA-256. REV is the commit or tree the caller archives into the container,
# so the image's Python is the one that revision pins, whatever the working
# tree holds. The lock records no other Linux platform, so the image is built
# for linux/amd64; callers run it with the same --platform.
#
# Usage: build-setup-acceptance-image.sh IMAGE_NAME REV
# Prints the built image's ID on stdout. Callers run that ID, not the shared
# IMAGE_NAME tag, so a concurrent build of another pin cannot swap the image
# under them; the tag only keeps Docker's build cache warm.
# JUST names the just binary that runs this repository's `_python` recipe,
# which reads the lock with the pinned interpreter. The recipes set it; a
# direct call falls back to the just on PATH.

if [[ $# -ne 2 || -z "$1" || -z "$2" ]]; then
    echo "usage: build-setup-acceptance-image.sh IMAGE_NAME REV" >&2
    exit 64
fi
image_name=$1
rev=$2
script_dir="$(cd "$(dirname "$0")" && pwd)"
public_dir="$(cd "$script_dir/.." && pwd)"
just_bin=${JUST:-}
if [[ -z "$just_bin" ]] && ! just_bin=$(command -v just); then
    echo "build-setup-acceptance-image: just not found; set JUST or put just on PATH" >&2
    exit 1
fi

pins="$(mktemp -d)"
cleanup() {
    rm -rf "${pins:-}"
}
trap cleanup EXIT
for file in config.toml mise.lock; do
    # audit-ok(git-c-without-env-unset-in-hook-context): reads REV's blobs from this repository's object store; a hook's GIT_DIR names this same repository.
    if ! git -C "$public_dir" show "$rev:config/mise/$file" >"$pins/$file"; then
        echo "build-setup-acceptance-image: cannot read config/mise/$file from $rev" >&2
        exit 1
    fi
done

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
' "$pins/config.toml" "$pins/mise.lock"); then
    echo "build-setup-acceptance-image: cannot read the pinned Python from config/mise/mise.lock" >&2
    exit 1
fi
if ! { read -r python_url && read -r python_sha256; } <<<"$locked"; then
    echo "build-setup-acceptance-image: expected a URL and a SHA-256, got: $locked" >&2
    exit 1
fi

if ! image_id=$(docker build \
    --platform linux/amd64 \
    --build-arg "PYTHON_URL=$python_url" \
    --build-arg "PYTHON_SHA256=$python_sha256" \
    --file "$script_dir/setup-acceptance.Dockerfile" \
    --tag "$image_name" \
    --quiet \
    "$script_dir"); then
    echo "build-setup-acceptance-image: docker build failed" >&2
    exit 1
fi
if [[ ! "$image_id" =~ ^sha256:[0-9a-f]{64}$ ]]; then
    echo "build-setup-acceptance-image: docker build printed no image ID: $image_id" >&2
    exit 1
fi
printf '%s\n' "$image_id"
