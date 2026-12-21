#!/usr/bin/env bash
set -euo pipefail

# Deploy the staged tree with `just link` inside the Linux setup-acceptance
# container, then start zsh the ways a Linux or WSL machine does. A shell
# config change that only works on macOS fails here, with the shell's stderr,
# instead of at every new terminal on the Linux machine.
#
# Each shell must exit 0 and write nothing to stderr. The interactive login
# shell runs twice: the first builds ~/.zcompdump with a full compinit, the
# second, started the same day, takes the cached `compinit -C` path.
# An interactive non-login shell, as GNOME Terminal opens, must pass the
# same probe without zprofile, and a non-interactive shell must have mise's
# shims on PATH ahead of /usr/bin.
#
# Usage:
#   run-zsh-linux.sh             test the staged tree (HEAD's tree
#                                on a clean checkout)
#   run-zsh-linux.sh --rev REV   test another commit or tree, such as a
#                                negative control

script_dir="$(cd "$(dirname "$0")" && pwd)"
public_dir="$(cd "$script_dir/.." && pwd)"
image_name="dotfiles-setup-acceptance"

# Without --rev, test the index: the pre-commit hook runs `just ci` before the
# commit exists, so HEAD would be the parent commit, not the one being made.
rev=""
case "$#:${1:-}" in
    0:) ;;
    2:--rev) rev=$2 ;;
    *)
        echo "usage: run-zsh-linux.sh [--rev REV]" >&2
        exit 64
        ;;
esac
# audit-ok(git-c-without-env-unset-in-hook-context): a hook's GIT_DIR names this same repository; write-tree reads the hook's GIT_INDEX_FILE on purpose, since that index is the commit being made, and the other calls read only the object store.
if [[ -z "$rev" ]] && ! rev=$(git -C "$public_dir" write-tree); then
    echo "run-zsh-linux: cannot write the staged tree; resolve unmerged paths first" >&2
    exit 1
fi
if ! resolved=$(git -C "$public_dir" rev-parse --verify --quiet "$rev^{object}") ||
    ! git -C "$public_dir" rev-parse --verify --quiet "$resolved^{tree}" >/dev/null; then
    echo "run-zsh-linux: not a commit or tree: $rev" >&2
    exit 64
fi
# Pin the object, so the image's Python and the archive read the same tree
# even if a name such as a branch moves during the run.
rev=$resolved

if ! command -v docker >/dev/null 2>&1; then
    echo "run-zsh-linux: docker is not installed" >&2
    exit 1
fi
if ! docker info >/dev/null 2>&1; then
    echo "run-zsh-linux: the Docker daemon is not running; start Docker and rerun" >&2
    exit 1
fi

staging="$(mktemp -d)"
cleanup() {
    rm -rf "${staging:-}"
}
trap cleanup EXIT

# audit-ok(git-c-without-env-unset-in-hook-context): reads the revision's tree from this repository's object store, as above.
git -C "$public_dir" archive --format=tar --output="$staging/public.tar" "$rev"

