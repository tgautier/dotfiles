# Zsh-specific ShellCheck codes to ignore (valid zsh syntax that ShellCheck
# doesn't understand when linting with --shell=bash)
zsh_excludes := "SC1036,SC1087,SC1090,SC2128,SC2145,SC2154,SC2155,SC2168,SC2179,SC2206,SC2211,SC2296"

# Recipes run this repository's Python files through `_python`, which execs the
# interpreter config/mise/config.toml pins. A bare `python3` would run whichever
# one comes first on PATH: mise's, Homebrew's, or the system's, which on macOS
# lacks os.waitid before Python 3.13. The one bare `python3` left is the README
# apt-list parser in tests/run-mise-linux.sh: bin/bootstrap-ubuntu runs it
# before mise is installed, so it must work on Ubuntu's own Python.
python := quote(just_executable()) + " --justfile " + quote(justfile()) + " _python"

# Run all CI checks
ci: lint-shell lint-python lint-markdown lint-changelog lint-mise lint-mise-config-hygiene lint-just lint-cleanup-symlinks test-private-chezmoi-bridge test-chezmoi-operator test-setup-helpers test-setup-acceptance-manifest test-repo-backup test-python-floor test-chezmoi-canary test-local-gate test-adopt-new-history test-op-wsl test-winget-import test-wsl-github-ssh test-mise-linux-if-changed test-zsh-linux-if-changed

[doc("Run the complete local gate and attest the exact clean HEAD")]
ci-attest:
    @bash .githooks/ci-attest

[doc("Publish the pushed exact-tip attestation for GitHub branch protection")]
ci-publish:
    @bash .githooks/ci-publish

[doc("Fixture-test identity, pushed signature headers, and exact-tip local CI evidence")]
test-local-gate:
    ./tests/test-local-gate

# Run once per checkout after origin's history restarts from a new root commit.
# The script refuses, changing nothing, unless every commit on a local branch
# is or was on an origin branch and every origin branch starts at that root;
# docs/local-shipping-gate.md has the procedure and its recovery path.
[doc("Replace this checkout's history with origin's restarted one, rooted at NEW_ROOT")]
adopt-new-history new_root:
    @bash .githooks/adopt-new-history {{ quote(new_root) }}

[doc("Fixture-test that adopt-new-history refuses unsafe states and removes the replaced history")]
test-adopt-new-history:
    ./tests/test-adopt-new-history

# Every tracked Python file: *.py plus the extensionless scripts whose first
# line is a python shebang. lint-python fails when the list and the tracked
# files differ, so a new script cannot skip the checks. ruff and ty are pinned
# in config/mise/config.toml and configured by ruff.toml and ty.toml.
python_files := "bin/chezmoi-cutover bin/repo-backup tests/check_python_floor.py tests/mise_python_pin.py tests/private_chezmoi_bridge.py tests/python_launcher.py tests/setup_acceptance.py tests/test_check_python_floor.py tests/test_chezmoi_cutover.py tests/test_private_chezmoi_bridge.py tests/test_repo_backup.py tests/test_setup_acceptance.py tests/test_setup_helpers.py"

[doc("Check tracked Python compiles with warnings as errors, is Ruff-formatted, and passes Ruff lint and ty")]
lint-python:
    #!/usr/bin/env bash
    set -euo pipefail
    read -r -a files <<<{{ quote(python_files) }}
    expected=$(printf '%s\n' "${files[@]}" | LC_ALL=C sort)
    actual=$(
        git ls-files -z | while IFS= read -r -d '' path; do
            if [[ $path == *.py ]]; then
                printf '%s\n' "$path"
            elif [[ -f $path ]]; then
                first=$(head -n 1 -- "$path")
                if [[ $first == '#!'*python* ]]; then
                    printf '%s\n' "$path"
                fi
            fi
        done | LC_ALL=C sort
    )
    if [[ "$expected" != "$actual" ]]; then
        echo "lint-python: python_files in the Justfile differs from the tracked Python files:" >&2
        # The lists differ, so diff exits 1 and set -e ends the recipe there.
        diff <(printf '%s\n' "$expected") <(printf '%s\n' "$actual") >&2
        exit 1
    fi
    # Ruff and ty must check against the Python the recipes run. When
    # `just update` bumps the pin, this fails until both follow it.
    {{ python }} -I tests/check_python_floor.py config/mise/config.toml ruff.toml ty.toml
    PYTHONWARNINGS=error {{ python }} -c 'import sys; from pathlib import Path; [compile(Path(path).read_text(encoding="utf-8"), path, "exec") for path in sys.argv[1:]]' "${files[@]}"
    ruff format --check "${files[@]}"
    ruff check "${files[@]}"
    # ty checks only the host's platform unless told otherwise, and
    # `--python-platform all` treats a name that exists on any platform as
    # present everywhere, so each supported platform gets its own pass.
    for platform in linux darwin; do
        ty check --python-platform "$platform" "${files[@]}"
    done

[doc("Fixture-test bounded, output-withholding private chezmoi orchestration")]
test-private-chezmoi-bridge:
    PYTHONDONTWRITEBYTECODE=1 {{ python }} -m unittest discover -s tests -p 'test_private_chezmoi_bridge.py' -v

[doc("Fixture-test guarded public/private chezmoi operation and recovery")]
test-chezmoi-operator:
    PYTHONDONTWRITEBYTECODE=1 {{ python }} -m unittest discover -s tests -p 'test_chezmoi_cutover.py' -v

[doc("Run setup twice from a fresh public checkout into an isolated HOME")]
test-setup-acceptance:
    PYTHONDONTWRITEBYTECODE=1 {{ python }} tests/setup_acceptance.py

[doc("Run fresh setup acceptance with and without the private companion")]
test-setup-acceptance-private:
    PYTHONDONTWRITEBYTECODE=1 {{ python }} tests/setup_acceptance.py --private-source {{quote(private_dir)}}

[doc("Fixture-test how setup acceptance reads the private dedicated-target manifest")]
test-setup-acceptance-manifest:
    PYTHONDONTWRITEBYTECODE=1 {{ python }} -m unittest discover -s tests -p 'test_setup_acceptance.py' -v

[doc("Fixture-test setup-owned helper recipes")]
test-setup-helpers:
    JUST={{ quote(just_executable()) }} PYTHONDONTWRITEBYTECODE=1 {{ python }} -m unittest discover -s tests -p 'test_setup_helpers.py' -v

[doc("Fixture-test the repository backup against a local remote and a fake gh")]
test-repo-backup:
    PYTHONDONTWRITEBYTECODE=1 {{ python }} -m unittest discover -s tests -p 'test_repo_backup.py' -v

[doc("Fixture-test the check that Ruff and ty target the pinned Python")]
test-python-floor:
    PYTHONDONTWRITEBYTECODE=1 {{ python }} -m unittest discover -s tests -p 'test_check_python_floor.py' -v

# Writes a new dated folder under DOTFILES_BACKUP_DIR (default ~/Backups/dotfiles)
# and refuses a destination inside this checkout, the configured public checkout,
# or the private one. The script checks the bundle, its refs against the remote
# before and after the tracker export, that every exported list holds distinct
# records matching a total GitHub reports separately, and that nothing in the
# folder is readable by group or other, before it renames the folder from its
# .partial name. GitHub has no tracker snapshot, so run it while nobody is
# changing the repository: an edit during the export can leave two lists apart.
[doc("Back up this repository's Git data and GitHub tracker to a new private folder")]
repo-backup:
    {{ python }} bin/repo-backup --dest-root "${DOTFILES_BACKUP_DIR:-$HOME/Backups/dotfiles}" --exclude {{ quote(dotfiles_dir) }} --exclude {{ quote(public_dir) }} --exclude {{ quote(private_dir) }}

[doc("Show how managed public and private targets differ from their source state")]
chezmoi-status:
    {{ python }} bin/chezmoi-cutover status --public-dir {{quote(public_dir)}} --private-dir {{quote(private_dir)}}

[doc("Print the public and private target-state diff without applying it")]
chezmoi-diff:
    {{ python }} bin/chezmoi-cutover diff --public-dir {{quote(public_dir)}} --private-dir {{quote(private_dir)}}

[doc("Preview the public and private apply without changing managed targets")]
chezmoi-apply-dry-run:
    {{ python }} bin/chezmoi-cutover dry-run --public-dir {{quote(public_dir)}} --private-dir {{quote(private_dir)}}

[doc("Render the chezmoi canary in an isolated HOME and verify source equivalence plus idempotence")]
test-chezmoi-canary:
    #!/usr/bin/env bash
    set -euo pipefail
    DOTFILES_PYTHON=$({{ python }} -c 'import sys; print(sys.executable)')
    DOTFILES_MISE=$({{ quote(just_executable()) }} --justfile {{ quote(justfile()) }} _mise-bin)
    export DOTFILES_PYTHON DOTFILES_MISE
    ./tests/test-chezmoi-canary

[doc("Fixture-test the WSL op wrapper for the WinGet 1Password CLI")]
test-op-wsl:
    ./tests/test-op-wsl

# Fixture-test winget-import's private-list lookup without reaching WinGet
test-winget-import:
    JUST={{ quote(just_executable()) }} ./tests/test-winget-import

# Fixture-test wsl-github-ssh with a fake ssh client and GitHub key list
test-wsl-github-ssh:
    ./tests/test-wsl-github-ssh

# On a WSL host, install the Windows packages declared in the private
# checkout's windows/winget.json (its own gate checks that file).
# --no-upgrade leaves installed packages alone, so a rerun changes nothing.
# cmd.exe starts in /mnt/c: from a \\wsl$ UNC directory it warns and falls back.
[doc("Install the Windows-side packages a WSL host needs through WinGet")]
winget-import:
    #!/usr/bin/env bash
    set -euo pipefail
    # The list check comes first so tests/test-winget-import can pin it on
    # any host without reaching WinGet.
    winget_list={{ quote(absolute_path(private_dir) / "windows/winget.json") }}
    if [[ ! -f "$winget_list" ]]; then
        printf 'winget-import: no WinGet list at %s; clone the private companion checkout there, or set DOTFILES_PRIVATE_DIR to where it is\n' "$winget_list" >&2
        exit 1
    fi
    if ! grep -qi microsoft /proc/version 2>/dev/null; then
        echo "winget-import: this recipe runs only under WSL" >&2
        exit 1
    fi
    import_file=$(wslpath -w "$winget_list")
    cd /mnt/c
    /mnt/c/Windows/System32/cmd.exe /d /c winget import --import-file "$import_file" --no-upgrade --accept-source-agreements --accept-package-agreements

# On WSL, git runs the Windows ssh.exe (zshenv's GIT_SSH_COMMAND), which reads
# the Windows .ssh files, not ~/.ssh. Route its GitHub connections to
# ssh.github.com:443 with GitHub's published host keys pinned, then check that
# GitHub authenticates over that route.
[doc("Route WSL git's GitHub SSH over port 443 and pin GitHub's host keys")]
wsl-github-ssh:
    ./bin/wsl-github-ssh

