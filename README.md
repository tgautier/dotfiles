# Dotfiles

Cross-platform dotfiles for macOS and Linux/WSL2 Ubuntu, deployed with [chezmoi](https://www.chezmoi.io/).

## Features

- Cross-platform support for macOS, Linux, and WSL2
- Platform detection (`$PLATFORM`) with automatic path configuration
- A bare-Mac bootstrap that installs Homebrew, mise and 1Password; the Mac apps come from the optional private companion
- Runtime version management via [mise](https://mise.jdx.dev/)
- Conflict-refusing public/private chezmoi deployment through `just link`
- Optimized shell startup with intelligent caching
- [tmux](docs/tmux.md) with vi-style bindings and platform-aware clipboard
- Exact-tip local shipping gate with [just](https://just.systems/), commit signature-header checks, and no hosted CI minutes
- One-command system updates via `just update`

## Quick Start

### macOS (clean machine)

1. **Clone this repo** over HTTPS (no SSH keys yet on a clean machine). The first `git` on a fresh Mac offers to install the Command Line Tools; accept, then run the clone again:

   ```sh
   mkdir -p ~/Workspace/tgautier
   git clone https://github.com/tgautier/dotfiles.git ~/Workspace/tgautier/dotfiles
   ```

2. **Run the bootstrap** from a terminal on an Apple Silicon Mac (the tracked mise lock has no Intel macOS artifacts, so it refuses an Intel Mac before installing anything):

   ```sh
   bash ~/Workspace/tgautier/dotfiles/bin/bootstrap-macos
   ```

   To clone the private companion as well, pass its SSH remote as the one argument. It installs Homebrew itself when no `brew` exists, mise with every pinned tool (`just`, `gh` and `jq` included), and the 1Password app and CLI with `just mac-1password`. It then pins GitHub's SSH host keys, clones the optional private companion over SSH (it waits until 1Password's SSH agent is enabled under Settings > Developer), runs `just setup` and then the companion's own `just setup`, signs `gh` in through the browser with SSH as its Git protocol, switches this checkout's remote to SSH once the agent is enabled, with or without the companion, and checks that a new shell can run `just`. It is rerunnable.

   On a Mac, every app beyond 1Password comes from the private companion; `just setup` runs its `mac-app-install` recipe through `just mac-app install`, then its default editor associations through `just mac-app default-editor`. Without the companion, setup and `just update` skip the Mac apps, setup also skips the associations, and each says so. Rerun the bootstrap with the companion's SSH remote as its argument to add them.

3. **Grant the terminal App Management** (System Settings > Privacy & Security > App Management). Some apps install their own updates as root, and Homebrew cannot replace or remove such an app without this permission. `sudo` does not bypass it.

4. **Keep everything current** (later, for maintenance):

   ```sh
   cd ~/Workspace/tgautier/dotfiles && just update
   ```

   Open a new terminal after the bootstrap first: the bootstrap has checked that a new shell finds `just`, with or without the private companion.

### Windows + WSL2 Ubuntu

#### Windows side (do this first)

1. **Install WSL2 and Ubuntu** from the Microsoft Store or via PowerShell:

   ```powershell
   wsl --install -d Ubuntu
   ```

2. **Install 1Password for Windows**, sign in, and enable the SSH agent under Settings > Developer > Use the SSH Agent. The agent serves the Windows `ssh.exe`, and the app provides `op-ssh-sign-wsl`, which the dotfiles use for Git commit signing inside WSL. The agent must offer an SSH key whose public half is [registered with GitHub](https://github.com/settings/keys): the bootstrap authenticates to GitHub with it, with or without the private companion.

#### WSL side

1. **Clone this repo** over HTTPS, because SSH is not set up yet. If `git --version` fails, run `sudo apt update && sudo apt install -y git` first:

   ```sh
   mkdir -p ~/Workspace/tgautier
   git clone https://github.com/tgautier/dotfiles.git ~/Workspace/tgautier/dotfiles
   ```

2. **Run the bootstrap** from a terminal:

   ```sh
   bash ~/Workspace/tgautier/dotfiles/bin/bootstrap-ubuntu
   ```

   To clone the private companion as well, pass its SSH remote as the one argument. The script stops before changing anything when the Windows OpenSSH client is missing or the 1Password agent offers no key. It then upgrades the system packages, installs the step 3 packages and the `en_US.UTF-8` locale, installs mise with every pinned tool (`just` and `gh` included), routes GitHub SSH through the Windows client with `just wsl-github-ssh`, clones the companion, and runs `just linux-apt`, `just setup` and `just linux-git`. With the companion present it also runs that checkout's own `just setup`, then `just winget-import` and `just linux-app` from this one. It ends by signing `gh` in through the browser, making zsh the login shell, switching this checkout's remote to SSH, and checking that a new shell can run `just`. It is rerunnable. Close the terminal and open a new one afterwards.

3. **Install essential tools:** nothing to do here, because the bootstrap already ran this command.

   ```sh
   sudo apt install -y coreutils zsh git curl build-essential gnupg tmux
   ```

   This command is the package list `just test-mise-linux` installs in its Ubuntu container before building every pinned mise tool. Keep it a single `sudo apt install -y` command: the test, `bin/bootstrap-ubuntu` and `just linux-apt-base` read the packages from this block and fail if they cannot.

   On a machine that is already set up, `just linux-apt-base` installs this list, and `just update` installs any package added to it later. `just setup` runs without sudo, so it only warns when a package from this list is missing.

   This list holds only what this repository's own recipes, hooks and tests need. `build-essential` is there because it brings `libatomic.so.1`, which the prebuilt node download needs, and `gnupg` because `just linux-1password` imports 1Password's signing keys with `gpg`. Every other apt package a machine needs, such as the `-dev` libraries a source-built runtime needs, goes in the private companion's apt lists, which `just linux-apt` installs before `just setup`.

4. **Keep everything current** (later, for maintenance):

   ```sh
   cd ~/Workspace/tgautier/dotfiles && just update
   ```

   Open a new terminal after the bootstrap first: the bootstrap has checked that a new shell finds `just`, with or without the private companion. If `just` is missing, rerun the bootstrap; do not run the `mise use -g` command mise's error suggests, because the file it writes blocks setup until you move it aside.

#### What the WSL steps change

On WSL, `zshenv` sets `GIT_SSH_COMMAND` to the Windows `ssh.exe`, which reads the Windows `%USERPROFILE%\.ssh` files and never `~/.ssh` in WSL. `just wsl-github-ssh` gives that client GitHub's port-443 endpoint, for networks that block or flag outbound SSH on port 22. It writes a `Host github.com` block that routes to `ssh.github.com` on port 443 when the Windows config does not exist. It manages only a config it wrote: any other Windows config, even one holding that block, stops the recipe unchanged, because settings beside the block can bypass the pinned keys; move it aside and rerun. The block also sets the Windows profile's `known_hosts` and strict host-key checking, which win over the system-wide config because ssh reads the user config first. It then checks that `ssh.exe` routes `git@github.com`, the target git connects to, there with strict host-key checking and no host-key alias, and pins GitHub's SSH host keys for `[ssh.github.com]:443` in the Windows `known_hosts`, taken from GitHub's published list at `https://api.github.com/meta` and parsed with `ssh-keygen` before anything is written, so the first connection never trusts an unknown key. It ends by checking that GitHub authenticates a real connection, which the 1Password app may ask you to approve. A rerun changes nothing.

`just winget-import` imports `windows/winget.json` from the private companion checkout through WinGet on the Windows host, and stops with the path it expected when that checkout is absent. It skips packages that are already installed and never upgrades them. In the 1Password desktop app, enable Settings > Developer > Integrate with 1Password CLI so the app approves CLI requests. Open a new shell, then check the setup with `op whoami` or `op vault list`.

`op` is the `~/.bin/wsl/op` wrapper, which `zshenv` puts on `PATH` only on WSL. It runs the WinGet copy of `op.exe` from `%LOCALAPPDATA%\Microsoft\WinGet\Packages`, so scripts never name the package directory. Two Windows interop details matter in scripts. First, `op.exe` reads a redirected stdin as a JSON item template, so `op item create ... </dev/null` fails with `invalid JSON in piped input`; pipe a template instead. Second, its output can use CRLF line endings, so strip `\r` (for example with `tr -d '\r'`) before writing values to files.

`linux-git` replaces Ubuntu's Git with the Git maintainers' PPA build, because Ubuntu's can lack the config-based hooks the private companion's review gate registers. It ends by firing such a hook in a scratch repository and fails if the hook does not run. To roll back, run `sudo add-apt-repository --remove ppa:git-core/ppa`, then reinstall Ubuntu's version with `sudo apt-get install --allow-downgrades git=<version> git-man=<version>`, taking the Ubuntu version from the version table that `apt-cache policy git` prints.

### Native Ubuntu

Clone this repo over HTTPS as in WSL side step 1, then run from a terminal:

```sh
bash ~/Workspace/tgautier/dotfiles/bin/bootstrap-ubuntu
```

To clone the private companion as well, pass its SSH remote as the one argument. It installs the step 3 apt packages, mise with every pinned tool (`just` and `gh` included) and 1Password (amd64), pins GitHub's SSH host keys, clones the optional private companion over SSH, installs its apt lists with `just linux-apt` so setup can build its runtimes, runs `just setup`, the companion's own `just setup` and `just linux-system` (Git from the Git maintainers' PPA, the step 3 apt list, 1Password, Docker Engine, the private apt lists and the private companion's Linux apps), then signs `gh` in through the browser with SSH as its Git protocol and checks that a new shell can run `just`. On Linux, `just update` also installs any missing step 3 package and upgrades apt packages, and it then runs `just linux-app`, on WSL too. That recipe runs the private companion's `linux-app-install` recipe with no argument and fails when it fails; it skips, saying so, when the private checkout, its justfile or that recipe is absent, and fails when the checkout exists but cannot be read. It is rerunnable. Log out and back in afterwards.

## Who installs what

`just` is the only command to run. It installs nothing itself: each recipe hands the work to the one layer that owns it.

| Layer | Owns | Declared in |
| --- | --- | --- |
| `bin/bootstrap-macos` | A bare Mac, until `just setup` runs: Homebrew itself, mise, 1Password | the script and `just mac-1password` |
| `bin/bootstrap-ubuntu` | A bare Ubuntu machine, until `just setup` runs | the script (apt base list read from this README) |
| `just` | Every operation: `setup`, `update`, `link`, `linux-system` | `Justfile` |
| apt (Linux) | The system layer: root, daemons, kernel modules, `-dev` libraries (Git, Docker Engine, 1Password) | `linux-*` recipes; the step 3 list (`linux-apt-base`); the private apt lists |
| Homebrew (macOS only) | Mac apps, system libraries, and the Mac's CLI tools mise does not pin | the private companion's Brewfile, through `just mac-app` |
| mise | Language runtimes and every CLI tool it can provide, on every platform, each version pinned with its checksum | the private companion's global config; `config/mise/` for this repository's own tools, and as the global config without the companion; each project's `.mise.toml` |
| chezmoi | Config files, not software | `home/` |
| Native installers | Tools that update through their own installer | the private companion, through `just native` |

To place a new tool, take the first match: needs root, a daemon or system libraries → apt; a Mac app → Homebrew cask; any other CLI tool or runtime → mise; a tool mise cannot provide → the private companion's Brewfile on a Mac and its apt lists on Linux. Before that, check that every machine needs it. The step 3 apt list takes a package only when this repository's own recipes, hooks or tests need it; every other Linux package goes to the optional private companion's lists, which `just linux-apt` installs; an app only some Macs need goes to the private companion. Keeping a particular setup out of this repository never means dropping its gates, tests, or pinned checks.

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
| `just linux-app`            | Run the private companion's Linux app recipe (Linux and WSL, skipped when absent)     |
| `just update-mise`          | Update mise, upgrade its tools except roborev, ruff, and ty, and refresh the lockfile |
| `just mac-app update`       | Run the private companion's Mac app update (macOS only, skipped when absent)          |
| `just native update`        | Run the private companion's self-updating tool update (skipped when absent)           |

`just update` runs `mac-app update`, then `native update` last, so a vendor outage that fails the tool update cannot stop the Mac apps. The private companion's recipes do the work. `just mise-outdated` lists the pinned mise tools that have newer releases and changes nothing.

### Applying config changes

`just update` upgrades installed software; it does not deploy local config changes. After editing managed config, refresh the running machine through the declared owners:

```sh
cd ~/Workspace/tgautier/dotfiles
just link
```

The `cd` matters: `~/.justfile` is a symlink to the private repo's justfile, so
`just link` from `$HOME` resolves there and fails with an unknown-recipe error.

`just setup` also runs the same refresh, but it is the whole bootstrap. Use `just link` for config deployment alone.

The machine-wide mise config in `~/.config/mise/`, the one a new shell reads, belongs to the private companion where that checkout exists: its installer, which `just link` runs, links `~/.config/mise/config.toml`, `mise.lock` and `.mise` to its own copy. Without the companion, `just setup` links them to this checkout's `config/mise/`, and the companion's installer takes those links over if it is added later. `just setup` stops before installing anything when something else is there, such as the `config.toml` that `mise use -g` writes, and prints the command that moves it aside. This checkout's `config/mise/config.toml` pins only the tools its own recipes, hooks and tests run: chezmoi, gh, jq, just, markdownlint-cli2 with node, python, roborev, ruff, shellcheck and ty. Recipes read it through `MISE_GLOBAL_CONFIG_FILE`, never as a project config: `just setup` installs from it, the recipes that run this repository's Python resolve the interpreter from it, and the pre-commit and `ci-attest` hooks resolve its pins from `/` and run the gate from the checkout with them first on `PATH`, so they find these tools on any machine and a `~/.config/mise/config.toml` cannot replace them. Other recipes run their tools from `PATH`, where a new shell finds the global config's versions, so keep this file's pins and the companion's on the same versions. roborev reviews need the companion, which pins `codex`, the only agent `.roborev.toml` allows. `just setup` installs those pins first and, where the companion owns the global config, runs its `mise-install` after `just link`. `just update-mise` updates mise itself, installs the pins the lock already holds, bumps this checkout's pins and refreshes its lock, then runs the companion's `mise-update` where the companion owns the global config. `just update-mise` also stops before it changes anything when `~/.config/mise/config.toml` is a link that resolves nowhere, a link into this checkout while the companion checkout exists, or a link into another checkout running the recipe, such as a linked worktree. `just setup` makes that check after `just link`, which moves links into this checkout when the companion is present. Run `just link` with the companion present to move those links. A companion checkout without the needed recipe also stops the run instead of falling back. Installs never rewrite `config/mise/mise.lock`: the config sets `locked = true` for its global scope, so installs resolve every tool from the lock and leave it unchanged, and `just lint-mise` checks that mise reads it that way, that a plain install leaves a copy of the lock unchanged, and that a project's own pins still resolve. Only `just update-mise`, whose upgrade records this machine's entries, and `just mise-lock`, which refreshes every platform, write the lock. A version named on the command line stays locked in every scope, so `mise x tool@1.2.3` for a version the lock does not hold needs `MISE_LOCKED=0`. After editing a pin by hand, run `just mise-lock` to record its checksums for every platform the lockfile covers, and commit both files.

The recipe first runs the public/private ownership and source parity check in isolation, then applies the public and private chezmoi sources twice and invokes the private dedicated-owner aggregate when that checkout exists. Chezmoi enables conflict errors, so a modified or pre-existing managed file stops the refresh instead of being overwritten. Empty status, diff, and dry-run state after each pass proves idempotence.

### Custom checkout locations

Both repos default to `~/Workspace/tgautier/`. Override per machine with two
environment variables, which are a single shared contract — set one and every
consumer moves together:

| Variable               | Default                                 | Used by                                                              |
| ---------------------- | --------------------------------------- | -------------------------------------------------------------------- |
| `DOTFILES_DIR`         | `~/Workspace/tgautier/dotfiles`         | chezmoi orchestration and stale-symlink scanner                      |
| `DOTFILES_PRIVATE_DIR` | `~/Workspace/tgautier/dotfiles-private` | optional private chezmoi source, dedicated owners, and package lists |

Export them before `just link` or `just setup`. The operator passes the same paths to chezmoi and the optional private dedicated owners. A trailing slash is normalized, a relative path is resolved against the public checkout, and an empty value means the default. `just link`, `just mac-app` and `just linux-app` skip an absent private repository.

### Moving the checkouts

The deployed links are absolute, so moving or renaming the directory that holds the checkouts breaks them, and with the global mise config gone, `just` stops with `No version is set for shim: just`. Run the repair by its path in the moved checkout:

```sh
bash ~/Workspace/tgautier/dotfiles/bin/repair-links
```

With the private companion, update that checkout first: an older one refuses its own broken links, and `just link` withholds its installers' output. The script finds mise and the pinned `just` itself, runs `just link`, and checks that a new shell can run `just`. Only a broken link that names the same checkout and file at a path that no longer exists is replaced; anything else is refused as before. Keep each checkout's own directory name, and set the variables above when the new location is not the default.

## Documentation

Detailed guides live in the `docs/` folder:

- [Chezmoi target inventory](docs/chezmoi-inventory.md) — public target manifest, dispositions, parity guard, and private companion ownership
- [Local shipping gate](docs/local-shipping-gate.md) — per-checkout setup, exact-tip operation, recovery, upgrade, and rollback
- [tmux](docs/tmux.md) — configuration overview, cheat sheet, and troubleshooting

## Structure

```text
zshenv                  # Platform detection ($PLATFORM), environment variables, PATH (incl. mise shims)
zprofile                # Homebrew init, completion cache, ~/.local/bin
zshrc                   # Prompt, keybindings, history, mise activation, sources aliases/completions
zlogin                  # Async zcompdump precompilation (see Shell load order)
zsh/
  zaliases              # Shell aliases
  zcompletion           # Completion paths, autoloads functions
  functions/            # Autoloaded zsh functions
bin/                    # Scripts added to PATH
config/
  mise/config.toml      # Pins for this repository's own tools (just, python, ruff, etc.)
tmux.conf               # tmux config (C-a prefix, vi mode, platform clipboard)
chezmoi.toml            # chezmoi umask configuration
gitconfig               # SSH signing via 1Password, rebase-based pulls, optional ~/.gitconfig.local
gitignore               # Global gitignore (OS, editor, build noise)
agignore                # ack/ag ignore patterns
editorconfig            # Cross-editor whitespace defaults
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
| `bootstrap-macos`    | its path, before `just` exists ([macOS](#macos-clean-machine))                        | Bring a bare Mac to the point where `just setup` runs              |
| `bootstrap-ubuntu`   | its path, before `just` exists ([WSL](#wsl-side), [native](#native-ubuntu))           | Set up a bare Ubuntu machine, native or under WSL                  |
| `chezmoi-cutover`    | `just link`, `just chezmoi-status`, `just chezmoi-diff`, `just chezmoi-apply-dry-run` | Inspect and deploy the public and optional private dotfile sources |
| `repo-backup`        | `just repo-backup`                                                                    | Back up this repository's Git data and GitHub tracker              |
| `repair-links`       | its path, after a move broke `just` ([moving](#moving-the-checkouts))                 | Restore the links that moving the checkouts broke                  |
| `wsl-github-ssh`     | `just wsl-github-ssh`                                                                 | Route WSL git's GitHub SSH over port 443 with pinned host keys     |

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
| `ll`   | `ls -lh`                  |                                  |
| `la`   | `ls -lah`                 |                                  |
| `ls`   | `ls -G` / `ls --color`    | BSD flag on macOS, GNU elsewhere |

## Local shipping gate (`.githooks/`)

Run `just git-hooks` once in each checkout or worktree. The full machine bootstrap also wires these tracked hooks.

| Entry | Runs |
| --- | --- |
| `pre-commit` | Checks the effective Git identity and runs the complete `just ci` gate with the tools this checkout's `config/mise` pins first on `PATH` |
| `pre-push` | Flushes pending roborev review batches, accepts one signed root commit as `main` only when the remote lists no refs, then rejects direct protected-branch pushes, ancestry without signature headers, history reaching a root commit the remote's `main` lacks, dirty or wrong checkout state, and missing or stale exact-tip evidence |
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

The harness clones the committed public tree (and optionally the private companion) into a temporary directory, sets `HOME` to a fresh temporary location, stubs external provisioning commands such as `brew` and `mise`, and runs `just setup` twice. It verifies target bytes, modes, symlink destinations, Git hooks, companion ownership, and second-run idempotence. It runs one public-only case, then, with the private companion, one case per name the companion's `acceptance-cases` prints, and the first of those again on a `HOME` that a public-only setup prepared; its `acceptance-fixture` prepares that case's `HOME` before setup, and the files it creates join the idempotence check. The harness also stubs each self-updating tool the companion's `acceptance-native-tools` prints and checks that setup only asks each one for its version. With the companion, setup hands the Mac apps to its `mac-app-install`.

### Linux container

```sh
just test-setup-acceptance-linux            # public-only
just test-setup-acceptance-linux-private    # with private companion
```

Builds a digest-pinned Ubuntu image with just 1.58.0, chezmoi 2.72.0, zsh, and the Python that `config/mise/config.toml` pins, downloaded from the URL `config/mise/mise.lock` records and checked against its SHA-256. The image installs the lock's linux-x64 entry for that Python, so it is built and run for linux/amd64, under emulation on an arm64 host. Source trees enter the container as `git archive` tarballs mounted at runtime; nothing private is baked into an image layer. The container runs on a tmpfs HOME. Besides Docker, the host needs mise and the pinned Python, which `just setup` installs: the image build reads the lock with it.

### Evidence boundaries

- macOS acceptance runs on the host kernel and filesystem. HFS+ is case-insensitive; Linux is not. Both platforms must pass.
- The Linux container is not WSL2. No recipe automates WSL2 acceptance, which needs a real Windows host: `bin/bootstrap-ubuntu` was run by hand in a new WSL2 Ubuntu 26.04 distribution on 2026-12-21, first without and then with a private companion. The container proves the full `just setup` chain on a case-sensitive ext4 filesystem under a real Linux kernel.
- External provisioning commands are stubbed. The harness does not install real Homebrew packages, mise runtimes, or Mac apps. It proves the setup orchestration, chezmoi rendering, Git hooks, and companion ownership paths.

## Configuration files

| File                      | Configures | Highlights                                                        |
| ------------------------- | ---------- | ----------------------------------------------------------------- |
| `gitconfig`               | Git        | SSH signing via 1Password, `pull.ff=only`, `gh` credential helper |
| `gitignore`               | Git        | Global ignores — OS, editor and build noise                       |
| `tmux.conf`               | tmux       | `C-a` prefix, vi copy mode, platform-aware clipboard              |
| `editorconfig`            | Editors    | UTF-8, LF, 2-space indent; tabs for `Makefile`                    |
| `agignore`                | ack/ag     | Skip `.git`, `node_modules`, build output                         |
| `config/mise/config.toml` | mise       | Pins for this repository's own tools, read by its recipes         |

## Shell load order

```text
zshenv          # always: $PLATFORM, env vars, PATH (incl. mise shims), SSH agent
~/.zshenv.local # sourced at the end of zshenv, if present: machine-local
                #   environment for every zsh, kept in dotfiles-private
zprofile        # login: Homebrew init, completion cache, ~/.local/bin
~/.zprofile.local # sourced at the end of zprofile, if present: machine-local
                #   login environment, kept in dotfiles-private
zshrc           # interactive: prompt, keybindings, history, mise; sources
                #   zsh/zaliases and zsh/zcompletion
~/.zshrc.local  # sourced near the end of zshrc, if present: machine-local
                #   overrides, kept in dotfiles-private rather than here
                #   NB: zsh-syntax-highlighting and `mise activate` run AFTER
                #   it: mise wins for what it manages, other PATH entries stay
zlogin          # login, after zshrc: precompiles ~/.zcompdump in the background
```

`~/.zshenv.local` is the hook for machine-specific environment that every zsh needs, scripts and `zsh -c` included: `zshenv` sources it last when readable, so it can override what `zshenv` set, and this repo never tracks it. Keep it fast and silent, since every shell runs it.

`~/.zprofile.local` is the login-shell counterpart: `zprofile` sources it last when readable, after Homebrew's and `path_helper`'s reordering, so a `PATH` entry it prepends is first when `zprofile` finishes, ahead of Homebrew's and `path_helper`'s entries. In an interactive login shell, `zshrc` runs next and `mise activate` can still prepend the runtimes it manages. Non-login shells never read it, and this repo never tracks it.

`~/.zshrc.local` is the hook for anything machine-specific or private: `zshrc`
sources it when readable, and this repo never tracks it. It is *not* the last
thing to run — zsh-syntax-highlighting and `mise activate zsh` follow it. `mise
activate` prepends the bin directories of every runtime it manages, so mise's
version wins over a `PATH` entry added there for those tools; entries for
anything mise doesn't manage survive and still take effect. Which runtimes those
are is mise's business, not this repo's: the global config `just setup`
links, plus whatever project-level config is in scope.

The prompt calls `_prompt_local_segment` right after the directory name. `zshrc` defines it to print nothing, and `~/.zshrc.local` may redefine it to add a segment. It runs on every prompt render, so keep it fast.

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
| `just lint-mise` | Validate mise config and prove installs leave `mise.lock` unchanged |
| `just lint-just` | Check in-body `just <recipe>` calls resolve |
| `just lint-cleanup-symlinks` | Fixture-test the stale-symlink scanner |
| `just test-private-chezmoi-bridge` | Fixture-test bounded companion checks and output withholding |
| `just test-chezmoi-operator` | Fixture-test guarded public/private operation, approval, idempotence, and recovery |
| `just test-setup-helpers` | Fixture-test setup-owned helper recipes |
| `just test-setup-acceptance-manifest` | Fixture-test how setup acceptance reads the private dedicated-target manifest |
| `just test-repo-backup` | Fixture-test the repository backup against a local remote and a fake `gh` |
| `just test-python-floor` | Fixture-test the check that Ruff and ty target the pinned Python |
| `just test-chezmoi-canary` | Run public parity plus optional private ownership and source canaries in isolation |
| `just test-local-gate` | Fixture-test identity, signature-header ancestry, history shared with the remote's `main`, and exact-tip evidence |
| `just test-adopt-new-history` | Fixture-test that `just adopt-new-history` refuses unsafe states and removes the replaced history |
| `just test-op-wsl` | Fixture-test the WSL `op` wrapper's path resolution and passthrough |
| `just test-winget-import` | Fixture-test how `just winget-import` finds the private WinGet list, without running WinGet |
| `just test-wsl-github-ssh` | Fixture-test `just wsl-github-ssh` with a fake ssh client and GitHub key list: first run, rerun, partial pins, a newline-terminated `known_hosts`, malformed and truncated keys, a config holding the block among other entries, a foreign config, a route that does not resolve to 443 or names a look-alike host, a system-wide config that turns host-key checking off or sets a host-key alias, a trailing empty key, and a refused login |
| `just test-setup-acceptance` | Run `just setup` twice from a fresh public checkout into an isolated HOME |
| `just test-setup-acceptance-private` | Fresh setup acceptance with and without the private companion |
| `just test-setup-acceptance-linux` | Run the same harness inside a pinned Linux container (public-only) |
| `just test-setup-acceptance-linux-private` | Linux container acceptance with the private companion |
| `just test-mise-linux` | Install every pinned mise tool in an Ubuntu 26.04 container that has only the WSL quick start's apt packages, under the environment `zshenv` exports |
| `just test-mise-linux-if-changed` | Part of `just ci`: run `test-mise-linux` on the staged tree (the committed tree on a clean checkout) when that tree changes the mise pins, `zshenv`, the quick-start apt list, or the test itself since the branch's merge base with `origin/main`; otherwise print that it skipped. The test runs from a copy of that tree, its own scripts and Dockerfile included. Needs a running Docker daemon when it triggers |
| `just test-zsh-linux` | Deploy the staged tree (the committed tree on a clean checkout) with `just link` in the Linux acceptance container, then start a non-interactive zsh, two interactive login shells (full `compinit`, then the cached `compinit -C`), an interactive non-login shell that must pass the same probe without `zprofile`, then a non-interactive shell that must have mise's shims on `PATH` ahead of `/usr/bin`. Fails on a non-zero exit or any stderr output |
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

### mise warns about the python-build repo

A warning like `failed to update python-build repo ... 'origin' does not appear to be a git repository` in `update-mise` is self-healing: mise reclones the cached pyenv checkout in the same run and continues.

To confirm, run `just mise-outdated` and check that the warning does not recur. It is the read-only lookup `just update-mise` runs before its upgrade, against the same checkout's config. Use it rather than `just update-mise`: that recipe also updates mise itself, installs any pinned tool that is missing, and runs `mise upgrade --bump`, which upgrades tools and rewrites the version pins, far more than a diagnostic should do. Judge by the warning text, not the exit code: `mise outdated` exits 0 whether or not tools are outdated, which is exactly why `just update-mise` can run it before the upgrade under just's fail-fast.

### Missing tools

Check if required tools are installed (`brew` exists on macOS only):

```sh
which mise git zsh brew
```
