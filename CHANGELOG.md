# Changelog

All notable changes to this dotfiles repo are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). This is a rolling configuration repo with no tagged releases, so entries are grouped by **date** rather than by semantic version. Newest first.

## [Unreleased]

## [2026-12-21]

### Changed

- The history restarts from this tree. It holds the generic machinery only: shell, Git and tmux config, the chezmoi tooling, the setup and update recipes, and the gates that check them. Machine-specific settings, apps and tools live in the optional private companion behind generic hooks, and earlier history is kept in a private archive.

### Fixed

- Setup acceptance no longer names a companion target when its check fails. A missing, changed or misplaced target ended the run with its full path; the error now says only whether a chezmoi or a dedicated target failed. Public-only runs still name the target (#3).