# Native Linux counterpart of winget-import. Neither package is a Linux
# Homebrew formula. Needs sudo from a terminal.
[doc("Install the 1Password app and op CLI from 1Password's apt repo on native Linux")]
linux-1password:
    #!/usr/bin/env bash
    set -euo pipefail
    if [[ "$(uname -s)" != Linux ]] || grep -qiE 'microsoft|wsl' /proc/version 2>/dev/null; then
        echo "linux-1password: this recipe runs only on native Linux; WSL uses 'just winget-import'" >&2
        exit 1
    fi
    if ! command -v apt-get >/dev/null 2>&1 || [[ "$(dpkg --print-architecture)" != amd64 ]]; then
        echo "linux-1password: needs apt on amd64; see https://support.1password.com/install-linux/" >&2
        exit 1
    fi
    key_url=https://downloads.1password.com/linux/keys/1password.asc
    policy=AC2D62742012EA22
    keyring=/usr/share/keyrings/1password-archive-keyring.gpg
    curl -fsS "$key_url" | sudo gpg --dearmor --yes --output "$keyring"
    # The 1password package installs its own 1password.sources and comments out
    # this bootstrap entry, so write it only before the first install; rewriting
    # it later would configure the repository twice.
    if [[ ! -e /etc/apt/sources.list.d/1password.sources ]]; then
        echo "deb [arch=amd64 signed-by=$keyring] https://downloads.1password.com/linux/debian/amd64 stable main" |
            sudo tee /etc/apt/sources.list.d/1password.list >/dev/null
    fi
    sudo mkdir -p "/etc/debsig/policies/$policy" "/usr/share/debsig/keyrings/$policy"
    curl -fsS https://downloads.1password.com/linux/debian/debsig/1password.pol |
        sudo tee "/etc/debsig/policies/$policy/1password.pol" >/dev/null
    curl -fsS "$key_url" | sudo gpg --dearmor --yes --output "/usr/share/debsig/keyrings/$policy/debsig.gpg"
    sudo apt-get update
    sudo apt-get install -y 1password 1password-cli
    op --version
    test -x /opt/1Password/op-ssh-sign

# macOS counterpart of linux-1password: the 1Password app and op CLI casks
# alone. A fresh Mac needs them before the private checkout, which holds the
# Brewfile with every other app, can be cloned over SSH. bin/bootstrap-macos
# runs it.
[doc("Install the 1Password app and op CLI casks on macOS")]
mac-1password:
    #!/usr/bin/env bash
    set -euo pipefail
    if [[ "$(uname -s)" != Darwin ]]; then
        echo "mac-1password: this recipe runs only on macOS" >&2
        exit 1
    fi
    if ! command -v brew >/dev/null 2>&1; then
        echo "mac-1password: Homebrew is not installed; run bin/bootstrap-macos" >&2
        exit 1
    fi
    for cask in 1password 1password-cli; do
        brew list --cask "$cask" >/dev/null 2>&1 || brew install --cask "$cask"
    done
    op --version
    signer=/Applications/1Password.app/Contents/MacOS/op-ssh-sign
    if [[ ! -x "$signer" ]]; then
        echo "mac-1password: $signer is missing after the install; open 1Password once, then rerun" >&2
        exit 1
    fi

# Docker Engine and its Compose and Buildx plugins from Docker's apt repo, the
# native Linux counterpart of the docker-desktop cask. Adds the current user to
# the docker group, which takes effect at the next login. Needs sudo.
[doc("Install Docker Engine with Compose and Buildx from Docker's apt repo on native Linux")]
linux-docker:
    #!/usr/bin/env bash
    set -euo pipefail
    if [[ "$(uname -s)" != Linux ]] || grep -qiE 'microsoft|wsl' /proc/version 2>/dev/null; then
        echo "linux-docker: this recipe runs only on native Linux" >&2
        exit 1
    fi
    . /etc/os-release
    if [[ "${ID:-}" != ubuntu ]] || ! command -v apt-get >/dev/null 2>&1; then
        echo "linux-docker: needs Ubuntu; see https://docs.docker.com/engine/install/" >&2
        exit 1
    fi
    keyring=/etc/apt/keyrings/docker.asc
    sudo install -m 0755 -d /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo tee "$keyring" >/dev/null
    sudo chmod a+r "$keyring"
    echo "deb [arch=$(dpkg --print-architecture) signed-by=$keyring] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME:?} stable" |
        sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
    sudo apt-get update
    sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
    user="$(id -un)"
    id -nG "$user" | tr ' ' '\n' | grep -qx docker || sudo usermod -aG docker "$user"
    docker --version
    docker compose version

# Git from the Git maintainers' Ubuntu PPA (ppa:git-core/ppa), on native
# Linux and WSL. Ubuntu's own Git can lack config-based hooks
# (`hook.<name>.command` and `.event`), which the private companion's review
# gate registers. The recipe ends by firing such a hook in a scratch
# repository, so a Git without them fails here rather than at the first gated
# push. Needs sudo.
[doc("Install Git from the Git maintainers' PPA on Ubuntu and verify config-based hooks run")]
linux-git:
    #!/usr/bin/env bash
    set -euo pipefail
    if [[ "$(uname -s)" != Linux ]]; then
        echo "linux-git: this recipe needs Linux" >&2
        exit 1
    fi
    . /etc/os-release
    if [[ "${ID:-}" != ubuntu ]] || ! command -v apt-get >/dev/null 2>&1; then
        echo "linux-git: needs Ubuntu; see https://git-scm.com/download/linux" >&2
        exit 1
    fi
    if ! command -v add-apt-repository >/dev/null 2>&1; then
        sudo apt-get update
        sudo apt-get install -y software-properties-common
    fi
    sudo add-apt-repository -y -n ppa:git-core/ppa
    sudo apt-get update
    sudo apt-get install -y git
    # The probe must not follow an inherited repository or hook path.
    unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_CONFIG_GLOBAL GIT_CONFIG_SYSTEM
    scratch="$(mktemp -d)"
    trap 'rm -rf -- "$scratch"' EXIT
    git init -q "$scratch"
    printf -v probe 'touch %q' "$scratch/hook-ran"
    git -C "$scratch" config hook.probe.command "$probe"
    git -C "$scratch" config hook.probe.event pre-commit
    if ! git -C "$scratch" hook run pre-commit || [[ ! -e "$scratch/hook-ran" ]]; then
        echo "linux-git: $(git --version) does not run config-based hooks" >&2
        exit 1
    fi
    git --version

# The README's step 3 apt list: the Linux and WSL base layer, only what this
# repository's own recipes, hooks and tests need (the private companion's apt
# lists, which linux-apt installs, carry the rest). bin/bootstrap-ubuntu installs it before `just` exists; this recipe
# brings an existing machine up to date with it, and `just update` runs it.
# Rerunnable. Needs sudo.
[doc("Install the README's step 3 apt packages on Linux and WSL")]
linux-apt-base:
    #!/usr/bin/env bash
    set -euo pipefail
    if [[ "$(uname -s)" != Linux ]] || ! command -v apt-get >/dev/null 2>&1; then
        echo "linux-apt-base: this recipe needs Linux with apt" >&2
        exit 1
    fi
    # Assign first: a failing list recipe then aborts under set -e.
    list=$({{ quote(just_executable()) }} --justfile {{ quote(justfile()) }} _linux-apt-base-list)
    packages=()
    while IFS= read -r package; do packages+=("$package"); done <<<"$list"
    sudo apt-get update
    sudo apt-get install -y "${packages[@]}"

# Print the README's step 3 apt packages, one per line, through the parser
# bin/bootstrap-ubuntu and test-mise-linux use, so the README stays the list's
# only source. Fails rather than printing nothing.
_linux-apt-base-list:
    #!/usr/bin/env bash
    set -euo pipefail
    list=$(bash {{ quote(justfile_directory() / "tests/run-mise-linux.sh") }} --apt-packages {{ quote(justfile_directory() / "README.md") }})
    if [[ -z "$list" ]]; then
        echo "linux-apt-base: no apt packages found in README.md" >&2
        exit 1
    fi
    printf '%s\n' "$list"

# Print the step 3 packages that dpkg does not report as installed, one per
# line; prints nothing when all are present. `dpkg -s` is not enough: it
# succeeds for a removed package whose config files remain. dpkg-query prints
# one status per installed architecture, so any `installed` line counts.
# dpkg-query exits 1 for a package it does not know, which reads as missing,
# and 2 or more on a fatal error such as an unreadable package database, which
# fails this check with dpkg's message instead of listing the package.
_linux-apt-base-missing:
    #!/usr/bin/env bash
    set -euo pipefail
    list=$({{ quote(just_executable()) }} --justfile {{ quote(justfile()) }} _linux-apt-base-list)
    errors=$(mktemp)
    trap 'rm -f -- "$errors"' EXIT
    while IFS= read -r package; do
        rc=0
        statuses=$(dpkg-query -W -f='${db:Status-Status}\n' "$package" 2>"$errors") || rc=$?
        if (( rc > 1 )); then
            echo "linux-apt-base: dpkg-query failed for $package (exit $rc):" >&2
            cat -- "$errors" >&2
            exit 1
        fi
        [[ $'\n'"$statuses"$'\n' == *$'\n'installed$'\n'* ]] || printf '%s\n' "$package"
    done <<<"$list"

# Warn on stderr, without sudo, when README step 3 packages are missing; `setup`
# runs it on Linux. Skips hosts without dpkg-query. Always exits 0: the warning
# is advisory, so a check that fails (unreadable README list or package
# database) is reported after its own error, not fatal to setup.
_linux-apt-base-warn:
    #!/usr/bin/env bash
    set -euo pipefail
    command -v dpkg-query >/dev/null 2>&1 || exit 0
    if ! missing=$({{ quote(just_executable()) }} --justfile {{ quote(justfile()) }} _linux-apt-base-missing); then
        echo "setup: could not check the README step 3 apt packages; run 'just linux-apt-base' to install any that are missing" >&2
        exit 0
    fi
    if [[ -n "$missing" ]]; then
        echo "setup: missing README step 3 apt packages (install with 'just linux-apt-base'): $(paste -sd ' ' - <<<"$missing")" >&2
    fi

# Prints present or absent for a path, and fails when it cannot tell: a path
# whose nearest existing ancestor is not a searchable directory (unsearchable,
# a regular file, or a dangling symlink) fails, so a checkout this user cannot
# read is never mistaken for one that is not there.
[no-exit-message]
[positional-arguments]
[private]
_path-state path:
    #!/usr/bin/env bash
    set -euo pipefail
    path=$1
    if [[ -e "$path" ]]; then
        echo present
        exit 0
    fi
    probe=$path
    while [[ ! -e "$probe" && ! -L "$probe" ]]; do
        # The trailing x keeps a newline that ends a directory name.
        parent=$(dirname -- "$probe" && printf x)
        parent=${parent%$'\n'x}
        [[ "$parent" != "$probe" ]] || break
        probe=$parent
    done
    if [[ -d "$probe" && -x "$probe" ]]; then
        echo absent
        exit 0
    fi
    echo "cannot tell whether $path exists: $probe is not a searchable directory" >&2
    exit 1

