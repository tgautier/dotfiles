# Changelog

All notable changes to this dotfiles repo are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). This is a rolling configuration repo with no tagged releases, so entries are grouped by **date** rather than by semantic version. Newest first.

## [Unreleased]

## [2026-12-28]

### Fixed

- The bridge timeout test waits for the child process to write its PID before starting the timeout. Slow startup no longer consumes the cleanup test’s deadline (#13).

## [2026-12-27]

### Added

- `bin/repair-links` restores the links that moving or renaming the checkouts' parent directory breaks. The global mise config is one of them, so `just` stopped resolving and `just link` could not start; the script finds mise and the pinned `just` itself. Update the private companion first: an older one refuses its own broken links.

### Fixed

- `just ci-publish` reads the published status up to five times over about ten seconds instead of once. It could fail although the status was published, when GitHub did not show it yet or `gh` printed a warning beside the answer.
- `just cleanup-symlinks` lists each stale link once. A link in a directory both checkouts have, such as `~/.bin`, was listed twice, so the recipe failed on the second removal although it had removed everything.
- `just setup` accepts and replaces the broken `~/.config/mise` links a moved checkout left behind instead of asking to move them aside.

- `just update-mise` installs the pins `config/mise/mise.lock` already holds before it bumps anything. A pin bumped and committed on another machine used to be installed by the unlocked upgrade, which rewrote that tool's lock entry for the local platform, so the update left the lock modified although it bumped nothing. When the locked install fails, the recipe points to `just mise-lock`, the remedy for a pin edited by hand.
- `just ci` failed on macOS in the setup helper tests: one compared a temporary path with its physical `/private` form, and the new-shell tests let a `just` in a system directory answer in place of their shim.

### Changed

- `just linux-app`, and so `just update`, runs the private companion's Linux app recipe on WSL as well as native Linux; the companion decides which apps a host takes. `bin/bootstrap-ubuntu` runs it on WSL when the companion is present. Update the companion first: an older one refuses WSL, which fails the recipe.

## [2026-12-26]

### Added

- Both bootstrap scripts end by checking that a new login shell can run `just`, and no longer print "Done" when it cannot. With the private companion present, they also run that checkout's own `just setup`.

### Changed

- Bump `just` from 1.59.0 to 1.60.0.
- Bump `roborev` from 0.78.0 to 0.80.0, `ruff` from 0.17.7 to 0.17.8 and `ty` from 1.4.0 to 1.5.0. `roborev` 0.80.0 migrates the shared review database, so move every checkout's pin together. `.githooks/pre-push` carries the hook block 0.80.0 installs, so `just setup` leaves it unchanged.

### Fixed

- `just linux-apt` no longer stops at a package's configuration question: a package not configured before takes its own default.
- A machine set up without the private companion had no `just` in a new shell: mise found its shim but no version, so the documented `just update` failed. `just setup` now links `~/.config/mise` to this checkout's pins there, and the companion's installer takes those links over when it is added later.
- `just setup` stops before installing anything when `~/.config/mise` holds something it did not create, such as the `config.toml` that `mise use -g` writes, and prints the command that moves it aside. With the companion, that file used to fail `just link` with its output withheld.

## [2026-12-21]

### Added

- `bin/bootstrap-ubuntu` sets up a bare Ubuntu under WSL as well as native Ubuntu (#4). Both share the apt, mise, `just linux-apt`, `just setup`, `gh`, login shell and remote steps. On WSL the script uses 1Password and the SSH client on the Windows side, and stops before any change when they are not ready. It also upgrades the system packages, generates the `en_US.UTF-8` locale, names the page to open for the GitHub sign-in, runs `just wsl-github-ssh` before any SSH clone, and replaces `just linux-system` with `just linux-git`, plus `just winget-import` when the private companion is present. New tests run both branches with stubbed commands.

### Changed

- The README's WSL section is now the Windows prerequisites, the clone and one command, in place of the manual steps (#4).
- The history restarts from this tree. It holds the generic machinery only: shell, Git and tmux config, the chezmoi tooling, the setup and update recipes, and the gates that check them. Machine-specific settings, apps and tools live in the optional private companion behind generic hooks, and earlier history is kept in a private archive.

### Fixed

- Setup acceptance no longer names a companion target when its check fails. A missing, changed or misplaced target ended the run with its full path; the error now says only whether a chezmoi or a dedicated target failed. Public-only runs still name the target (#3).
