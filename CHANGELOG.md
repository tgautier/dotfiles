# Changelog

All notable changes to this dotfiles repo are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). This is a rolling configuration repo with no tagged releases, so entries are grouped by **date** rather than by semantic version. Newest first.

## [Unreleased]

## [2026-12-15]

### Added

- `just adopt-new-history <sha>` moves a checkout to the remote's restarted history after copying its Git directory to a private backup, and proves the old history is gone from its object store; `just test-adopt-new-history` covers it in `just ci`.
- Pre-push refuses history that reaches a root commit `main` on the remote lacks, alone or merged into the new history, reading that `main` from the remote itself.

### Changed

- An empty signature baseline in the hooks' shared library audits every commit back to the root.
- Pre-push's signature and history checks ignore local `refs/replace` entries, so they judge the commits a push actually sends.
- Restart the changelog. Comments, docs and tests no longer cite earlier issue numbers, `.git-blame-ignore-revs`, which named earlier commits, is removed, and so is the README's guide for moving a Linux or WSL machine off Linuxbrew, which no machine still needs and whose rollback named an earlier commit.
