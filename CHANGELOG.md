# Changelog

All notable changes to this dotfiles repo are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). This is a rolling configuration repo with no tagged releases, so entries are grouped by **date** rather than by semantic version. Newest first.

## [Unreleased]

## [2026-12-21]

### Added

- `bin/bootstrap-ubuntu` sets up a bare Ubuntu under WSL as well as native Ubuntu (#4). Both share the apt, mise, `just linux-apt`, `just setup`, `gh`, login shell and remote steps. On WSL the script uses 1Password and the SSH client on the Windows side, and stops before any change when they are not ready. It also upgrades the system packages, generates the `en_US.UTF-8` locale, names the page to open for the GitHub sign-in, runs `just wsl-github-ssh` before any SSH clone, and replaces `just linux-system` with `just linux-git`, plus `just winget-import` when the private companion is present. New tests run both branches with stubbed commands.

### Changed

- The README's WSL section is now the Windows prerequisites, the clone and one command, in place of the manual steps (#4).
- The history restarts from this tree. It holds the generic machinery only: shell, Git and tmux config, the chezmoi tooling, the setup and update recipes, and the gates that check them. Machine-specific settings, apps and tools live in the optional private companion behind generic hooks, and earlier history is kept in a private archive.

### Fixed

- Setup acceptance no longer names a companion target when its check fails. A missing, changed or misplaced target ended the run with its full path; the error now says only whether a chezmoi or a dedicated target failed. Public-only runs still name the target (#3).
