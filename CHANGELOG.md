# Changelog

All notable changes to this dotfiles repo are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). This is a rolling configuration repo with no tagged releases, so entries are grouped by **date** rather than by semantic version. Newest first.

## [Unreleased]

## [2026-12-19]

### Changed

- mise pins awscli 2.44.3, codex 0.179.0, flyctl 0.5.38, linkerd edge-26.12.4, markdownlint-cli2 0.25.0, opencode 2.6.4, typescript 7.1.2, and uv 0.14.0, and `config/mise/mise.lock` and the npm lock sidecars under `config/mise/.mise/locks/` follow them (#43).

## [2026-12-18]

### Changed

- mise pins argocd 3.6.7, awscli 2.44.2, codex 0.178.0, flyctl 0.5.36, gh 2.108.0, glab 1.140.0, nats-server 2.15.4, step 0.31.1, and uv 0.13.17, and `config/mise/mise.lock` holds their sha256 checksums for every locked platform (#30).
- mise pins doctl 2.19.0, opencode 2.6.1 and pnpm 12.30.1, and `config/mise/mise.lock` holds sha256 checksums for every locked platform for them and for node 26.15.1 (#41).

### Fixed

- `just setup` and `just update-mise` complete `~/.config/mise` when `config.toml` already links to the checkout's config but `mise.lock` or `.mise` is missing, as on a machine set up before all three were linked. Without the lock, `locked = true` made mise refuse every global tool, `just` included. A link counts as the checkout's whatever path it spells, so a symlinked folder or a second name for the checkout matches.
- `just adopt-new-history` leaves the stale lock files Git left on refs, `HEAD`, the index and `packed-refs` out of its backup copy of the Git directory, and keeps any other `*.lock` file. Git 2.53's `fsck` reports a lock under `refs/` as a broken ref, so the copy check refused the run and `just test-adopt-new-history` failed four cases, and a restored lock would block what it locks.

## [2026-12-17]

### Added

- `just linux-app` runs the private companion's `linux-app-install` recipe with no argument on native Linux, and does nothing on macOS or WSL. `just linux-system` runs it after `linux-apt`, and `just update` after `update-apt`, so a fresh setup and a routine update install and update the applications that recipe manages. It skips, saying so, when the private checkout, its justfile or that recipe is absent; a checkout it cannot search, a private justfile just cannot read, or a failing recipe fails it (#25).

### Fixed

- `just linux-apt` fails when the private checkout exists but cannot be searched, or sits below a regular file or behind a dangling symlink, instead of treating its apt lists as absent and installing nothing (#25).

## [2026-12-16]

### Added

- `gitconfig` includes `~/.gitconfig.local` last, so settings only some machines need can live outside this repository and override tracked values. Git skips the include when the file does not exist (#20).

### Changed

- `just link` no longer deploys `~/.config/mise/config.toml`, `mise.lock` or `.mise`. chezmoi leaves the existing links in place, and `just setup` creates them where a machine has no `~/.config/mise/config.toml`, so every machine keeps resolving its global mise config until the private companion takes the three targets over. `config/mise/` stays in the tree until then. The chezmoi parity check accepts only `file` and `executable` rows, now that no public target is a symlink (#18).

- mise pins awscli 2.44.0, doctl 2.18.0, flyctl 0.5.34, and glab 1.139.0, and `config/mise/mise.lock` holds their entries for every locked platform (#14).

### Fixed

- `just ci` decides whether to run the Linux container tests from the staged tree, the tree the pre-commit hook is about to commit, and tests that same tree. It compared the merge base with the working copy before, so a staged change to a watched file whose working copy had been put back skipped the test, and an unstaged change ran it. The test now runs from a copy of the staged tree, its own scripts and Dockerfile included, and a README apt-list parse failure fails the gate instead of reading as no change (#9).

- `bin/chezmoi-cutover` run directly treats an empty `DOTFILES_DIR` or `DOTFILES_PRIVATE_DIR` as unset, like the `Justfile`, instead of as the current folder. The chezmoi canary skips the private companion only when its path does not exist; a path below a regular file now fails the canary instead of passing as absent (#3).

- `just test-local-gate` passes when `TMPDIR` contains a `$` followed by a variable name. The fixture wrote its origin path into a generated script inside double quotes, so the shell expanded it; it now writes the path shell-quoted, and every fixture path carries a literal `$HOME` so a regression fails the suite (#4).

- The README's scripts section lists only `op-ssh-sign` and `wsl/op` as installed into `~/.bin`, and lists the other `bin/` scripts with the recipe or bootstrap step that runs each, since chezmoi never installs `chezmoi-cutover` into `~/.bin`. `just test-setup-helpers` checks both tables against the tracked scripts (#10).

- `.gitignore` ignores `__pycache__/` at any depth, so Python bytecode a test run leaves behind no longer shows up as untracked, and `just test-setup-helpers` checks it (#11).

## [2026-12-15]

### Added

- `just test-python-floor` covers the check that Ruff and ty target the pinned Python, in `just ci`.
- `just lagging-casks` prints the lagging-cask report without the upgrade question, replacing the Homebrew guide's `python3 bin/brew-lagging-casks`.
- `just adopt-new-history <sha>` moves a checkout to the remote's restarted history after copying its Git directory to a private backup, and proves the old history is gone from its object store; `just test-adopt-new-history` covers it in `just ci`.
- Pre-push refuses history that reaches a root commit `main` on the remote lacks, alone or merged into the new history, reading that `main` from the remote itself.

### Changed

- Recipes run this repository's Python files on the interpreter `config/mise/config.toml` pins, through a private `_python` recipe, instead of whichever `python3` comes first on `PATH`. Ruff and ty now target that pin, Python 3.15, instead of 3.9, ty checks both Linux and macOS, and `just lint-python` fails when either target differs from the pin. This fixes `just ci` on macOS, where `os.waitid` does not exist before Python 3.13.
- The chezmoi parity checker runs the private bridge on the interpreter named by `DOTFILES_PYTHON`, which `just link` and `just test-chezmoi-canary` set to the pinned Python, instead of the `python3` on `PATH`.
- The Linux setup acceptance and zsh containers run on the Python that the archived revision pins, downloaded from the URL and checksum in that revision's `config/mise/mise.lock`, and are built for linux/amd64. The image build refuses an archive whose Python version differs from its lock entry, and the setup acceptance harness refuses to run on any other Python.
- An empty signature baseline in the hooks' shared library audits every commit back to the root.
- Pre-push's signature and history checks ignore local `refs/replace` entries, so they judge the commits a push actually sends.
- Restart the changelog. Comments, docs and tests no longer cite earlier issue numbers, `.git-blame-ignore-revs`, which named earlier commits, is removed, and so is the README's guide for moving a Linux or WSL machine off Linuxbrew, which no machine still needs and whose rollback named an earlier commit.

### Fixed

- mise no longer rewrites the tracked `config/mise/mise.lock` while installing tools: `config/mise/config.toml` sets `locked = true` for its global scope, so only `just update-mise` (which lifts locked mode for its upgrade) and `just mise-lock` write the lock, and `just lint-mise` checks both settings and proves on a copy that a plain install leaves the lock unchanged while project pins still resolve. A command-line version the lock does not hold, as in `mise x tool@1.2.3`, now needs `MISE_LOCKED=0`, and the new read-only `just mise-outdated` lists newer tool releases the way `just update-mise` sees them (#12).
- `config/mise/mise.lock` also covers linux-arm64, as `lockfile_platforms` in `config/mise/config.toml` now declares, so `just test-mise-linux` installs every pinned tool natively on an Apple Silicon Mac instead of failing under `--locked` (#6).
- The missing-package warning in `just setup` on Linux passes `-` to `paste`, which BSD `paste` requires, so its fixture test passes on macOS.