# Packages listed one per line (# starts a comment) in the private companion's
# apt lists: apt/packages.linux on every Linux host, WSL included, plus
# apt/packages.linux-native on native Linux only (desktop and GUI build
# libraries). Either file may be absent. Keeps machine- and project-specific
# system packages out of this public repo. A list that cannot be read, or whose
# checkout cannot be searched, fails instead of being skipped. Needs sudo.
[doc("Install the private companion's apt lists: packages.linux everywhere, packages.linux-native off WSL")]
linux-apt:
    #!/usr/bin/env bash
    set -euo pipefail
    if [[ "$(uname -s)" != Linux ]] || ! command -v apt-get >/dev/null 2>&1; then
        echo "linux-apt: this recipe needs Linux with apt" >&2
        exit 1
    fi
    lists=({{ quote(private_dir / "apt/packages.linux") }})
    if ! grep -qiE 'microsoft|wsl' /proc/version 2>/dev/null; then
        lists+=({{ quote(private_dir / "apt/packages.linux-native") }})
    fi
    packages=()
    for list in "${lists[@]}"; do
        if ! state=$({{ quote(just_executable()) }} --justfile {{ quote(justfile()) }} _path-state "$list"); then
            echo "linux-apt: cannot read the private apt list $list" >&2
            exit 1
        fi
        [[ "$state" == present ]] || continue
        # A failing sed (unreadable list) aborts here under set -e instead of
        # yielding an empty package set.
        entries=$(sed -e 's/#.*//' -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' -e '/^$/d' "$list")
        [[ -n "$entries" ]] || continue
        # A read loop, not mapfile, which the Bash 3.2 that macOS ships lacks;
        # the test suite runs this recipe there with the platform stubbed.
        while IFS= read -r entry; do
            packages+=("$entry")
        done <<<"$entries"
    done
    if (( ${#packages[@]} == 0 )); then
        echo "linux-apt: no packages in the private apt lists; nothing to install"
        exit 0
    fi
    sudo apt-get update
    # -y does not answer a package's own configuration questions. Set on the
    # sudo command, which may drop an exported value.
    sudo DEBIAN_FRONTEND=noninteractive apt-get install -y "${packages[@]}"

# The private companion's linux-app-install recipe installs or updates the
# applications only some machines need. Run with no argument it handles every
# one the host supports, native or WSL, needs sudo, and refuses root itself, so
# this runs it on Linux and does nothing on a Mac. It skips, saying so, when the private
# checkout, its justfile or that recipe is absent, the way linux-apt skips
# absent lists. A checkout it cannot search, a private justfile just cannot
# read, or a failing recipe fails this recipe instead of skipping.
[doc("Install or update the private companion's Linux apps (Linux and WSL; skipped when absent)")]
linux-app:
    #!/usr/bin/env bash
    set -euo pipefail
    [[ "$(uname -s)" == Linux ]] || exit 0
    justfile={{ quote(private_dir / "justfile") }}
    if ! state=$({{ quote(just_executable()) }} --justfile {{ quote(justfile()) }} _path-state "$justfile"); then
        echo "linux-app: cannot read the private companion justfile $justfile" >&2
        exit 1
    fi
    if [[ "$state" == absent ]]; then
        echo "linux-app: no private companion justfile at $justfile; skipping"
        exit 0
    fi
    if ! recipes=$({{ quote(just_executable()) }} --justfile "$justfile" --summary); then
        echo "linux-app: cannot list the recipes in $justfile" >&2
        exit 1
    fi
    if [[ " $recipes " != *" linux-app-install "* ]]; then
        echo "linux-app: $justfile has no linux-app-install recipe; skipping"
        exit 0
    fi
    exec {{ quote(just_executable()) }} --justfile "$justfile" linux-app-install

# The macOS counterpart of linux-app: hand the action to the private
# companion's mac-app-install, mac-app-update or mac-app-default-editor, which
# own the Brewfile, the machine profile, every Mac app and the default editor
# associations. They exit 1 off macOS, so this skips Linux
# and WSL itself. A Mac without the companion checkout has no apps to manage and
# skips. A checkout without its justfile, or one whose justfile lacks the recipe
# because it predates the move of the Brewfile, fails here so an update never
# leaves the apps alone without saying so.
[doc("Install or update the private companion's Mac apps, or set its default editor (macOS only; skipped when the companion is absent)")]
mac-app action:
    #!/usr/bin/env bash
    set -euo pipefail
    action={{ quote(action) }}
    case "$action" in
        install | update | default-editor) ;;
        *)
            echo "mac-app: the action must be install, update or default-editor, got '$action'" >&2
            exit 1
            ;;
    esac
    if [[ "$(uname -s)" != Darwin ]]; then
        exit 0
    fi
    # Only an absent checkout skips: a checkout without its justfile is broken,
    # and skipping it would leave the apps alone without saying so.
    private={{ quote(private_dir) }}
    # A trailing slash on a dangling link makes it read as absent, so drop it.
    while [[ "$private" == */ && "$private" != / ]]; do
        private=${private%/}
    done
    if ! state=$({{ quote(just_executable()) }} --justfile {{ quote(justfile()) }} _path-state "$private"); then
        echo "mac-app: cannot tell whether the private companion exists at $private" >&2
        exit 1
    fi
    if [[ "$state" == absent ]]; then
        if [[ "$action" == default-editor ]]; then
            echo "mac-app: no private companion at $private; skipping the default editor associations"
        else
            echo "mac-app: no private companion at $private; skipping the Mac apps"
        fi
        exit 0
    fi
    justfile="$private/justfile"
    if [[ ! -f "$justfile" ]]; then
        echo "mac-app: the private companion at $private has no justfile; check out its current main" >&2
        exit 1
    fi
    if ! recipes=$({{ quote(just_executable()) }} --justfile "$justfile" --summary); then
        echo "mac-app: cannot list the recipes in $justfile" >&2
        exit 1
    fi
    if [[ " $recipes " != *" mac-app-$action "* ]]; then
        echo "mac-app: $justfile has no mac-app-$action recipe; update the private checkout" >&2
        exit 1
    fi
    exec {{ quote(just_executable()) }} --justfile "$justfile" "mac-app-$action"

# Hand the tools that update through their own installer to the private
# companion's native-install or native-update, on every platform. Those recipes
# install a missing tool, update the rest and end by checking each one. A
# machine without the companion checkout skips. A checkout without its
# justfile, or one whose justfile lacks the recipe, fails here so setup and
# update never leave the tools alone without saying so.
[doc("Install or update the private companion's self-updating tools (skipped when the companion is absent)")]
native action:
    #!/usr/bin/env bash
    set -euo pipefail
    action={{ quote(action) }}
    case "$action" in
        install | update) ;;
        *)
            echo "native: the action must be install or update, got '$action'" >&2
            exit 1
            ;;
    esac
    # Only an absent checkout skips: a checkout without its justfile is broken,
    # and skipping it would leave the tools alone without saying so.
    private={{ quote(private_dir) }}
    # A trailing slash on a dangling link makes it read as absent, so drop it.
    while [[ "$private" == */ && "$private" != / ]]; do
        private=${private%/}
    done
    if ! state=$({{ quote(just_executable()) }} --justfile {{ quote(justfile()) }} _path-state "$private"); then
        echo "native: cannot tell whether the private companion exists at $private" >&2
        exit 1
    fi
    if [[ "$state" == absent ]]; then
        echo "native: no private companion at $private; skipping the self-updating tools"
        exit 0
    fi
    justfile="$private/justfile"
    if [[ ! -f "$justfile" ]]; then
        echo "native: the private companion at $private has no justfile; check out its current main" >&2
        exit 1
    fi
    if ! recipes=$({{ quote(just_executable()) }} --justfile "$justfile" --summary); then
        echo "native: cannot list the recipes in $justfile" >&2
        exit 1
    fi
    if [[ " $recipes " != *" native-$action "* ]]; then
        echo "native: $justfile has no native-$action recipe; update the private checkout" >&2
        exit 1
    fi
    exec {{ quote(just_executable()) }} --justfile "$justfile" "native-$action"

# Run the private companion's own `setup`, which prepares its checkout (test
# environment, Git hooks), for the bootstrap scripts. It installs packages from
# the network, so `just setup` leaves it out. Skips and fails as `native` does.
[private]
_companion-setup:
    #!/usr/bin/env bash
    set -euo pipefail
    private={{ quote(private_dir) }}
    # A trailing slash on a dangling link makes it read as absent, so drop it.
    while [[ "$private" == */ && "$private" != / ]]; do
        private=${private%/}
    done
    if ! state=$({{ quote(just_executable()) }} --justfile {{ quote(justfile()) }} _path-state "$private"); then
        echo "companion-setup: cannot tell whether the private companion exists at $private" >&2
        exit 1
    fi
    if [[ "$state" == absent ]]; then
        echo "companion-setup: no private companion at $private; nothing to prepare"
        exit 0
    fi
    justfile="$private/justfile"
    if [[ ! -f "$justfile" ]]; then
        echo "companion-setup: the private companion at $private has no justfile; check out its current main" >&2
        exit 1
    fi
    if ! recipes=$({{ quote(just_executable()) }} --justfile "$justfile" --summary); then
        echo "companion-setup: cannot list the recipes in $justfile" >&2
        exit 1
    fi
    if [[ " $recipes " != *" setup "* ]]; then
        echo "companion-setup: $justfile has no setup recipe; update the private checkout" >&2
        exit 1
    fi
    exec {{ quote(just_executable()) }} --justfile "$justfile" setup

# Prove that a new login shell can run the pinned tools, for the bootstrap
# scripts to end with. env -i drops the PATH the bootstrap built for itself,
# which would hide a shell that finds only mise's shims and no version for
# them. It runs from HOME, where no project config can supply one.
[private]
_new-shell-check:
    #!/usr/bin/env bash
    set -euo pipefail
    if ! zsh_bin=$(command -v zsh); then
        echo "new-shell-check: zsh is not installed" >&2
        exit 1
    fi
    cd "$HOME"
    if ! output=$(env -i HOME="$HOME" USER="$(id -un)" TERM="${TERM:-dumb}" \
        PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin \
        "$zsh_bin" -lc 'just --version' </dev/null 2>&1); then
        printf 'new-shell-check: a new shell cannot run just:\n%s\n' "$output" >&2
        exit 1
    fi
    echo "new-shell-check: a new shell runs just"

# linux-git runs first: its Ubuntu check must reject an unsupported host before
# any other dependency changes apt state.
[doc("Install the native Linux system layer: Git, base apt packages, 1Password, Docker Engine, private apt packages and apps")]
linux-system: linux-git linux-apt-base linux-1password linux-docker linux-apt linux-app

# Assert every in-body `just <recipe>` call names a recipe that exists here.
# Those calls are opaque shell strings to just, so nothing else catches a typo:
# `just --summary` and `just --dry-run setup` both exit 0 with a misspelt one,
# and it would surface only mid-bootstrap on a fresh machine, after the app
# install has already run. (`just --fmt --check` is no help either — it exits 1
# on this file for formatting reasons alone.) The recipe list comes from
# --dump rather than --summary because --summary omits `_`-prefixed recipes,
# two of which are called from bodies. Calls carrying `-f` target another
# justfile and are skipped by the pattern, which requires a recipe name
# directly after `just`. Two negative fixtures run on every invocation: a guard
# that never fires is worse than no guard.
[doc("Check that in-body `just <recipe>` calls name recipes that exist")]
lint-just:
    #!/usr/bin/env bash
    set -euo pipefail
    known=" $(just --dump --dump-format json | jq -r '.recipes | keys[]' | tr '\n' ' ')"

    # Recipe bodies only: indented, and not a comment line. Prose in comments
    # ("so this works when just finds ~/.justfile") would otherwise match.
    scan() {
        grep -E '^[[:space:]]' "$1" | grep -vE '^[[:space:]]*#' \
            | grep -oE '(^|[^-[:alnum:]_])just +[a-z_][a-z0-9_-]*' \
            | grep -oE '[a-z_][a-z0-9_-]*$' | sort -u
    }

    # Factored out so the negative fixtures below exercise this exact logic
    # rather than a copy of it.
    check() {
        local file=$1 called status=0 name
        # `|| true` so a no-match pipeline yields an empty string instead of
        # aborting under `pipefail`, in any caller's `-e` context.
        called=$(scan "$file" || true)
        # An empty result means the regex broke, not that the file is clean:
        # `setup` alone makes three such calls. Without this the lint would
        # silently pass forever.
        if [ -z "$called" ]; then
            echo "lint-just: no \`just <recipe>\` call matched in $file — the pattern is broken" >&2
            return 1
        fi
        for name in $called; do
            case "$known" in
                *" $name "*) ;;
                *) echo "lint-just: $file calls \`just $name\`, which is not a recipe here" >&2
                   status=1 ;;
            esac
        done
        if [ "$status" -eq 0 ]; then
            echo "Justfile recipe calls OK ($(printf '%s\n' "$called" | wc -l | tr -d ' ') checked)"
        fi
        return "$status"
    }

    check Justfile || exit 1

    # Negative fixtures: assert each guard fires on
    # known-bad input AND that the failure came from that guard, not from any
    # incidental error. A guard that never fires is worse than no guard.
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT

    # The recipe names go through printf ARGUMENTS, never as literal text on
    # these lines: this file is itself scanned, so an inline `just <name>` here
    # would be picked up as a real call by the check under test.
    printf 'real:\n    echo hi\n\ncaller:\n    just %s\n' nosuchrecipe > "$tmp/unknown"
    if out=$(check "$tmp/unknown" 2>&1); then
        echo "ERROR: lint-just did not fire on a call to a non-existent recipe" >&2
        exit 1
    fi
    if ! grep -q 'is not a recipe here' <<<"$out"; then
        echo "ERROR: unknown-recipe case did not come from the unknown-recipe guard:" >&2
        echo "$out" >&2
        exit 1
    fi
    echo "lint-just unknown-recipe detection OK"

    # The comment is INDENTED so the emptiness comes from the comment filter
    # rather than the indent filter — a column-0 comment would be dropped by the
    # first filter and leave the comment-exclusion branch untested.
    printf 'nothing:\n    # just %s in a comment must not match\n    echo hi\n' link > "$tmp/empty"
    if out=$(check "$tmp/empty" 2>&1); then
        echo "ERROR: lint-just did not fire when the pattern matched nothing" >&2
        exit 1
    fi
    if ! grep -q 'the pattern is broken' <<<"$out"; then
        echo "ERROR: empty-match case did not come from the empty-match guard:" >&2
        echo "$out" >&2
        exit 1
    fi
    echo "lint-just empty-match detection OK"

