#!/usr/bin/env bash
set -euo pipefail

# Install every pinned mise tool, verified against config/mise/mise.lock, inside
# a fresh Ubuntu container that has only the apt packages the README's WSL
# quick start installs. mise runs under the environment zshenv exports, so a
# pin bump or kerl option that only builds on macOS fails here instead of in
# `just update` on a Linux or WSL machine.
#
# Usage:
#   run-mise-linux.sh                    test the staged tree (HEAD's tree
#                                        on a clean checkout)
#   run-mise-linux.sh --rev REV          test another commit or tree, such as
#                                        a negative control
#   run-mise-linux.sh --apt-packages F   print the quick-start apt list from F

script_dir="$(cd "$(dirname "$0")" && pwd)"
public_dir="$(cd "$script_dir/.." && pwd)"
image_name="dotfiles-mise-linux"

# Print the packages of the `sudo apt install -y` command in the fenced block
# that follows the "Install essential tools" step, one per line. Fails when the
# step, its command, or a plausible package name is missing, so a README edit
# cannot silently shrink the tested prerequisites to nothing.
# bin/bootstrap-ubuntu calls this before mise exists, so it runs on the system
# python3, not the pinned one, and must stay valid on Ubuntu's Python.
apt_packages() {
    python3 -I - "$1" <<'PY'
import re
import sys

text = open(sys.argv[1], encoding="utf-8").read()
step = text.find("Install essential tools")
if step < 0:
    sys.exit("run-mise-linux: README has no 'Install essential tools' step")
block = re.search(r"```sh\n(.*?)```", text[step:], re.S)
if block is None:
    sys.exit("run-mise-linux: the essential-tools step has no sh code block")
command = re.sub(r"\\\n\s*", " ", block.group(1)).strip()
match = re.fullmatch(r"sudo apt install -y ((?:[^\s]+\s*)+)", command)
if match is None:
    sys.exit(f"run-mise-linux: unexpected essential-tools command: {command}")
packages = match.group(1).split()
for package in packages:
    if not re.fullmatch(r"[a-z0-9][a-z0-9.+-]+", package):
        sys.exit(f"run-mise-linux: not an apt package name: {package}")
print("\n".join(packages))
PY
}

usage="usage: run-mise-linux.sh [--rev REV | --apt-packages README]"
# Without --rev, test the index: the pre-commit hook runs `just ci` before the
# commit exists, so HEAD would be the parent commit, not the one being made.
rev=""
case "$#:${1:-}" in
    0:) ;;
    2:--apt-packages)
        apt_packages "$2"
        exit 0
        ;;
    2:--rev) rev=$2 ;;
    *)
        echo "$usage" >&2
        exit 64
        ;;
esac
# audit-ok(git-c-without-env-unset-in-hook-context): a hook's GIT_DIR names this same repository; write-tree reads the hook's GIT_INDEX_FILE on purpose, since that index is the commit being made, and the other calls read only the object store.
if [[ -z "$rev" ]] && ! rev=$(git -C "$public_dir" write-tree); then
    echo "run-mise-linux: cannot write the staged tree; resolve unmerged paths first" >&2
    exit 1
fi
if ! git -C "$public_dir" rev-parse --verify --quiet "$rev^{tree}" >/dev/null; then
    echo "run-mise-linux: not a commit or tree: $rev" >&2
    exit 64
fi

if ! command -v docker >/dev/null 2>&1; then
    echo "run-mise-linux: docker is not installed" >&2
    exit 1
fi
if ! docker info >/dev/null 2>&1; then
    echo "run-mise-linux: the Docker daemon is not running; start Docker and rerun" >&2
    exit 1
fi

staging="$(mktemp -d)"
cleanup() {
    rm -rf "${staging:-}"
}
trap cleanup EXIT

git -C "$public_dir" show "$rev:README.md" >"$staging/README.md"
packages=$(apt_packages "$staging/README.md")
git -C "$public_dir" archive --format=tar --output="$staging/public.tar" "$rev"

echo "--- mise on Linux: apt prerequisites: $(tr '\n' ' ' <<<"$packages")"
docker build \
    --file "$script_dir/mise-linux.Dockerfile" \
    --tag "$image_name" \
    --build-arg "APT_PACKAGES=$(tr '\n' ' ' <<<"$packages")" \
    --quiet \
    "$script_dir" >/dev/null

# GITHUB_TOKEN is forwarded by name only, never as an argv value, so mise's
# GitHub release lookups are not limited to the anonymous API quota.
token_env=()
if [[ -n "${GITHUB_TOKEN:-}" ]]; then
    token_env=(--env GITHUB_TOKEN)
fi

docker run --rm \
    --volume "$staging/public.tar:/tmp/public.tar:ro" \
    ${token_env[@]+"${token_env[@]}"} \
    "$image_name" \
    zsh -c '
        set -euo pipefail
        mkdir -p /tmp/public ~/.config/mise
        tar -xf /tmp/public.tar -C /tmp/public
        cp -R /tmp/public/config/mise/. ~/.config/mise/
        source /tmp/public/zshenv
        print -r -- "--- PLATFORM=$PLATFORM KERL_CONFIGURE_OPTIONS=$KERL_CONFIGURE_OPTIONS"
        mise install --yes --locked
        missing=$(mise ls --current --missing)
        if [[ -n "$missing" ]]; then
            print -r -- "run-mise-linux: pinned tools still missing:" >&2
            print -r -- "$missing" >&2
            exit 1
        fi
        mise exec -- erl -noshell -eval "io:format(\"erlang OTP ~s~n\", [erlang:system_info(otp_release)]), halt()."
        mise exec -- elixir -e "IO.puts(\"elixir \" <> System.version())"
    '

echo "mise on Linux passed"