# Runs inside the interactive login shell after zshenv, zprofile, and zshrc.
# Each failed check writes to stderr, which fails the run on its own.
cat >"$staging/probe.zsh" <<'ZSH'
[[ $PLATFORM == (linux|wsl) ]] || print -u2 -r -- "probe: PLATFORM is '$PLATFORM'"
(( ${#_comps} > 0 )) || print -u2 -r -- "probe: compinit loaded no completions"
for fn in ~/.zsh/functions/*(N:t); do
  [[ $(whence -w -- $fn) == "$fn: function" ]] || print -u2 -r -- "probe: $fn is not autoloaded"
done
[[ $(alias ls) == "ls='ls --color=auto'" ]] || print -u2 -r -- "probe: ls alias is '$(alias ls)'"
print -rP -- "$PROMPT" >/dev/null
print -r -- "probe: done"
ZSH

# `just link` runs bin/chezmoi-cutover through `_python`, which asks mise for
# the pinned interpreter. The image has that interpreter but no mise, so link
# alone gets this stand-in, which answers only that question.
mkdir "$staging/mise-stub"
cat >"$staging/mise-stub/mise" <<'SH'
#!/bin/sh
[ "$*" = "which python3" ] || { echo "mise stand-in: unexpected call: $*" >&2; exit 1; }
command -v python3
SH
chmod 0755 "$staging/mise-stub/mise"

# The image carries the Python that $rev pins, the revision archived above.
image_id=$(bash "$script_dir/build-setup-acceptance-image.sh" "$image_name" "$rev")

docker run --rm \
    --platform linux/amd64 \
    --mount "type=tmpfs,destination=/home/acceptance" \
    --volume "$staging/public.tar:/tmp/public.tar:ro" \
    --volume "$staging/probe.zsh:/tmp/probe.zsh:ro" \
    --volume "$staging/mise-stub:/opt/mise-stub:ro" \
    --env "DOTFILES_DIR=/srv/public" \
    --env "DOTFILES_PRIVATE_DIR=/srv/no-private-companion" \
    --env "GIT_CONFIG_GLOBAL=/dev/null" \
    --env "GIT_CONFIG_NOSYSTEM=1" \
    --env "HOME=/home/acceptance" \
    --env "LC_ALL=C.UTF-8" \
    --env "TERM=xterm-256color" \
    "$image_id" \
    bash -euo pipefail -c '
        mkdir -p /srv/public
        tar -xf /tmp/public.tar -C /srv/public
        cd /srv/public
        # audit-ok(bare-git-init-in-fixture-builder): runs inside the container, where docker run forwards only the --env values above, so no host GIT_* variable reaches this repository.
        git init --quiet
        git config user.name "Linux Acceptance"
        git config user.email "acceptance@example.invalid"
        git add --all
        git -c commit.gpgsign=false commit --quiet -m fixture
        if ! PATH="/opt/mise-stub:$PATH" just link >/tmp/link.log 2>&1; then
            cat /tmp/link.log >&2
            echo "run-zsh-linux: just link failed" >&2
            exit 1
        fi
        cd "$HOME"

        # Run one shell; fail on a non-zero exit, any stderr, or a missing
        # stdout marker.
        check() {
            local label=$1 marker=$2 rc=0
            shift 2
            "$@" >/tmp/out 2>/tmp/err || rc=$?
            if [[ $rc -ne 0 || -s /tmp/err ]] || ! grep -Fqx -- "$marker" /tmp/out; then
                echo "run-zsh-linux: $label failed (exit $rc)" >&2
                echo "--- stdout" >&2
                cat /tmp/out >&2
                echo "--- stderr" >&2
                cat /tmp/err >&2
                exit 1
            fi
            echo "--- zsh on Linux: $label passed"
        }

        check "non-interactive zsh" "PLATFORM ok" \
            zsh -c "[[ \$PLATFORM == (linux|wsl) ]] && print -r -- \"PLATFORM ok\""
        check "interactive login zsh, full compinit" "probe: done" \
            zsh -i -l -c "source /tmp/probe.zsh"
        if [[ ! -s "$HOME/.zcompdump" ]]; then
            echo "run-zsh-linux: the first login shell wrote no ~/.zcompdump" >&2
            exit 1
        fi
        check "interactive login zsh, cached compinit -C" "probe: done" \
            zsh -i -l -c "source /tmp/probe.zsh"
        # A terminal that opens non-login shells (GNOME Terminal) runs zshrc
        # without zprofile, so zshrc must not depend on setup from zprofile.
        check "interactive non-login zsh" "probe: done" \
            zsh -i -c "source /tmp/probe.zsh"

        # mise is the only tool source on Linux, so a non-interactive zsh
        # (zsh -c, a zsh-shebang just recipe) needs its shims from zshenv.
        mkdir -p "$HOME/.local/share/mise/shims"
        check "non-interactive zsh, mise shims on PATH" "shims ok" \
            zsh -c "(( \${path[(Ie)\$HOME/.local/share/mise/shims]} )) && (( \${path[(Ie)\$HOME/.local/share/mise/shims]} < \${path[(Ie)/usr/bin]} )) && print -r -- \"shims ok\""

        # tests/run-mise-linux.sh sources zshenv under errexit, so sourcing
        # it must succeed when ~/.zshenv.local is absent.
        check "zshenv sourced under errexit, no ~/.zshenv.local" "sourced ok" \
            zsh -fc "setopt err_exit; source \$HOME/.zshenv; print -r -- \"sourced ok\""

        # Every check above ran without ~/.zshenv.local, so its absence is
        # silent. A machine-local file must reach non-interactive shells too,
        # and runs last, so it can override what zshenv set.
        printf "%s\n" "export ZSHENV_LOCAL_PROBE=loaded" "export PLATFORM=local-platform" >"$HOME/.zshenv.local"
        check "non-interactive zsh, ~/.zshenv.local sourced last" "local ok" \
            zsh -c "[[ \$ZSHENV_LOCAL_PROBE == loaded && \$PLATFORM == local-platform ]] && print -r -- \"local ok\""
        rm -f "$HOME/.zshenv.local"

        # ~/.zshrc.local may redefine the prompt hook, and its segment must
        # render right after the directory name.
        printf "%s\n" "_prompt_local_segment() { print -rn -- LOCALSEG; }" >"$HOME/.zshrc.local"
        check "interactive zsh, ~/.zshrc.local prompt segment" "segment ok" \
            zsh -i -c "[[ \${(e)PROMPT} == \"%B%c%b%fLOCALSEG\"* ]] && print -r -- \"segment ok\""
        rm -f "$HOME/.zshrc.local"

        # zprofile ends with the hook, so sourcing it must still return 0
        # when ~/.zprofile.local is absent.
        check "zprofile sourced under errexit, no ~/.zprofile.local" "zprofile ok" \
            zsh -c "setopt err_exit; source \$HOME/.zprofile; print -r -- \"zprofile ok\""

        # The login hook runs after every PATH change in zprofile, so an
        # entry it prepends stays first, and a non-login shell never reads it.
        mkdir -p "$HOME/zprofile-local-bin"
        printf "%s\n" "export ZPROFILE_LOCAL_PROBE=loaded" "path=(\$HOME/zprofile-local-bin \$path)" >"$HOME/.zprofile.local"
        check "login zsh, ~/.zprofile.local sourced last" "login local ok" \
            zsh -l -c "[[ \$ZPROFILE_LOCAL_PROBE == loaded && \${path[1]} == \$HOME/zprofile-local-bin ]] && print -r -- \"login local ok\""
        check "non-login zsh skips ~/.zprofile.local" "non-login ok" \
            zsh -c "[[ -z \$ZPROFILE_LOCAL_PROBE ]] && print -r -- \"non-login ok\""
        rm -f "$HOME/.zprofile.local"
    '

echo "zsh on Linux passed"
