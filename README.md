# Dotfiles

Cross-platform dotfiles for macOS and Linux/WSL2 Ubuntu, deployed with [chezmoi](https://www.chezmoi.io/).

## Features

- Cross-platform support for macOS, Linux, and WSL2
- Platform detection (`$PLATFORM`) with automatic path configuration
- Homebrew integration with platform-specific Brewfiles
- Runtime version management via [mise](https://mise.jdx.dev/)
- Conflict-refusing public/private chezmoi deployment through `just link`
- Optimized shell startup with intelligent caching
- [tmux](docs/tmux.md) with vi-style bindings and platform-aware clipboard
- Exact-tip local shipping gate with [just](https://just.systems/), commit signature-header checks, and no hosted CI minutes
- One-command system updates via `just update`

## Quick Start

### macOS (clean machine)

1. **Install Homebrew:**

   ```sh
   /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
   ```

2. **Clone this repo** (HTTPS — no SSH keys yet on a clean machine):

   ```sh
   mkdir -p ~/Workspace/tgautier
   git clone https://github.com/tgautier/dotfiles.git ~/Workspace/tgautier/dotfiles
   # Optional: clone the private companion repo alongside it. If absent,
   # setup deploys the public source only.
   ```

   On a Mac, the private companion also holds the work/personal Homebrew overlay. Without it, `just setup` installs the shared `Brewfile` alone and says so, and `just update` stops until the companion is cloned. Clone it once 1Password's SSH agent works (step 6), then rerun `just setup` to add that profile's apps.

3. **Sign in to the App Store** (the Brewfile's `mas` entries fail without
   it, which aborts the bootstrap — `just setup` is rerunnable after signing
   in).

4. **Bootstrap and run setup:**

   ```sh
   brew install just                       # the only package needed by hand
   cd ~/Workspace/tgautier/dotfiles
   just setup
   ```

   `just setup` prompts for the machine profile (work/personal) on first run,
   then installs the packages for that profile, deploys the selected sources,
   installs mise and the pinned runtimes, and enables git hooks and tools.
   It is idempotent — re-run it anytime.

5. **Grant the terminal App Management** (System Settings > Privacy & Security > App Management). Some apps install their own updates as root, and Homebrew cannot replace or remove such an app without this permission. `sudo` does not bypass it. See [docs/homebrew.md](docs/homebrew.md) for the failure it prevents.

6. **Set up 1Password SSH agent:**
   Open 1Password, sign in, and enable the SSH agent under
   Settings > Developer > SSH Agent.

7. **Switch git remote to SSH** (now that 1Password SSH is configured):

   ```sh
   git -C ~/Workspace/tgautier/dotfiles remote set-url origin git@github.com:tgautier/dotfiles.git
   ```

8. **Keep everything current** (later, for maintenance):

   ```sh
   just update
   ```

### Windows + WSL2 Ubuntu

#### Windows side (do this first)

1. **Install WSL2 and Ubuntu** from the Microsoft Store or via PowerShell:

   ```powershell
   wsl --install -d Ubuntu
   ```

2. **Install 1Password for Windows** and enable the SSH agent:
   Settings > Developer > SSH Agent. This provides `op-ssh-sign-wsl`
   which the dotfiles use for git commit signing inside WSL.

#### WSL side

1. **Update system packages:**

   ```sh
   sudo apt update && sudo apt upgrade -y
   ```

2. **Configure locales:**

   ```sh
   sudo apt install -y locales
   sudo locale-gen en_US.UTF-8
   sudo update-locale LANG=en_US.UTF-8
   ```

3. **Install essential tools:**

   ```sh
   sudo apt install -y coreutils zsh git curl build-essential libffi-dev libyaml-dev zlib1g-dev \
     libncurses-dev libssl-dev autoconf m4 automake ffmpeg gnupg htop httpie iftop imagemagick \
     iperf3 jpegoptim libcairo2-dev libwxgtk3.2-dev openconnect openssl optipng perl pkg-config \
     podman poppler-utils procps redis-tools rustup sox sqlite3 subversion tmux tree \
     universal-ctags unzip urlview wget
   ```

   mise compiles Erlang from source. Without `libncurses-dev`, its configure
   step fails with `No curses library functions found`, and mise then skips
   Elixir.

   This command is the package list `just test-mise-linux` installs in its Ubuntu container before building every pinned mise tool. Keep it a single `sudo apt install -y` command: the test, `bin/bootstrap-ubuntu` and `just linux-apt-base` read the packages from this block and fail if they cannot.

   On a machine that is already set up, `just linux-apt-base` installs this list, and `just update` installs any package added to it later. `just setup` runs without sudo, so it only warns when a package from this list is missing.

   Linux and WSL have no Homebrew. This list holds the tools Ubuntu ships, and mise installs every other CLI tool. `redis-tools` gives the Redis client only, because apt's `redis-server` and `nginx` start system services; run those servers in containers.

4. **Install mise:**

   ```sh
   curl -fsSL https://mise.run | sh
   ```

5. **Clone this repo** (HTTPS — no SSH keys yet on a clean machine):

   ```sh
   mkdir -p ~/Workspace/tgautier
   git clone https://github.com/tgautier/dotfiles.git ~/Workspace/tgautier/dotfiles
   # Optional: clone the private companion repo alongside it. If absent,
   # setup deploys the public source only.
   ```

6. **Run setup** through a `just` that mise fetches for this one command:

   ```sh
   cd ~/Workspace/tgautier/dotfiles
   ~/.local/bin/mise exec just -- just setup
   ```

   `just setup` installs every pinned runtime and CLI tool through mise,
   verified against `config/mise/mise.lock`, deploys the selected sources,
   and enables git hooks and tools (the
   work/personal machine profile is macOS-only — Linux has no overlay).
   It is idempotent — re-run it anytime.

7. **Change shell to zsh:**

   ```sh
   chsh -s $(which zsh)
   ```

   Log out and log back in for the shell change to take effect.

8. **Switch git remote to SSH** (1Password SSH agent was set up on the Windows side):

   ```sh
   git -C ~/Workspace/tgautier/dotfiles remote set-url origin git@github.com:tgautier/dotfiles.git
   ```

9. **Install the 1Password CLI on Windows** and reach it from WSL as `op`:

   ```sh
   just winget-import
   ```

   The recipe imports `windows/winget.json` from the private companion checkout through WinGet on the Windows host, and stops with the path it expected when that checkout is absent. It skips packages that are already installed and never upgrades them. In the 1Password desktop app, enable Settings > Developer > Integrate with 1Password CLI so the app approves CLI requests. Open a new shell, then check the setup with `op whoami` or `op vault list`.

   `op` is the `~/.bin/wsl/op` wrapper, which `zshenv` puts on `PATH` only on WSL. It runs the WinGet copy of `op.exe` from `%LOCALAPPDATA%\Microsoft\WinGet\Packages`, so scripts never name the package directory. Two Windows interop details matter in scripts. First, `op.exe` reads a redirected stdin as a JSON item template, so `op item create ... </dev/null` fails with `invalid JSON in piped input`; pipe a template instead. Second, its output can use CRLF line endings, so strip `\r` (for example with `tr -d '\r'`) before writing values to files.

10. **Install Git and the private apt packages** (`linux-apt` only with the private companion checked out):

    ```sh
    just linux-git
    just linux-apt
    ```

    `linux-git` replaces Ubuntu's Git with the Git maintainers' PPA build, because Ubuntu's can lack the config-based hooks the private companion's review gate registers. It ends by firing such a hook in a scratch repository and fails if the hook does not run. To roll back, run `sudo add-apt-repository --remove ppa:git-core/ppa`, then reinstall Ubuntu's version with `sudo apt-get install --allow-downgrades git=<version> git-man=<version>`, taking the Ubuntu version from the version table that `apt-cache policy git` prints. `linux-apt` installs the private companion's shared apt list and skips its native-only list (desktop and GUI build libraries) on WSL.

11. **Keep everything current** (later, for maintenance):

    ```sh
    just update
    ```

### Native Ubuntu

Clone this repo over HTTPS as in WSL side step 5, then run from a terminal:

```sh
bash ~/Workspace/tgautier/dotfiles/bin/bootstrap-ubuntu [PRIVATE_REMOTE]
```

It installs the step 3 apt packages, mise with every pinned tool (`just` and `gh` included) and 1Password (amd64), pins GitHub's SSH host keys, clones the optional private companion over SSH, runs `just setup` and `just linux-system` (Git from the Git maintainers' PPA, the step 3 apt list, 1Password, Docker Engine, Tailscale, the private apt lists and the private companion's Linux apps), then signs `gh` in through the browser with SSH as its Git protocol. On Linux, `just update` also installs any missing step 3 package and upgrades apt packages, and on native Linux it then runs `just linux-app`. That recipe runs the private companion's `linux-app-install` recipe with no argument and fails when it fails; it skips, saying so, when the private checkout, its justfile or that recipe is absent, and fails when the checkout exists but cannot be read. It is rerunnable. Log out and back in afterwards.

## Who installs what

`just` is the only command to run. It installs nothing itself: each recipe hands the work to the one layer that owns it.

| Layer | Owns | Declared in |
| --- | --- | --- |
| `bin/bootstrap-ubuntu` | A bare Ubuntu machine, until `just setup` runs | the script (apt base list read from this README) |
| `just` | Every operation: `setup`, `update`, `link`, `linux-system` | `Justfile` |
| apt (Linux) | The system layer: root, daemons, kernel modules, `-dev` libraries (Git, Docker Engine, Tailscale, 1Password) | `linux-*` recipes; the step 3 list (`linux-apt-base`); the private apt lists |
| Homebrew (macOS only) | Mac apps (casks, App Store), system libraries, and the Mac's CLI tools mise does not pin | `Brewfile`; the private companion's per-Mac overlays |
| mise | Language runtimes and every CLI tool it can provide, on every platform, each version pinned with its checksum | `config/mise/config.toml` and `mise.lock`; each project's `.mise.toml` |
| chezmoi | Config files, not software | `home/` |
| Native installers | Self-updating tools (Claude Code, Hermes) | the `setup` recipe |

To place a new tool, take the first match: needs root, a daemon or system libraries → apt; a Mac app → Homebrew cask; any other CLI tool or runtime → mise; a tool mise cannot provide → the Brewfile on a Mac and, when Ubuntu ships it, the step 3 apt list. Before that, check that every machine needs it. On Linux, an apt package only some machines or uses need goes to the optional private companion's lists, which `just linux-apt` installs; an app only one Mac needs goes to that profile's overlay in the private companion (`brew/Brewfile.work` or `brew/Brewfile.personal`). Keeping a particular setup out of this repository never means dropping its gates, tests, or pinned checks.

## Day-to-Day Updates

Keep everything up to date with a single command:

```sh
just update
```

Or run individual update steps:

| Recipe                      | Description                                                                           |
| --------------------------- | ------------------------------------------------------------------------------------- |
| `just update`               | Run all update steps below                                                            |
| `just update-apt`           | Install missing step 3 apt packages and upgrade apt packages (Linux only)             |
| `just linux-app`            | Run the private companion's Linux app recipe (native Linux only, skipped when absent) |
| `just update-brew`          | Update Homebrew packages and clean up                                                 |
| `just update-mas`           | Update Mac App Store apps (skipped if no `mas`)                                       |
| `just update-mise`          | Update mise, upgrade its tools except roborev, ruff, and ty, and refresh the lockfile |
| `just update-rust`          | Update Rust toolchain                                                                 |
| `just update-lagging-casks` | List auto-updating apps behind the Homebrew tap and offer to upgrade them             |

`just update` runs `update-lagging-casks` last, so the list shows only apps that every upgrade step left behind. It then asks once whether to upgrade them, and the default answer changes nothing. `just lagging-casks` prints the same list without the question. Likewise, `just mise-outdated` lists the pinned mise tools that have newer releases and changes nothing. See [Homebrew](docs/homebrew.md#auto-updating-casks-are-left-to-their-own-updaters) for how to read the list.

### Applying config changes

`just update` upgrades installed software; it does not deploy local config changes. After editing managed config, refresh the running machine through the declared owners:

```sh
cd ~/Workspace/tgautier/dotfiles
just link
```

The `cd` matters: `~/.justfile` is a symlink to the private repo's justfile, so
`just link` from `$HOME` resolves there and fails with an unknown-recipe error.

`just setup` also runs the same refresh, but it is the whole bootstrap. Use `just link` for config deployment alone.

`just link` does not deploy `~/.config/mise/`. A machine set up earlier keeps its symlinks to the tracked `config/mise/config.toml`, `mise.lock` and `.mise`, which chezmoi leaves in place, until the private companion takes them over (#18). Where `~/.config/mise/config.toml` does not exist, `just setup` and `just update-mise` create the same three links themselves, so a new shell resolves the pinned tools. Where it is a link to this checkout's config, by whatever path, they add a missing `mise.lock` or `.mise` link beside it: without the lock, `locked = true` makes mise refuse every global tool, `just` included. They leave any other existing config alone, whoever provides it, and refuse a lock or sidecar there that does not link into the checkout. The link to the config is a symlink because mise rewrites its own config: `just update-mise` runs `mise upgrade --bump`, and `mise use` and `mise settings set` write there too. Those edits land in the checkout, so `git status` shows them and the only step is to commit. Deploying it as a copy is what once broke `just setup`. Installs never rewrite `config/mise/mise.lock`: the config sets `locked = true` for its global scope, so installs resolve every tool from the lock and leave it unchanged, and `just lint-mise` checks that mise reads it that way, that a plain install leaves a copy of the lock unchanged, and that a project's own pins still resolve. Only `just update-mise`, whose upgrade records this machine's entries, and `just mise-lock`, which refreshes every platform, write the lock. A version named on the command line stays locked in every scope, so `mise x tool@1.2.3` for a version the lock does not hold needs `MISE_LOCKED=0`. After editing a pin by hand, run `just mise-lock` to record its checksums for every platform the lockfile covers, and commit both files.

The recipe first runs the public/private ownership and source parity check in isolation, then applies the public and private chezmoi sources twice and invokes the private dedicated-owner aggregate when that checkout exists. Chezmoi enables conflict errors, so a modified or pre-existing managed file stops the refresh instead of being overwritten. Empty status, diff, and dry-run state after each pass proves idempotence.

### Custom checkout locations

Both repos default to `~/Workspace/tgautier/`. Override per machine with two
environment variables, which are a single shared contract — set one and every
consumer moves together:

| Variable               | Default                                 | Used by                                                              |
| ---------------------- | --------------------------------------- | -------------------------------------------------------------------- |
| `DOTFILES_DIR`         | `~/Workspace/tgautier/dotfiles`         | chezmoi orchestration and stale-symlink scanner                      |
| `DOTFILES_PRIVATE_DIR` | `~/Workspace/tgautier/dotfiles-private` | optional private chezmoi source, dedicated owners, and package lists |

Export them before `just link` or `just setup`. The operator passes the same paths to chezmoi and the optional private dedicated owners. A trailing slash is normalized, a relative path is resolved against the public checkout, and an empty value means the default. `just link` skips an absent private repository. On a Mac, `just update` stops without it, because the Homebrew overlay lives there.

## Documentation

Detailed guides live in the `docs/` folder:

- [Homebrew](docs/homebrew.md) — update flow, cask-upgrade recovery, and `just update` troubleshooting
- [Chezmoi target inventory](docs/chezmoi-inventory.md) — public target manifest, dispositions, parity guard, and private companion ownership
- [Local shipping gate](docs/local-shipping-gate.md) — per-checkout setup, exact-tip operation, recovery, upgrade, and rollback
- [tmux](docs/tmux.md) — configuration overview, cheat sheet, and troubleshooting

## Structure

```text
zshenv                  # Platform detection ($PLATFORM), environment variables, PATH (incl. ~/.cargo/bin, mise shims)
zprofile                # Homebrew init, completion cache, ~/.local/bin, ~/.cargo/bin first
zshrc                   # Prompt, keybindings, history, mise activation, sources aliases/completions
zlogin                  # Async zcompdump precompilation (see Shell load order)
zsh/
  zaliases              # Shell aliases
  zcompletion           # Completion paths, autoloads functions
  functions/            # Autoloaded zsh functions
bin/                    # Scripts added to PATH
config/
  mise/config.toml      # Pinned tool versions (node, python, ruby, go, etc.)
  ghostty/config        # Ghostty terminal config
tmux.conf               # tmux config (C-a prefix, vi mode, platform clipboard)
chezmoi.toml            # chezmoi umask configuration
gitconfig               # SSH signing via 1Password, rebase-based pulls, optional ~/.gitconfig.local
gitignore               # Global gitignore (OS, editor, build noise)
agignore                # ack/ag ignore patterns
editorconfig            # Cross-editor whitespace defaults
psqlrc                  # psql prompt and output defaults
Brewfile                # macOS shared base + private profile-overlay tail
.chezmoiroot            # Selects home/ as the chezmoi source state
home/                   # Chezmoi source state: relative symlinks to the files above
tests/                  # Isolated parity checker and sabotage fixtures
Justfile                # Bootstrap, CI and update recipes
.githooks/              # Local identity, complete-CI, signature, and exact-tip push gate
CLAUDE.md               # Repo guidance for Claude Code (see Project-Local Rules)
.claude/                # Repo-local Claude Code rules
.roborev.toml           # Review-tool scope context
.markdownlint.yml       # markdownlint rules (used by just lint-markdown)
.markdownlint-cli2.yaml # markdownlint file globs
docs/                   # Detailed guides, migration inventory, and target manifest
CHANGELOG.md            # Date-based rolling changelog
```

Every tracked top-level entry appears above except `README.md` and `.gitignore`,
which are self-describing.

## Scripts (`bin/`)

Chezmoi installs these scripts into `~/.bin`, which `zshenv` adds to `PATH` alongside `~/.bin.local` for machine-local scripts that stay out of this repository.

| Script        | Description                                                               |
| ------------- | ------------------------------------------------------------------------- |
| `op-ssh-sign` | Cross-platform 1Password SSH signing (WSL delegates to `op-ssh-sign-wsl`) |
| `wsl/op`      | WSL-only `op` that runs the WinGet-installed Windows 1Password CLI        |

Chezmoi does not install the other scripts in `bin/`. Recipes, or the bootstrap steps, run them from the checkout.

| Script               | Run by                                                                                | Description                                                        |
| -------------------- | ------------------------------------------------------------------------------------- | ------------------------------------------------------------------ |
| `bootstrap-ubuntu`   | its path, before `just` exists ([Native Ubuntu](#native-ubuntu))                      | Bring a bare Ubuntu machine to the point where `just setup` runs   |
| `brew-lagging-casks` | `just lagging-casks`, `just update-lagging-casks`                                     | List auto-updating apps behind the Homebrew tap                    |
| `chezmoi-cutover`    | `just link`, `just chezmoi-status`, `just chezmoi-diff`, `just chezmoi-apply-dry-run` | Inspect and deploy the public and optional private dotfile sources |
| `repo-backup`        | `just repo-backup`                                                                    | Back up this repository's Git data and GitHub tracker              |

Scripts that only some machines need come from the private companion repository.

## Shell functions (`zsh/functions/`)

`zsh/zcompletion` prepends `~/.zsh/functions` to `fpath` and autoloads each
file, so every one is available as a command.

| Function            | Description                                                          |
| ------------------- | -------------------------------------------------------------------- |
| `api_key`           | Random hex key via `openssl rand`, default 16 bytes                  |
| `b64_decode`        | Base64-decode arguments (GNU and BSD compatible)                     |
| `b64_encode`        | Base64-encode arguments                                              |
| `cdroot`            | `cd` to the repository root (`git root`)                             |
| `current_tt`        | Set the terminal title to the current directory's name               |
| `tt`                | Set the terminal title to an arbitrary string                        |
| `uuid`              | Lowercase UUID via `uuidgen`, with a fallback                        |

## Aliases (`zsh/zaliases`)

| Alias  | Expands to                | Notes                            |
| ------ | ------------------------- | -------------------------------- |
| `k`    | `kubectl`                 |                                  |
| `kctx` | `kubectx`                 |                                  |
| `kns`  | `kubens`                  |                                  |
| `kxec` | `kubectl exec -it`        |                                  |
| `kfw`  | `kubectl port-forward`    |                                  |
| `ll`   | `ls -lh`                  |                                  |
| `la`   | `ls -lah`                 |                                  |
| `ls`   | `ls -G` / `ls --color`    | BSD flag on macOS, GNU elsewhere |
| `ts`   | Tailscale.app CLI binary  | macOS only                       |

## Local shipping gate (`.githooks/`)

Run `just git-hooks` once in each checkout or worktree. The full machine bootstrap also wires these tracked hooks.

| Entry | Runs |
| --- | --- |
| `pre-commit` | Checks the effective Git identity and runs the complete `mise x -- just ci` gate |
| `pre-push` | Flushes pending roborev review batches, then rejects direct protected-branch pushes, ancestry without signature headers, history reaching a root commit the remote's `main` lacks, dirty or wrong checkout state, and missing or stale exact-tip evidence |
| `ci-attest` | Runs the complete gate and atomically records the unchanged clean `HEAD` under the checkout's Git directory |
| `ci-publish` | Verifies the exact pushed SSH branch tip and current `main` ancestry, then publishes and reads back the required GitHub commit status |
| `adopt-new-history` | Moves a checkout to the remote's restarted history for `just adopt-new-history` |
| `post-commit` | Triggers roborev per-commit review on feature branches |
| `post-rewrite` | Triggers roborev review after rebase or amend on feature branches |
| `lib/git-integrity.sh` | Shares identity, signature, mise, and attestation validation across the executables |

## Fresh-machine acceptance

The acceptance harness proves `just setup` works from a fresh checkout into an empty HOME, then proves a second run is a no-op.

### macOS

```sh
just test-setup-acceptance                  # public-only
just test-setup-acceptance-private          # with private companion
```

The harness clones the committed public tree (and optionally the private companion) into a temporary directory, sets `HOME` to a fresh temporary location, stubs external provisioning commands (`brew`, `mas`, `mise`), and runs `just setup` twice. It verifies target bytes, modes, symlink destinations, Git hooks, companion ownership, and second-run idempotence. Which profile runs (work or personal) depends on the active Homebrew Brewfile overlay on the host.

### Linux container

```sh
just test-setup-acceptance-linux            # public-only
just test-setup-acceptance-linux-private    # with private companion
```

Builds a digest-pinned Ubuntu image with just 1.58.0, chezmoi 2.72.0, zsh, and the Python that `config/mise/config.toml` pins, downloaded from the URL `config/mise/mise.lock` records and checked against its SHA-256. The image installs the lock's linux-x64 entry for that Python, so it is built and run for linux/amd64, under emulation on an arm64 host. Source trees enter the container as `git archive` tarballs mounted at runtime; nothing private is baked into an image layer. The container runs on a tmpfs HOME. Besides Docker, the host needs mise and the pinned Python, which `just setup` installs: the image build reads the lock with it.

### Evidence boundaries

- macOS acceptance runs on the host kernel and filesystem. HFS+ is case-insensitive; Linux is not. Both platforms must pass.
- The Linux container is not WSL2. WSL2 acceptance requires a real Windows host and is deferred until one is available. The container proves the full `just setup` chain on a case-sensitive ext4 filesystem under a real Linux kernel.
- External provisioning commands are stubbed. The harness does not install real Homebrew packages, mise runtimes, or Mac App Store apps. It proves the setup orchestration, chezmoi rendering, Git hooks, and companion ownership paths.

## Configuration files

| File                      | Configures | Highlights                                                        |
| ------------------------- | ---------- | ----------------------------------------------------------------- |
| `gitconfig`               | Git        | SSH signing via 1Password, `pull.ff=only`, `gh` credential helper |
| `gitignore`               | Git        | Global ignores — OS, editor and build noise                       |
| `tmux.conf`               | tmux       | `C-a` prefix, vi copy mode, platform-aware clipboard              |
| `editorconfig`            | Editors    | UTF-8, LF, 2-space indent; tabs for `Makefile`                    |
| `psqlrc`                  | psql       | Unicode borders, timing, `¤` for null, coloured prompt            |
| `agignore`                | ack/ag     | Skip `.git`, `node_modules`, build output                         |
| `config/mise/config.toml` | mise       | Pinned runtimes — node, python, ruby, go, erlang, elixir, …       |
| `config/ghostty/config`   | Ghostty    | Font, auto light/dark theme, window size                          |

## Shell load order

```text
zshenv          # always: $PLATFORM, env vars, PATH (incl. ~/.cargo/bin, mise shims), SSH agent
zprofile        # login: Homebrew init, completion cache, ~/.local/bin, ~/.cargo/bin first
zshrc           # interactive: prompt, keybindings, history, mise; sources
                #   zsh/zaliases and zsh/zcompletion
~/.zshrc.local  # sourced near the end of zshrc, if present: machine-local
                #   overrides, kept in dotfiles-private rather than here
                #   NB: zsh-syntax-highlighting and `mise activate` run AFTER
                #   it: mise wins for what it manages, other PATH entries stay
zlogin          # login, after zshrc: precompiles ~/.zcompdump in the background
```

`~/.zshrc.local` is the hook for anything machine-specific or private: `zshrc`
sources it when readable, and this repo never tracks it. It is *not* the last
thing to run — zsh-syntax-highlighting and `mise activate zsh` follow it. `mise
activate` prepends the bin directories of every runtime it manages, so mise's
version wins over a `PATH` entry added there for those tools; entries for
anything mise doesn't manage survive and still take effect. Which runtimes those
are is mise's business, not this repo's: `config/mise/config.toml` plus whatever
project-level config is in scope.

`zlogin` runs last and is a pure optimisation: it compiles the completion dump
so the *next* login sources the compiled form. Guard platform-specific code with
`$PLATFORM` in any of these files.

## Platform Detection

The dotfiles automatically detect your platform and configure accordingly:

- **macOS**: `$PLATFORM = "macos"`
- **WSL**: `$PLATFORM = "wsl"`
- **Linux**: `$PLATFORM = "linux"`

Platform-specific configurations are handled automatically in:

- `zshenv` - Environment variables and PATH
- `zprofile` - Homebrew initialization
- `zsh/zcompletion` - Completion paths
- `zshrc` - WSL-specific optimizations

## CI / Linting

Run all checks locally with [just](https://just.systems/):

```sh
just ci
```

Individual targets:

| Target | Description |
| --- | --- |
| `just lint-shell` | ShellCheck on scripts, tests, and zsh |
| `just lint-python` | Check that every tracked Python file is listed, that Ruff and ty target the pinned Python, and that each file compiles with warnings as errors, is Ruff-formatted, and passes Ruff lint and ty for both Linux and macOS |
| `just lint-markdown` | markdownlint-cli2 |
| `just lint-changelog` | Reject duplicate subheadings within any CHANGELOG date section |
| `just lint-brewfile` | Ruby syntax check on Brewfiles |
| `just lint-mise` | Validate mise config and prove installs leave `mise.lock` unchanged |
| `just lint-just` | Check in-body `just <recipe>` calls resolve |
| `just lint-cleanup-symlinks` | Fixture-test the stale-symlink scanner |
| `just test-private-chezmoi-bridge` | Fixture-test bounded companion checks and output withholding |
| `just test-chezmoi-operator` | Fixture-test guarded public/private operation, approval, idempotence, and recovery |
| `just test-setup-helpers` | Fixture-test setup-owned helper recipes |
| `just test-setup-acceptance-manifest` | Fixture-test how setup acceptance reads the private dedicated-target manifest |
| `just test-brew-lagging-casks` | Fixture-test the lagging-cask report and its upgrade prompt |
| `just test-repo-backup` | Fixture-test the repository backup against a local remote and a fake `gh` |
| `just test-python-floor` | Fixture-test the check that Ruff and ty target the pinned Python |
| `just test-chezmoi-canary` | Run public parity plus optional private ownership and source canaries in isolation |
| `just test-local-gate` | Fixture-test identity, signature-header ancestry, history shared with the remote's `main`, and exact-tip evidence |
| `just test-adopt-new-history` | Fixture-test that `just adopt-new-history` refuses unsafe states and removes the replaced history |
| `just test-op-wsl` | Fixture-test the WSL `op` wrapper's path resolution and passthrough |
| `just test-winget-import` | Fixture-test how `just winget-import` finds the private WinGet list, without running WinGet |
| `just test-setup-acceptance` | Run `just setup` twice from a fresh public checkout into an isolated HOME |
| `just test-setup-acceptance-private` | Fresh setup acceptance with and without the private companion |
| `just test-setup-acceptance-linux` | Run the same harness inside a pinned Linux container (public-only) |
| `just test-setup-acceptance-linux-private` | Linux container acceptance with the private companion |
| `just test-mise-linux` | Install every pinned mise tool in an Ubuntu 26.04 container that has only the WSL quick start's apt packages, under the environment `zshenv` exports |
| `just test-mise-linux-if-changed` | Part of `just ci`: run `test-mise-linux` on the staged tree (the committed tree on a clean checkout) when that tree changes the mise pins, `zshenv`, the quick-start apt list, or the test itself since the branch's merge base with `origin/main`; otherwise print that it skipped. The test runs from a copy of that tree, its own scripts and Dockerfile included. Needs a running Docker daemon when it triggers |
| `just test-zsh-linux` | Deploy the staged tree (the committed tree on a clean checkout) with `just link` in the Linux acceptance container, then start a non-interactive zsh, two interactive login shells (full `compinit`, then the cached `compinit -C`), then a non-login and a login interactive shell that must both have `~/.cargo/bin` on `PATH` ahead of `/usr/bin`, a non-interactive login shell that must have it first, and a non-interactive shell that must have mise's shims on `PATH`. Fails on a non-zero exit or any stderr output |
| `just test-zsh-linux-if-changed` | Part of `just ci`: run `test-zsh-linux` on the staged tree (the committed tree on a clean checkout) when that tree changes `zshenv`, `zprofile`, `zshrc`, `zlogin`, `zsh/`, their chezmoi entries, the test itself, or the Python pin its image installs since the branch's merge base with `origin/main`; otherwise print that it skipped. The test runs from a copy of that tree, its own scripts and Dockerfile included. Needs a running Docker daemon when it triggers |
| `just ci-publish` | Publish the pushed exact-tip attestation for strict GitHub branch protection |
| `just adopt-new-history <sha>` | Move this checkout to the remote's restarted history, rooted at `<sha>` (see `docs/local-shipping-gate.md`) |
| `just link` | Refresh public/private chezmoi sources and private dedicated targets |
| `just chezmoi-status` | Inspect public/private chezmoi status without changing managed targets |
| `just chezmoi-diff` | Print the local public/private target-state diff |
| `just chezmoi-apply-dry-run` | Preview both applies without changing managed targets |
| `just repo-backup` | Save this repository's Git history and GitHub data to a new private folder under `DOTFILES_BACKUP_DIR` (default `~/Backups/dotfiles`) |

Wire the hooks after cloning, adding a worktree, or pulling hook changes:

```sh
just git-hooks
```

Before each push, attest the final clean commit:

```sh
just ci-attest
git push
just ci-publish
```

GitHub Actions remains disabled. The required external status and strict up-to-date rule block squash merge when the exact branch tip has not completed this flow. See [Local shipping gate](docs/local-shipping-gate.md) for normal operation, recovery, upgrade, rollback, and evidence limits.

## Troubleshooting

### Linux/WSL: Locale errors

If you see `setlocale: LC_ALL: cannot change locale` errors:

```sh
sudo apt install -y locales
sudo locale-gen en_US.UTF-8
sudo update-locale LANG=en_US.UTF-8
# Then log out and log back in
```

### Linux/WSL: Command not found (readlink, dirname, tty, date)

Install coreutils package:

```sh
sudo apt install -y coreutils
```

### Completion warnings

If you run into warnings with `compaudit`, fix permissions:

```sh
compaudit | xargs chown -R "$(whoami)"
compaudit | xargs chmod go-w
```

### WSL: Slow shell startup

Uncomment the Windows PATH filter in `zshrc` to speed up startup:

```sh
export PATH=$(echo $PATH | tr ':' '\n' | grep -v "/mnt/" | tr '\n' ':' | sed 's/:$//')
```

### Missing tools

Check if required tools are installed:

```sh
which brew mise git zsh
```