# Bootstrap this machine: apps, dotfiles, runtimes, hooks, tools (idempotent)
setup:
    #!/usr/bin/env bash
    set -euo pipefail
    # Prerequisites (just does not exist before them): clone this repo
    # (+ dotfiles-private if used) and get `just`: bin/bootstrap-macos on a Mac,
    # bin/bootstrap-ubuntu on Linux and WSL, does all of it.
    cd "{{dotfiles_dir}}"

    # 0. Stop before installing anything when a hand-made ~/.config/mise is in
    #    the way: step 3 could not link the tools a new shell reads.
    {{ quote(just_executable()) }} --justfile {{ quote(justfile()) }} _mise-global-link check

    # 1. macOS apps, install only (`just update` upgrades). The private
    #    companion owns the Brewfile and its profile; `mac-app` skips when the
    #    companion is absent. Linux and WSL have no Homebrew: apt owns the
    #    system layer and mise every CLI tool.
    {{ quote(just_executable()) }} --justfile {{ quote(justfile()) }} mac-app install
    # Linux and WSL: setup runs without sudo, so it reports missing README
    #    step 3 apt packages instead of installing them. This runs before
    #    step 2 puts mise's `just` on PATH, so it calls the running `just`.
    if [[ "$(uname -s)" == Linux ]]; then
        {{ quote(just_executable()) }} --justfile {{ quote(justfile()) }} _linux-apt-base-warn
    fi

    # 2. The tools this repository's recipes run, from config/mise, verified
    #    against config/mise/mise.lock. Install mise first if the machine
    #    doesn't have it yet. Runs before `just link` because chezmoi itself
    #    comes from mise.
    if ! mise_bin=$({{ quote(just_executable()) }} --justfile {{ quote(justfile()) }} _mise-bin 2>/dev/null); then
        curl -fsSL https://mise.run | sh
        mise_bin=$({{ quote(just_executable()) }} --justfile {{ quote(justfile()) }} _mise-bin)
    fi
    # mise reads the tracked config directly, from /, so the lockfile and its
    #    sidecars beside it apply whatever ~/.config/mise holds, including
    #    nothing on a fresh machine. From a directory under $HOME, mise would
    #    also load ~/.config/mise/config.toml as a project config, without its
    #    lockfile.
    tracked_config="{{dotfiles_dir}}/config/mise/config.toml"
    (cd / && MISE_GLOBAL_CONFIG_FILE="$tracked_config" "$mise_bin" install --locked)
    # Later steps run chezmoi, roborev and the rest from these installs. The
    #    assignment keeps a failing `mise env` fatal: eval of an empty
    #    substitution would succeed.
    mise_env=$(cd / && MISE_GLOBAL_CONFIG_FILE="$tracked_config" "$mise_bin" env -s bash)
    eval "$mise_env"

    # 3. Refresh dotfiles through their manifest-declared owners. Called here
    #    rather than declared as a dependency because dependencies run before
    #    the recipe body, and chezmoi comes from mise in step 2.
    just link
    # Step 2 installed this checkout's pins, which only its recipes read. A
    #    new shell reads the global config. The private companion's installer
    #    links it during `just link`, so install its pins too; without the
    #    companion, link the deployed public checkout's. The
    #    assignment keeps a failing owner check fatal: inside [[ ]] its status
    #    would be ignored.
    just _mise-global-link install
    mise_owner=$(just _mise-global-owner)
    case "$mise_owner" in
        private) just _mise-private mise-install ;;
        public) just _mise-deployed-install ;;
        *)
            echo "setup: the private companion did not link ~/.config/mise/config.toml, so a new shell would find no mise tools; update the private checkout" >&2
            exit 1
            ;;
    esac

    # 4. Git hooks + review tooling.
    just git-hooks
    just _roborev-install-hook

    # 5. Tools that update through their own installer, owned by the private
    #    companion; `native` skips when the companion is absent.
    just native install

    # 6. Default editor associations, owned by the private companion; `mac-app`
    #    skips off macOS and when the companion is absent.
    just mac-app default-editor

# Link ~/.config/mise/{mise.lock,.mise,config.toml}, the global config a new
# shell reads, to the deployed public checkout's config/mise on a machine
# without the private companion. Where the companion checkout exists, its own
# installer links them during `just link` (and takes over the links made here),
# so `install` leaves them alone. `check` changes nothing. Both refuse, naming
# each entry, a file or link that neither checkout owns, such as the
# config.toml `mise use -g` writes: linking would lose it, and leaving it would
# hide the pinned tools. The config comes last, so an interrupted run never
# leaves a config without its lock.
[no-exit-message]
[private]
_mise-global-link action:
    #!/usr/bin/env bash
    set -euo pipefail
    action={{ quote(action) }}
    case "$action" in
        check | install) ;;
        *)
            echo "mise: the action must be check or install, got '$action'" >&2
            exit 1
            ;;
    esac
    directory="$HOME/.config/mise"
    public_source={{ quote(public_dir / "config/mise") }}
    private={{ quote(private_dir) }}
    # A trailing slash on a dangling link makes it read as absent, so drop it.
    while [[ "$private" == */ && "$private" != / ]]; do
        private=${private%/}
    done
    if ! companion=$({{ quote(just_executable()) }} --justfile {{ quote(justfile()) }} _path-state "$private"); then
        echo "mise: cannot tell whether the private companion exists at $private" >&2
        exit 1
    fi
    # A name still free: mv would put .mise inside an earlier .mise.bak.
    print_move_aside() {
        local aside="$1.bak"
        while [[ -e "$aside" || -L "$aside" ]]; do aside+=.bak; done
        printf '  mv %q %q\n' "$1" "$aside" >&2
    }
    for path in "$HOME/.config" "$directory"; do
        if [[ -L "$path" && ! -e "$path" ]]; then
            echo "mise: $path is a dangling link; repair or remove it, then rerun" >&2
            exit 1
        elif [[ -e "$path" && ! -d "$path" ]]; then
            echo "mise: $path is not a directory. Move it aside, then rerun:" >&2
            print_move_aside "$path"
            exit 1
        elif [[ -d "$path" && ! -x "$path" ]]; then
            # Its entries would all read as missing.
            echo "mise: cannot search $path; restore its permissions, then rerun" >&2
            exit 1
        elif [[ -L "$path" && "$companion" == present ]]; then
            echo "mise: $path is a link, which the private companion's installer refuses; replace it with a real directory, then rerun" >&2
            exit 1
        fi
    done
    # The spellings of the public copy the companion's installer takes over,
    # even when that copy is gone: resolve the nearest directory still there.
    existing="$public_source"
    gone=""
    while [[ ! -d "$existing" ]]; do
        gone="/${existing##*/}$gone"
        existing=$(dirname "$existing")
    done
    public_physical=$(cd "$existing" && pwd -P)$gone
    # Whether link text $1 named $2/config/mise/$3 before checkout $2 moved: it
    # ends in that checkout's directory name and the exact path, and _path-state
    # finds nothing at the checkout path it names. A path it cannot tell about
    # may still hold a checkout. The companion's installers apply the same test.
    moved_link() {
        local former="${1%"/config/mise/$3"}"
        [[ "$1" == /* && "$former" != "$1" && "$former" == */"${2##*/}" &&
            "$former/" != *"/../"* ]] &&
            [[ "$({{ quote(just_executable()) }} --justfile {{ quote(justfile()) }} _path-state "$former" 2>/dev/null)" == absent ]]
    }
    owner="$private"
    [[ "$companion" == present ]] || owner="${public_physical%/config/mise}"
    # The trailing x keeps a newline that ends the link text, which $() drops.
    stale_link() {
        local text
        [[ -L "$1" && ! -e "$1" ]] && text=$(readlink -n "$1" && printf x) &&
            moved_link "${text%x}" "$owner" "$2"
    }
    missing=()
    blocked=()
    # Links the companion's installer will replace: public ones, and its own
    # from before that checkout moved.
    taken_over=0
    for name in mise.lock .mise config.toml; do
        entry="$directory/$name"
        if [[ "$entry" -ef "$private/config/mise/$name" ]]; then
            continue
        elif [[ "$entry" -ef "$public_source/$name" ]]; then
            [[ "$companion" == absent ]] || taken_over=1
        elif [[ ! -e "$entry" && ! -L "$entry" ]]; then
            missing+=("$name")
        elif [[ "$companion" == present && ! -e "$entry" ]] &&
            target=$(readlink -n "$entry" && printf x) &&
            [[ "$target" == "$public_source/${name}x" || "$target" == "$public_physical/${name}x" ]]; then
            taken_over=1
        elif stale_link "$entry" "$name"; then
            if [[ "$companion" == present ]]; then taken_over=1; else missing+=("$name"); fi
        else
            blocked+=("$entry")
        fi
    done
    if (( ${#blocked[@]} > 0 )); then
        echo "mise: setup manages ~/.config/mise, but did not create what is there now. Move it aside, then rerun:" >&2
        for entry in "${blocked[@]}"; do
            print_move_aside "$entry"
        done
        exit 1
    fi
    if (( ${#missing[@]} > 0 || taken_over )); then
        parent="$directory"
        while [[ ! -d "$parent" ]]; do parent=$(dirname "$parent"); done
        if [[ ! -w "$parent" ]]; then
            echo "mise: cannot change links in $parent; make it writable, then rerun" >&2
            exit 1
        fi
    fi
    if [[ "$companion" == present ]] || (( ${#missing[@]} == 0 )); then
        exit 0
    fi
    # Before any link: a config without its lock would block the next run.
    for name in mise.lock .mise config.toml; do
        if [[ ! -e "$public_source/$name" ]]; then
            echo "mise: $public_source/$name is missing; restore the public checkout, then rerun" >&2
            exit 1
        fi
    done
    if [[ "$action" == check ]]; then
        exit 0
    fi
    if ! source_dir=$(cd "$public_source" && pwd -P); then
        echo "mise: no config/mise in the public checkout at $public_source" >&2
        exit 1
    fi
    mkdir -p "$directory"
    for name in "${missing[@]}"; do
        entry="$directory/$name"
        if stale_link "$entry" "$name"; then
            # Another process may replace the link after this look, so take it
            # aside and look again before dropping it.
            aside=$(mktemp -d "$directory/.moved-link.XXXXXX")
            mv "$entry" "$aside/$name"
            if ! stale_link "$aside/$name" "$name"; then
                echo "mise: $entry changed while setup replaced it; kept as $aside/$name" >&2
                exit 1
            fi
            rm -- "$aside/$name"
            rmdir "$aside"
        fi
        # -n: refuse a link to a directory that appeared, not link inside it.
        ln -sn "$source_dir/$name" "$entry"
    done
    for name in mise.lock .mise config.toml; do
        if [[ ! "$directory/$name" -ef "$public_source/$name" ]]; then
            echo "mise: $directory/$name does not resolve to $public_source/$name" >&2
            exit 1
        fi
    done
    echo "mise: linked ~/.config/mise to $source_dir"

# Install the pins of the deployed public checkout, which a new shell uses on a
# machine without the private companion. Setup installed the pins of the
# checkout running it, which differ in a linked worktree.
[private]
_mise-deployed-install:
    #!/usr/bin/env bash
    set -euo pipefail
    mise_bin=$({{ quote(just_executable()) }} --justfile {{ quote(justfile()) }} _mise-bin)
    if ! deployed=$(cd {{ quote(public_dir / "config/mise") }} && pwd -P); then
        echo "mise: no config/mise in the public checkout at "{{ quote(public_dir) }} >&2
        exit 1
    fi
    deployed+=/config.toml
    if [[ ! "$deployed" -ef {{ quote(dotfiles_dir / "config/mise/config.toml") }} ]]; then
        (cd / && MISE_GLOBAL_CONFIG_FILE="$deployed" "$mise_bin" install --locked)
    fi
    echo "setup: a new shell uses the mise tools pinned in $deployed"

# Print who owns the global mise config: `private` when
# ~/.config/mise/config.toml is a link resolving to the private companion's
# config/mise/config.toml, `public` when it resolves to the deployed public
# checkout's on a machine without the companion, else `none`, which covers no
# config yet and a config someone else provides. Three states fail instead: a
# link that resolves nowhere, whose owner cannot be told, a link into the
# public checkout beside a companion checkout, whose installer moves it during
# `just link`, and a link into another checkout running this recipe, such as a
# linked worktree that will be removed.
[private]
_mise-global-owner:
    #!/usr/bin/env bash
    set -euo pipefail
    config="$HOME/.config/mise/config.toml"
    private_dir={{ quote(private_dir) }}
    private_config="$private_dir/config/mise/config.toml"
    public_config={{ quote(public_dir / "config/mise/config.toml") }}
    running_config={{ quote(dotfiles_dir / "config/mise/config.toml") }}
    # The file itself, ~/.config/mise or ~/.config can be the dangling link;
    #    under a dangling directory link, config.toml is not a link at all.
    for path in "$config" "$HOME/.config/mise" "$HOME/.config"; do
        if [[ -L "$path" && ! -e "$path" ]]; then
            echo "mise: $path is a dangling link; if a checkout moved, run bin/repair-links, else repair or remove it, then rerun" >&2
            exit 1
        fi
    done
    # -ef without -L: a link on ~/.config/mise itself leaves config.toml a
    #    regular file inside the linked directory.
    if [[ "$config" -ef "$public_config" && ! -e "$private_dir" && ! -L "$private_dir" ]]; then
        echo public
        exit 0
    fi
    if [[ "$config" -ef "$public_config" || "$config" -ef "$running_config" ]]; then
        # Name the link to remove: ~/.config/mise itself, or the files in it.
        link_hint="the links in ~/.config/mise"
        if [[ -L "$HOME/.config/mise" ]]; then
            link_hint="the ~/.config/mise link"
        fi
        echo "mise: $config links into this checkout, but the private companion or the deployed checkout should own it; run just link with the private companion at $private_dir, or remove $link_hint and run just setup" >&2
        exit 1
    fi
    if [[ "$config" -ef "$private_config" ]]; then
        echo private
    else
        echo none
    fi

# Run one of the private companion's mise recipes, for a machine where
# _mise-global-owner says it owns the global config. Unlike linux-app this
# never skips: the live config is the private one, and skipping would leave
# the tools a new shell reads uninstalled or outdated without a word.
[private]
_mise-private recipe:
    #!/usr/bin/env bash
    set -euo pipefail
    recipe={{ quote(recipe) }}
    justfile={{ quote(private_dir / "justfile") }}
    if ! recipes=$({{ quote(just_executable()) }} --justfile "$justfile" --summary); then
        echo "mise: cannot list the recipes in $justfile" >&2
        exit 1
    fi
    if [[ " $recipes " != *" $recipe "* ]]; then
        echo "mise: $justfile has no $recipe recipe; update the private checkout" >&2
        exit 1
    fi
    exec {{ quote(just_executable()) }} --justfile "$justfile" "$recipe"

[doc("Wire the tracked Git hooks in this checkout or worktree")]
git-hooks:
    git config --local core.hooksPath .githooks
    @echo "Git hooks wired for this checkout"

# Install roborev's hooks without dirtying the tracked pre-push.
# `roborev install-hook` bakes the local binary path into its block, so it
# swaps the tracked `ROBOREV="/opt/homebrew/bin/roborev"` line for a
# machine-specific path, such as the mise shim under $HOME. roborev now comes
# from mise, so the tracked path no longer exists on any platform, and
# the block falls back to `command -v roborev`. The tracked line therefore
# works everywhere and keeps home paths out of the repo. Restore it only
# when pre-push was clean beforehand and that one line is the whole change; any
# other diff (a new block version, your own edits) is left for review.
_roborev-install-hook repo=justfile_directory():
    #!/usr/bin/env bash
    set -euo pipefail
    repo={{ quote(repo) }}
    hook=.githooks/pre-push
    command -v roborev >/dev/null 2>&1 || exit 0
    # Exit 0 means unchanged, 1 means changed; anything else is a Git failure.
    hook_state() {
        local rc=0
        git -C "$repo" diff --quiet HEAD -- "$hook" || rc=$?
        case $rc in
            0) echo clean ;;
            1) echo changed ;;
            *) echo "cannot inspect $hook (git diff exit $rc)" >&2; return 1 ;;
        esac
    }
    before=$(hook_state)
    (cd "$repo" && roborev install-hook)
    after=$(hook_state)
    [[ "$after" == clean ]] && exit 0
    if [[ "$before" != clean ]]; then
        echo "$hook had local changes before roborev install-hook; left as is" >&2
        exit 0
    fi
    diff=$(git -C "$repo" diff --no-color --unified=0 HEAD -- "$hook")
    path_line='^ROBOREV="[^"]*"$'
    removed=0 added=0 other=0
    while IFS= read -r line; do
        case $line in
            "--- a/$hook" | "+++ b/$hook") ;;
            -*) if [[ "${line#-}" =~ $path_line ]]; then removed=$((removed + 1)); else other=1; fi ;;
            +*) if [[ "${line#+}" =~ $path_line ]]; then added=$((added + 1)); else other=1; fi ;;
        esac
    done <<<"$diff"
    if (( removed == 1 && added == 1 && other == 0 )); then
        git -C "$repo" restore --source=HEAD -- "$hook"
        echo "Kept the tracked roborev path in $hook (the hook falls back to command -v roborev)"
    else
        echo "roborev install-hook changed $hook beyond its binary path; review the diff and commit the new block" >&2
    fi

# Run this after editing managed config. The operator validates public/private
# ownership in isolation, applies the public and private chezmoi sources without
# force, and runs the private dedicated owners when that checkout exists. Both
# apply passes must finish settled. An absent private repo is skipped, not fatal.
#
# Must be run from this checkout: `~/.justfile` is a symlink to the PRIVATE
# repo's justfile, so `just link` from $HOME resolves there and fails with an
# unknown-recipe error. The [doc] attribute carries the summary because `just
# --list` would otherwise show only the last line of this comment.
[doc("Refresh dotfiles through their manifest-declared owners")]
link:
    {{ python }} bin/chezmoi-cutover link --public-dir {{quote(public_dir)}} --private-dir {{quote(private_dir)}}

# Lint shell scripts with ShellCheck.
#
# Rationale lives here rather than in the body: this is a LINEWISE recipe, so
# every indented line — comments included — is echoed and handed to a shell.
[doc("Lint shell scripts with ShellCheck")]
lint-shell:
    shellcheck --severity=warning bin/op-ssh-sign bin/wsl/op bin/bootstrap-macos bin/bootstrap-ubuntu bin/repair-links bin/wsl-github-ssh
    shellcheck --severity=warning tests/check-chezmoi-targets tests/test-chezmoi-canary tests/test-local-gate tests/test-adopt-new-history tests/test-op-wsl tests/test-wsl-github-ssh tests/run-linux-acceptance.sh tests/build-setup-acceptance-image.sh tests/run-mise-linux.sh tests/run-zsh-linux.sh
    shellcheck --severity=warning .githooks/pre-commit .githooks/pre-push .githooks/ci-attest .githooks/ci-publish .githooks/adopt-new-history .githooks/lib/*.sh
    shellcheck --severity=warning --shell=bash --exclude={{zsh_excludes}} zshenv zprofile zshrc zsh/zaliases zsh/zcompletion zsh/functions/*

# Lint markdown files
lint-markdown:
    markdownlint-cli2

# Reject duplicate subheadings within any CHANGELOG date section
lint-changelog:
    #!/usr/bin/env bash
    set -euo pipefail
    check_changelog() {
        awk '
            /^## \[/ { section=$0; delete seen; next }
            /^### / {
                heading = substr($0, 5)
                if (heading in seen) {
                    printf "ERROR: duplicate \"### %s\" under \"%s\" at lines %d and %d\n", heading, section, seen[heading], NR > "/dev/stderr"
                    errors++
                } else {
                    seen[heading] = NR
                }
            }
            END { exit (errors > 0 ? 1 : 0) }
        ' "$1"
    }
    check_unreleased_empty() {
        awk '
            /^## \[Unreleased\]/ { in_unreleased=1; next }
            /^## \[/ { in_unreleased=0; next }
            in_unreleased && /^- / {
                printf "ERROR: bullet entry under [Unreleased] at line %d — use a date heading instead\n", NR > "/dev/stderr"
                errors++
            }
            END { exit (errors > 0 ? 1 : 0) }
        ' "$1"
    }
    check_changelog CHANGELOG.md
    check_unreleased_empty CHANGELOG.md
    # Negative fixture: a planted duplicate must fire the guard
    tmp=$(mktemp "${TMPDIR:-/tmp}/lint-changelog.XXXXXX")
    trap 'rm -f -- "${tmp:-}"' EXIT
    printf '## [Unreleased]\n### Added\nentry\n### Added\ndup\n' > "$tmp"
    if check_changelog "$tmp" 2>/dev/null; then
        echo "ERROR: lint-changelog negative fixture did not fire on a planted duplicate" >&2
        exit 1
    fi
    echo "lint-changelog negative fixture OK"
    # Negative fixture: a bullet under [Unreleased] must fire the guard
    printf '## [Unreleased]\n### Fixed\n- stale entry\n## [2026-01-01]\n' > "$tmp"
    if check_unreleased_empty "$tmp" 2>/dev/null; then
        echo "ERROR: lint-changelog unreleased-empty fixture did not fire on a bullet" >&2
        exit 1
    fi
    echo "lint-changelog unreleased-empty fixture OK"
    echo "lint-changelog OK"

# Validate mise config, and check that mise reads the tracked config as locked
# to its lock for the global scope only: installs then never rewrite
# config/mise/mise.lock. MISE_LOCKED and MISE_LOCKED_SCOPES are dropped so an
# override in the caller's environment cannot hide a missing setting. Then it
# proves both behaviours on a copy of the config and lock, using the pinned
# Python, which it requires installed so nothing is downloaded: a plain install
# leaves a lock missing another platform's Python entry byte-identical (the
# default mode writes that entry back), and a project pinning Python still
# resolves it with no project lock (a locked project scope refuses it).
lint-mise:
    #!/usr/bin/env bash
    set -euo pipefail
    mise config ls
    mise_bin=$({{ quote(just_executable()) }} --justfile {{ quote(justfile()) }} _mise-bin)
    config={{ quote(dotfiles_dir / "config/mise/config.toml") }}
    read_setting() { (cd / && env -u MISE_LOCKED -u MISE_LOCKED_SCOPES MISE_GLOBAL_CONFIG_FILE="$config" "$mise_bin" settings get "$1"); }
    locked=$(read_setting locked)
    scopes=$(read_setting locked_scopes)
    if [[ "$locked" != true || "$scopes" != '["global"]' ]]; then
        echo "lint-mise: $config must set locked = true and locked_scopes = [\"global\"]; mise reads locked=$locked locked_scopes=$scopes" >&2
        exit 1
    fi
    # The TOML-aware pin reader, run through _python, which first fails with
    # the 'run just setup' remedy when the pinned Python is not installed, so
    # the probes below never download one. Any valid spelling of the pin works.
    pin_entry=$({{ python }} {{ quote(dotfiles_dir / "tests/mise_python_pin.py") }} "$config" {{ quote(dotfiles_dir / "config/mise/mise.lock") }})
    pin=${pin_entry%%$'\n'*}
    if [[ -z "$pin" ]]; then
        echo "lint-mise: could not read the python pin from $config" >&2
        exit 1
    fi
    work=$(mktemp -d)
    trap 'rm -rf -- "$work"' EXIT
    cp "$config" {{ quote(dotfiles_dir / "config/mise/mise.lock") }} "$work/"
    case "$(uname -s)-$(uname -m)" in
        Linux-aarch64 | Linux-arm64) other=linux-x64 ;;
        *) other=linux-arm64 ;;
    esac
    header="[tools.python.\"platforms.$other\"]"
    awk -v header="$header" '$0 == header { skip = 1 } skip && /^$/ { skip = 0; next } !skip' "$work/mise.lock" > "$work/trimmed"
    if grep -qxF "$header" "$work/trimmed" || ! grep -qxF "$header" "$work/mise.lock"; then
        echo "lint-mise: could not remove $header from the lock copy" >&2
        exit 1
    fi
    mv "$work/trimmed" "$work/mise.lock"
    cp "$work/mise.lock" "$work/expected"
    in_copy() { env -u MISE_LOCKED -u MISE_LOCKED_SCOPES -u MISE_PYTHON_VERSION MISE_GLOBAL_CONFIG_FILE="$work/config.toml" "$mise_bin" "$@"; }
    (cd / && in_copy install python) >/dev/null
    if ! cmp -s "$work/expected" "$work/mise.lock"; then
        echo "lint-mise: a plain mise install rewrote the lock; installs must leave it unchanged" >&2
        exit 1
    fi
    mkdir "$work/project"
    printf '[tools]\npython = "%s"\n' "$pin" > "$work/project/mise.toml"
    if ! (cd "$work/project" && MISE_TRUSTED_CONFIG_PATHS="$work/project" in_copy which python) >/dev/null; then
        echo "lint-mise: a project pinning python $pin no longer resolves; locked mode must cover the global scope only" >&2
        exit 1
    fi
    echo "lint-mise: installs resolve from the lock and leave it unchanged; project tools stay unlocked"

# Reject secret-shaped content in the mise config. `just update-mise` writes
# this tracked, public file directly, and a machine whose
# ~/.config/mise/config.toml still links here has `mise use`, `mise settings
# set` and `mise upgrade --bump` edit it in place too. Tool pins are fine, but
# an `[env]` table or a credential-shaped key would be committed to a public
# repo by a tool the operator never asked to review. Blocked outright rather
# than reviewed by eye, per claude/rules/public-repo-hygiene.md: the operator
# should not have to notice.
#
# The fixtures below are not decorative. A detector whose only evidence is a
# clean run on a clean file is indistinguishable from a dead one, so each
# planted secret must be caught AND each legitimate line must survive. Every
# literal-token arm of the pattern carries its own probe, because a per-arm
# typo is invisible to a probe that another arm happens to catch: review 177
# found `github_pat_` and `xoxb-` unprobed while both still worked, which is
# the state a later edit turns into a silent hole. The `desk-` line is a near
# miss for the OpenAI-key arm, which is anchored to a length: the arm matches
# nothing in `desk-release`, but an unanchored `sk-` would.
lint-mise-config-hygiene:
    #!/usr/bin/env bash
    set -euo pipefail
    config="config/mise/config.toml"
    [[ -f "$config" ]] || { echo "ERROR: missing $config" >&2; exit 1; }

    pattern='^[[:space:]]*\[env([].]|$)|^[[:space:]]*[A-Za-z0-9_]*(token|secret|password|passwd|credential|api_?key)[A-Za-z0-9_]*[[:space:]]*=|ghp_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{16,}|sk-[A-Za-z0-9]{16,}|AKIA[A-Z0-9]{12,}|xoxb-[A-Za-z0-9-]{10,}'

    # Redirect to /dev/null rather than using `grep -q`: under `set -o pipefail`
    # an early-exiting consumer SIGPIPEs the producer and inverts the verdict
    # (see claude/rules/shell.md). Here the input is a file, not a pipe, but the
    # habit is what keeps the next edit safe.
    scan() { grep -niE "$pattern" "$1" > /dev/null; }

    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT

    # Every planted secret must be caught.
    caught=0
    while IFS= read -r probe; do
        [[ -n "$probe" ]] || continue
        printf '%s\n' "$probe" > "$tmp/probe.toml"
        if ! scan "$tmp/probe.toml"; then
            echo "ERROR: mise hygiene guard missed a planted secret: $probe" >&2
            exit 1
        fi
        caught=$((caught + 1))
    done <<'PROBES'
    [env]
    [env.PATH]
    GITHUB_TOKEN = "x"
    api_key = "y"
    MY_SECRET="z"
    x = "ghp_abcdefghijklmnopqrst"
    k = "sk-abcdefghijklmnopqrstuvwx"
    a = "AKIAABCDEFGHIJKLMN"
    t = "github_pat_abcdefghijklmnopq"
    s = "xoxb-1234567890abc"
    PROBES
    [[ "$caught" -eq 10 ]] || { echo "ERROR: expected 10 planted secrets, scanned $caught" >&2; exit 1; }

    # Every legitimate line must survive, or the guard blocks real config.
    survived=0
    while IFS= read -r probe; do
        [[ -n "$probe" ]] || continue
        printf '%s\n' "$probe" > "$tmp/probe.toml"
        if scan "$tmp/probe.toml"; then
            echo "ERROR: mise hygiene guard false-positived on: $probe" >&2
            exit 1
        fi
        survived=$((survived + 1))
    done <<'ALLOWED'
    tool = { url = "https://x/desk-release.zip" }
    trusted_config_paths = ["~/Workspace/tgautier"]
    node = "26"
    not_found_auto_install = true
    ALLOWED
    [[ "$survived" -eq 4 ]] || { echo "ERROR: expected 4 allowed lines, scanned $survived" >&2; exit 1; }

    # The real file, last: the fixtures above prove the verdict means something.
    if scan "$config"; then
        echo "ERROR: secret-shaped content in $config, which is a PUBLIC tracked file:" >&2
        grep -niE "$pattern" "$config" >&2
        echo "Route the value to dotfiles-private instead. See claude/rules/public-repo-hygiene.md." >&2
        exit 1
    fi
    echo "mise config hygiene OK ($caught planted secrets caught, $survived allowed lines survived)"

# Update everything: apt and the private Linux apps, mise, the Mac apps, then
# the tools that update through their own installer. The private
# mac-app-update ends by listing the auto-updating apps the earlier steps left
# behind; `native update` runs after it because a vendor outage that fails it
# must not stop the Mac apps from updating.
update: update-apt linux-app update-mise (mac-app "update") (native "update")

# Resolve through symlink so this works when just finds ~/.justfile
dotfiles_dir := parent_directory(canonicalize(justfile()))

# Companion repo paths. Anchor them to $HOME rather than deriving them from
# dotfiles_dir. Inside a nested worktree, dotfiles_dir points at the worktree;
# its sibling is not the configured private checkout.
#
# DOTFILES_DIR / DOTFILES_PRIVATE_DIR are the shared contract with the stale
# symlink scanner (_scan-stale-symlinks).
# An empty value means the default, as in
# tests/private_chezmoi_bridge.py, never the current directory. A relative one
# becomes absolute here, so links and other tools never get a relative path.
public_dir := if env("DOTFILES_DIR", "") == "" { env("HOME") / "Workspace/tgautier/dotfiles" } else if env("DOTFILES_DIR", "") =~ '^/' { env("DOTFILES_DIR", "") } else { absolute_path(env("DOTFILES_DIR", "")) }
private_dir := if env("DOTFILES_PRIVATE_DIR", "") == "" { env("HOME") / "Workspace/tgautier/dotfiles-private" } else if env("DOTFILES_PRIVATE_DIR", "") =~ '^/' { env("DOTFILES_PRIVATE_DIR", "") } else { absolute_path(env("DOTFILES_PRIVATE_DIR", "")) }

# Install any missing README step 3 packages, then upgrade apt packages, the
# 1Password and Docker repos included (no-op off Linux). linux-apt-base runs
# `apt-get update` first.
[doc("Install missing base apt packages, then upgrade apt packages (no-op off Linux)")]
update-apt:
    #!/usr/bin/env bash
    set -euo pipefail
    [[ "$(uname -s)" == Linux ]] || exit 0
    {{ quote(just_executable()) }} --justfile {{ quote(justfile()) }} linux-apt-base
    sudo apt-get upgrade -y

# Read-only: list the pinned tools with newer releases, for this checkout's
# config/mise/config.toml, from / like update-mise. MISE_LOCKED=0 because the
# config's locked mode limits `outdated` to the lock's versions, so it would
# report every tool up to date. It exits 0 whether or not tools are outdated.
[doc("List pinned mise tools with newer releases, without changing anything")]
mise-outdated:
    #!/usr/bin/env bash
    set -euo pipefail
    mise_bin=$({{ quote(just_executable()) }} --justfile {{ quote(justfile()) }} _mise-bin)
    config={{ quote(dotfiles_dir / "config/mise/config.toml") }}
    (cd / && MISE_LOCKED=0 MISE_GLOBAL_CONFIG_FILE="$config" "$mise_bin" outdated)

# `just setup` installs mise once through mise.run and never updates it, so
# the binary itself is updated here before the tools it manages. roborev is
# excluded from the bump: a new global version restarts the daemon that every
# project's roborev shares, so its pin moves only by a deliberate edit that
# matches the project pins. ruff and ty are excluded too: they gate this
# repository's Python, ruff.toml's required-version must match the ruff pin,
# and a new release of either can add findings, so they move by a deliberate
# edit.
# `--exclude` takes one tool per flag, spelled as its config key (the full
# backend name for roborev); a bare `roborev`, a comma list, or a backend name
# for a tool keyed by its short name is silently ignored. The upgrade runs with
# MISE_LOCKED=0, like `mise-outdated`: under the config's locked mode it sees
# only the locked versions and reports everything up to date. An upgrade
# records only this machine's platform in config/mise/mise.lock, so
# `mise-lock` then refreshes every platform the lockfile covers; commit both
# files together.
# A locked install runs before the upgrade, so a pin bumped and committed on
# another machine is already installed from its committed lock entry when the
# upgrade starts. Installed by the unlocked upgrade instead, its lock entry for
# this machine's platform is rewritten, and the update leaves
# config/mise/mise.lock modified although it bumped nothing. The install fails
# on a pin the lockfile does not hold: run `just mise-lock` after editing a pin
# by hand.
# All three act on this checkout's config/mise/config.toml from /, like `just
# setup`: under $HOME mise would also load the deployed config as a project
# config, so a linked worktree would bump against the deployed pins. This
# checkout's config pins only the tools its recipes run. The pins a new
# shell reads come from the global config: where the private companion owns
# it, its mise-update then upgrades, locks and installs them; where setup
# linked it to this checkout, the bump above already covers it; any other
# config is left alone. The owner is checked first, so a link that should have
# moved to the companion stops the update before anything changes. The [doc]
# attribute carries the summary for `just --list`.
[doc("Update mise and this repository's mise pins except roborev, ruff, and ty, then the private companion's")]
update-mise:
    #!/usr/bin/env bash
    set -euo pipefail
    mise_bin=$({{ quote(just_executable()) }} --justfile {{ quote(justfile()) }} _mise-bin)
    config={{ quote(dotfiles_dir / "config/mise/config.toml") }}
    owner=$({{ quote(just_executable()) }} --justfile {{ quote(justfile()) }} _mise-global-owner)
    "$mise_bin" self-update --yes
    # For a pin the lockfile does not hold, mise's own hint points away from
    # mise-lock, which owns the lockfile here. The pointer is a condition, not
    # a diagnosis: the install can also fail on a download or a checksum.
    status=0
    (cd / && MISE_GLOBAL_CONFIG_FILE="$config" "$mise_bin" install --locked) || status=$?
    if [[ "$status" -ne 0 ]]; then
        echo "update-mise: the locked install failed. If a pin was edited by hand, run 'just mise-lock', then rerun." >&2
        exit "$status"
    fi
    {{ quote(just_executable()) }} --justfile {{ quote(justfile()) }} mise-outdated
    (cd / && MISE_LOCKED=0 MISE_GLOBAL_CONFIG_FILE="$config" "$mise_bin" upgrade --bump --exclude github:kenn-io/roborev --exclude ruff --exclude ty)
    {{ quote(just_executable()) }} --justfile {{ quote(justfile()) }} mise-lock
    case "$owner" in
        private) {{ quote(just_executable()) }} --justfile {{ quote(justfile()) }} _mise-private mise-update ;;
        public)
            deployed={{ quote(public_dir / "config/mise/config.toml") }}
            if [[ "$config" -ef "$deployed" ]]; then
                echo "update-mise: a new shell uses the mise tools this checkout pins"
            else
                echo "update-mise: only this checkout's pins were updated; a new shell uses those in $deployed. Run 'just update-mise' from that checkout to update them" >&2
            fi
            ;;
        *) echo "update-mise: ~/.config/mise/config.toml is missing or not one setup made; no machine-wide mise tools were updated. Run 'just setup' to link it" >&2 ;;
    esac

# Refresh this checkout's config/mise/mise.lock for every pinned tool on the
# platforms lockfile_platforms names in config/mise/config.toml, without
# changing any pin, then prove that a second pass would change nothing. Run it
# after editing a pin by hand and commit both files together. It runs from / so a project's own mise config cannot add
# tools to the global lock, and names this checkout's config so a linked
# worktree locks its own pins rather than the deployed checkout's.
mise-lock:
    #!/usr/bin/env bash
    set -euo pipefail
    mise_bin=$({{ quote(just_executable()) }} --justfile {{ quote(justfile()) }} _mise-bin)
    export MISE_GLOBAL_CONFIG_FILE={{ quote(dotfiles_dir / "config/mise/config.toml") }}
    cd /
    "$mise_bin" lock --global
    pending=$("$mise_bin" lock --global --dry-run --json)
    if [[ "$pending" != "[]" ]]; then
        printf 'mise-lock: the lockfile still has pending changes:\n%s\n' "$pending" >&2
        exit 1
    fi
    echo "mise-lock: config/mise/mise.lock covers every pin"

# Print the mise executable: the one on PATH, else the ~/.local/bin copy the
# mise.run installer writes. Only login shells get ~/.local/bin on PATH
# (zprofile), so recipes run from `zsh -c`, launchd or cron rely on the
# fallback. Fails with a remedy when neither exists. The path printed is
# absolute: zshenv puts the relative ./bin first on PATH, and callers run the
# result after `cd /`.
[private]
_mise-bin:
    #!/usr/bin/env bash
    set -euo pipefail
    if mise_bin=$(command -v mise); then
        [[ "$mise_bin" == /* ]] || mise_bin="$PWD/$mise_bin"
        printf '%s\n' "$mise_bin"
    elif [[ -x "${HOME}/.local/bin/mise" ]]; then
        printf '%s\n' "${HOME}/.local/bin/mise"
    else
        echo "mise not found on PATH or at ~/.local/bin/mise; run 'just setup' to install it" >&2
        exit 1
    fi

# Run the Python that config/mise/config.toml pins, with the arguments given.
# mise reads the tracked config from /, as `just setup` does, so a project
# config under the caller's directory cannot select another version, and
# MISE_PYTHON_VERSION, which would override the pin, is cleared. Fails with a
# remedy when that version is not installed.
[no-exit-message]
[positional-arguments]
[private]
_python *args:
    #!/usr/bin/env bash
    set -euo pipefail
    mise_bin=$({{ quote(just_executable()) }} --justfile {{ quote(justfile()) }} _mise-bin)
    tracked_config={{ quote(dotfiles_dir / "config/mise/config.toml") }}
    unset MISE_PYTHON_VERSION
    if ! interpreter=$(cd / && MISE_GLOBAL_CONFIG_FILE="$tracked_config" "$mise_bin" which python3) ||
        [[ "$interpreter" != /* || ! -x "$interpreter" ]]; then
        echo "_python: the Python pinned in $tracked_config is not installed; run 'just setup'" >&2
        exit 1
    fi
    exec "$interpreter" "$@"

# Exercise `_scan-stale-symlinks` against a fixture tree. The recipe it tests
# ends in `rm` (via `cleanup-symlinks`), so both halves of the union predicate
# and — critically — the SURVIVAL case get pinned: a broken symlink that points
# nowhere near a dotfiles checkout must NOT be reported. A deletion test without
# a survival case only proves the sweeper deletes something.
#
# Each case re-invokes `just` as a subprocess because public_dir/private_dir are
# `env()` variables resolved at justfile load, so varying them requires a fresh
# process rather than an in-recipe assignment.
[doc("Test the stale-symlink scanner against fixtures (positive and negative)")]
lint-cleanup-symlinks:
    #!/usr/bin/env -S zsh -f
    # -f skips ~/.zshenv, which rebuilds PATH and would drop the pinned tools
    # the gate put first, so the bare just and jq below would reach mise shims.
    set -eu
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    fake_home="$tmp/home"
    # An override whose basename is deliberately NOT `dotfiles*`, which is the
    # case the segment predicate alone cannot see.
    override="$tmp/dots-private"
    mkdir -p "$fake_home" "$override" "$tmp/public"

    # 1. broken link into the override checkout -> prefix predicate must fire
    ln -s "$override/zshrc" "$fake_home/.zshrc"
    # 2. broken link into a FORMER checkout path -> segment predicate must fire.
    #    Nothing configured points here; only `*/dotfiles/*` matches it.
    ln -s "$tmp/former/checkout/dotfiles/gitconfig" "$fake_home/.gitconfig"
    # 3. an unrelated broken link -> must SURVIVE (the boundary case)
    ln -s "$tmp/somewhere-else/thing" "$fake_home/.unrelated"

    scan() {
        DOTFILES_DIR="$tmp/public" DOTFILES_PRIVATE_DIR="$1" \
            CLEANUP_HOME="$fake_home" just _scan-stale-symlinks
    }

    assert_scan() {
        local label=$1 out=$2
        if ! grep -q '/.zshrc ->' <<<"$out"; then
            echo "ERROR [$label]: prefix predicate missed a link into a non-dotfiles-named override" >&2
            echo "$out" >&2; exit 1
        fi
        if ! grep -q '/.gitconfig ->' <<<"$out"; then
            echo "ERROR [$label]: segment predicate missed a link into a former checkout path" >&2
            echo "$out" >&2; exit 1
        fi
        if grep -q '/.unrelated ->' <<<"$out"; then
            echo "ERROR [$label]: swept an unrelated broken symlink — the survival case failed" >&2
            echo "$out" >&2; exit 1
        fi
    }

    assert_scan "plain override" "$(scan "$override")"
    # Shell completion appends a trailing slash routinely; `:a` must absorb it,
    # or the derived prefix becomes `…//*` and matches no single-slash target.
    assert_scan "trailing-slash override" "$(scan "$override/")"

    # Both checkouts have a bin/, so ~/.bin is one directory reached twice. A
    # link listed twice makes cleanup-symlinks fail on its second `rm`.
    mkdir -p "$fake_home/.bin" "$override/bin" "$tmp/public/bin"
    ln -s "$override/bin/tool" "$fake_home/.bin/tool"
    out=$(scan "$override")
    count=$(grep -c '/.bin/tool ->' <<<"$out") || true
    if [[ "$count" != 1 ]]; then
        echo "ERROR: a link in a directory both checkouts have was listed $count times, not once" >&2
        echo "$out" >&2; exit 1
    fi

    # An absent configured dir must be a no-op, not fatal. Dropping `(N)` from
    # the repos glob
    # makes zsh abort the scan with "no matches found" instead, which this case
    # catches: the scan must still run, still fire the segment predicate, and
    # still spare the unrelated link.
    out=$(scan "$tmp/nonexistent-private")
    if ! grep -q '/.gitconfig ->' <<<"$out"; then
        echo "ERROR: an absent configured dir broke the scan or the segment predicate" >&2
        echo "$out" >&2; exit 1
    fi
    if grep -q '/.unrelated ->' <<<"$out"; then
        echo "ERROR: an absent configured dir widened the predicate past the survival case" >&2
        echo "$out" >&2; exit 1
    fi
    # The sweep half can't be driven against a fixture tree — it deliberately
    # refuses CLEANUP_HOME so nothing can redirect its `rm`. So bind the
    # assertion to `cleanup-symlinks`' ACTUAL body instead: the two behaviour
    # cases below would otherwise only prove a fact about zsh expansion, leaving
    # a weakened `%%` in the real recipe green. Same convention as `lint-just`'s
    # `check()` — exercise the real logic, never a copy of it.
    #
    # Comment lines are stripped first so the match can't be satisfied by a
    # comment that merely mentions the expansion.
    body=$(just --dump --dump-format json \
              | jq -r '.recipes["cleanup-symlinks"].body | flatten | .[]' \
              | grep -vE '^[[:space:]]*#')
    if ! grep -qF 'link="${entry%% ->*}"' <<<"$body"; then
        echo "ERROR: cleanup-symlinks no longer extracts the link with \${entry%% ->*}." >&2
        echo "       A single % strips the SHORTEST match, so a target containing ' -> '" >&2
        echo "       would feed rm a path that does not exist. Update this lint only if" >&2
        echo "       the replacement is equivalent." >&2
        exit 1
    fi
    extract() { local entry=$1; printf '%s' "${entry%% ->*}"; }
    got=$(extract "$fake_home/.zshrc -> $override/zshrc")
    if [[ "$got" != "$fake_home/.zshrc" ]]; then
        echo "ERROR: link extraction returned '$got'" >&2; exit 1
    fi
    # A target may itself contain ' -> ' (a link to a link's printed form).
    # `%%` strips the LONGEST match, so the link must survive intact; `%` would
    # have kept part of the target and fed `rm` a path that does not exist.
    got=$(extract "$fake_home/.zshrc -> $override/a -> b")
    if [[ "$got" != "$fake_home/.zshrc" ]]; then
        echo "ERROR: link extraction broke on a target containing ' -> ': '$got'" >&2; exit 1
    fi
    echo "cleanup-symlinks scanner OK (union predicate, trailing slash, shared dir, absent dir, survival case, link parsing)"

# Print every stale symlink (broken, and pointing into a dotfiles checkout) as
# a `link -> target` line. No removal — `cleanup-symlinks` owns that, so this
# recipe is safe to drive from the fixtures in `lint-cleanup-symlinks`.
#
# CLEANUP_HOME overrides the tree to scan (default $HOME). It is honoured HERE
# ONLY, never by `cleanup-symlinks`: a stray export must not be able to redirect
# an `rm` into an unexpected tree.
#
# The predicate is a UNION of two matches, because neither subsumes the other:
#
#   1. Basename-segment match on the literal `dotfiles` / `dotfiles-private`
#      path components. After a checkout is moved or renamed the leftover
#      symlinks still name the OLD path — which is
#      the main thing a stale sweeper is for. A prefix built from the CURRENT
#      paths cannot see those, and setting the override to the new location
#      does not help, because the stale targets name the old one.
#   2. Prefix match against the configured dirs, which is what catches a
#      checkout whose basename is not `dotfiles*` at all (DOTFILES_PRIVATE_DIR
#      pointed at e.g. ~/dev/dots-private).
#
# An earlier version replaced (1) with (2) and lost the moved-checkout case;
# this keeps both.
[doc("Print stale $HOME symlinks pointing into a dotfiles checkout (no removal)")]
_scan-stale-symlinks:
    #!/usr/bin/env -S zsh -f
    # -f for the same reason as lint-cleanup-symlinks: keep the caller's PATH.
    set -u
    scan_home="${CLEANUP_HOME:-$HOME}"

    # `:a` absolutises and cleans, so a trailing slash (shell completion adds
    # one routinely), a doubled slash, or a `..` segment can't produce a prefix
    # that matches nothing while glob-based discovery still succeeds. NOT `:A`,
    # which also resolves symlinks: targets were recorded as whatever DOTFILES_DIRS
    # said, so resolving could stop matching the targets actually on disk.
    # quote() not "…": double quotes protect spaces but not `$`, backtick or
    # backslash, and this value gates an `rm`. A glob qualifier after a single-quoted
    # word is valid zsh.
    repos=({{ quote(public_dir) }}(N:a) {{ quote(private_dir) }}(N:a))
    # (N) above drops a configured dir that doesn't exist on this machine, so an
    # absent private repo contributes no prefix. Without it zsh aborts the whole
    # scan with "no matches found" (verified), making an absent private repo
    # fatal rather than a no-op.

    # Discovery of nested link dirs needs the repos to exist; the prefix
    # predicate does not. Keep them independent so a moved checkout is still
    # swept even when no configured dir is present.
    # -U: both checkouts can have a directory of the same name, and scanning its
    # counterpart twice would list every stale link in it twice.
    typeset -Ua nested=()
    for repo in "${repos[@]}"; do
        for d in "$repo"/*(N/); do
            name=${d:t}
            # Skip repo-only dirs that aren't deployed to HOME
            [[ "$name" == .* || "$name" == README* || "$name" == CLAUDE* ]] && continue
            candidate="$scan_home/.$name"
            [[ -d "$candidate" ]] && nested+=("$candidate")
        done
    done

    is_stale() {
        local target=$1 repo
        # (1) former-or-current checkout, matched by path segment
        [[ "$target" == */dotfiles/* || "$target" == */dotfiles-private/* ]] && return 0
        # (2) configured checkout under any basename
        for repo in "${repos[@]}"; do
            [[ "$target" == "$repo"/* ]] && return 0
        done
        return 1
    }

    stale=()
    # Top-level dotfiles (non-recursive)
    for f in $scan_home/.[^.]*(N@); do
        [[ -e "$f" ]] && continue
        target=$(readlink "$f")
        is_stale "$target" && stale+=("$f -> $target")
    done
    # Nested dirs (recursive)
    for dir in "${nested[@]}"; do
        [[ -d "$dir" ]] || continue
        for f in "$dir"/**/*(N@); do
            [[ -e "$f" ]] && continue
            target=$(readlink "$f")
            is_stale "$target" && stale+=("$f -> $target")
        done
    done
    (( ${#stale} == 0 )) && exit 0
    printf '%s\n' "${stale[@]}"

# Remove stale symlinks in $HOME that point into dotfiles dirs
[doc("Remove stale $HOME symlinks pointing into a dotfiles checkout")]
cleanup-symlinks:
    #!/usr/bin/env zsh
    set -u
    # Always the real $HOME: CLEANUP_HOME is deliberately not forwarded, so no
    # environment setting can point this recipe's `rm` at another tree.
    #
    # Check the scan's status explicitly. A bare `stale=("${(@f)$(scan)}")` would
    # turn a failed scan into empty output and then report "No stale symlinks
    # found" — announcing a clean tree on the strength of a crash.
    if ! out=$(CLEANUP_HOME= just _scan-stale-symlinks); then
        echo "cleanup-symlinks: the stale-symlink scan failed; nothing removed." >&2
        exit 1
    fi
    stale=("${(@f)out}")
    # A single empty element is what $(…) yields for no output; treat as none.
    [[ ${#stale} -eq 1 && -z "${stale[1]}" ]] && stale=()
    if (( ${#stale} == 0 )); then
        echo "No stale symlinks found."
        exit 0
    fi
    echo "Stale symlinks:"
    printf '  %s\n' "${stale[@]}"
    echo ""
    read -q "reply?Remove ${#stale} stale symlink(s)? [y/N] " || { echo ""; exit 0; }
    echo ""
    for entry in "${stale[@]}"; do
        link="${entry%% ->*}"
        rm "$link" && echo "Removed: $link"
    done

[doc("Run setup acceptance in a Linux container (public-only)")]
test-setup-acceptance-linux:
    JUST={{ quote(just_executable()) }} bash tests/run-linux-acceptance.sh

[doc("Run setup acceptance in a Linux container with private companion")]
test-setup-acceptance-linux-private:
    JUST={{ quote(just_executable()) }} bash tests/run-linux-acceptance.sh {{quote(private_dir)}}

[doc("Install every pinned mise tool in a Linux container with only the README's apt prerequisites")]
test-mise-linux:
    bash tests/run-mise-linux.sh

# Pin bumps usually land from macOS, where every source build succeeds, so this
# runs test-mise-linux whenever the branch changes an input of that test. Any
# other branch skips it and says so. Docker must be running when it triggers;
# a missing daemon fails the gate instead of skipping it. It decides from the
# staged tree, the one the test builds: under the pre-commit hook that is the
# commit being made, and on a clean checkout it is HEAD's tree.
[doc("Run test-mise-linux when the branch changes mise pins or lock, zshenv, the README apt list, or the test")]
test-mise-linux-if-changed:
    #!/usr/bin/env bash
    set -euo pipefail
    watched=(config/mise/config.toml config/mise/mise.lock config/mise/.mise zshenv tests/mise-linux.Dockerfile tests/run-mise-linux.sh)
    if ! tree=$(git write-tree); then
        echo "test-mise-linux: cannot write the staged tree; resolve unmerged paths first" >&2
        exit 1
    fi
    git_dir=$(git rev-parse --absolute-git-dir)
    work=$(mktemp -d)
    trap 'rm -rf -- "${work:-}"' EXIT
    # Run the test from a copy of the staged tree, so its own scripts and
    # Dockerfile are the ones being committed, never the working copy. Its git
    # calls only read objects, through the repository's GIT_DIR.
    run_staged() {
        mkdir "$work/tree"
        git archive "$tree" | tar -x -C "$work/tree"
        GIT_DIR="$git_dir" bash "$work/tree/tests/run-mise-linux.sh" --rev "$tree"
        exit 0
    }
    if ! base=$(git merge-base HEAD origin/main 2>/dev/null); then
        echo "test-mise-linux: no merge base with origin/main; running the full test"
        run_staged
    fi
    reason=""
    if ! git diff --quiet "$base" "$tree" -- "${watched[@]}"; then
        reason="a watched file changed"
    else
        git show "$base:README.md" >"$work/base-README.md"
        git show "$tree:README.md" >"$work/README.md"
        # The staged parser, so an unstaged edit cannot change the decision.
        git show "$tree:tests/run-mise-linux.sh" >"$work/run-mise-linux.sh"
        base_packages=$(bash "$work/run-mise-linux.sh" --apt-packages "$work/base-README.md")
        tree_packages=$(bash "$work/run-mise-linux.sh" --apt-packages "$work/README.md")
        if [[ "$base_packages" != "$tree_packages" ]]; then
            reason="the README apt prerequisites changed"
        fi
    fi
    if [[ -z "$reason" ]]; then
        echo "test-mise-linux: skipped, no input changed in the staged tree since ${base:0:12}"
        exit 0
    fi
    echo "test-mise-linux: running because $reason in the staged tree since ${base:0:12}"
    run_staged

[doc("Deploy the shell files with just link in a Linux container and start zsh, failing on any startup error")]
test-zsh-linux:
    JUST={{ quote(just_executable()) }} bash tests/run-zsh-linux.sh

# Shell config is usually edited and tried on macOS, so this runs test-zsh-linux
# whenever the branch changes a zsh startup file, its chezmoi entry, the test,
# or the Python pin its image installs. Any other branch skips it and says so. Docker must be running when it
# triggers; a missing daemon fails the gate instead of skipping it. Like
# test-mise-linux-if-changed, it decides from the staged tree the test builds.
[doc("Run test-zsh-linux when the branch changes a zsh startup file, the test, or the Python pin")]
test-zsh-linux-if-changed:
    #!/usr/bin/env bash
    set -euo pipefail
    watched=(zshenv zprofile zshrc zlogin zsh home/dot_zshenv home/dot_zprofile home/dot_zshrc home/dot_zlogin home/dot_zsh tests/run-zsh-linux.sh tests/setup-acceptance.Dockerfile tests/build-setup-acceptance-image.sh tests/mise_python_pin.py config/mise/config.toml config/mise/mise.lock)
    if ! tree=$(git write-tree); then
        echo "test-zsh-linux: cannot write the staged tree; resolve unmerged paths first" >&2
        exit 1
    fi
    git_dir=$(git rev-parse --absolute-git-dir)
    work=$(mktemp -d)
    trap 'rm -rf -- "${work:-}"' EXIT
    # Run the test from a copy of the staged tree, so its scripts, Dockerfile,
    # and the Justfile and pins its image build reads are the ones being
    # committed, never the working copy. Its git calls only read objects,
    # through the repository's GIT_DIR.
    run_staged() {
        mkdir "$work/tree"
        git archive "$tree" | tar -x -C "$work/tree"
        GIT_DIR="$git_dir" JUST={{ quote(just_executable()) }} bash "$work/tree/tests/run-zsh-linux.sh" --rev "$tree"
        exit 0
    }
    if ! base=$(git merge-base HEAD origin/main 2>/dev/null); then
        echo "test-zsh-linux: no merge base with origin/main; running the full test"
        run_staged
    fi
    if git diff --quiet "$base" "$tree" -- "${watched[@]}"; then
        echo "test-zsh-linux: skipped, no zsh startup file, test file or Python pin changed in the staged tree since ${base:0:12}"
        exit 0
    fi
    changed=$(git diff --name-only "$base" "$tree" -- "${watched[@]}" | paste -sd ' ' -)
    echo "test-zsh-linux: running because these changed in the staged tree since ${base:0:12}: $changed"
    run_staged
