# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## ⚠️ This repo is PUBLIC

Every `Write`, `Edit`, and `git add` in this working tree ships to a public GitHub repo. Before any such action, apply the `public-repo-hygiene` rule (auto-loaded from `~/.claude/rules/public-repo-hygiene.md`):

1. Read the sensitive-terms list at `~/.claude/sensitive-terms.md` (symlinked from `dotfiles-private/claude/sensitive-terms.md` — portable across macOS, Linux, WSL)
2. Scan the new/changed content against that list AND the categorical examples in the rule (PII, employer, financial, colleagues, internal references, session context)
3. Sensitive content → route to `dotfiles-private` or redact to neutral placeholders. **Never** rely on "I'll catch it at commit time" — scan on every write

Personal financial workflows, vault-specific content, employer-tied notes, colleague names, and the global Claude Code config (rules, skills, hooks) all live in `dotfiles-private`, never here.

## Mission

1. One command per job. A fresh machine becomes usable through the documented setup commands, and `just update` keeps everything current, without the operator knowing the internals.
1. The tooling is the only path: declared recipes that check their result.
1. Public holds generic machinery and reveals as little as possible about the setup. Personal choices live in the private companion behind generic hooks. Discretion is about content, never quality. This repo keeps its full gates, tests, and pinned checks. What it leaves out is anything that only some machines or uses need, or that reveals the owner's setup: such a Linux package goes to the private apt lists that `just linux-apt` reads, not the README's step 3 list, and an app only one Mac needs goes to that profile's Brewfile overlay in the private checkout (`.claude/rules/brewfile.md`). Public issue, PR, and commit text describes the change, not what the owner mounts, runs, or tests. Keep tooling on the existing layers (apt, mise, Homebrew on macOS) rather than adding a Python `.venv` or packaging. Standing preferences like this belong in this file or the README, never in session memory.
1. Safety serves usability.

## Repository Overview

Cross-platform personal dotfiles for macOS and Linux/WSL2, deployed with chezmoi. Private dedicated installers retain their declared targets. An optional private companion provides a second chezmoi source and dedicated-owner aggregate without exposing its values through the public operator.

## Key Commands

```sh
# Refresh config through its manifest-declared owner. The command runs an
# isolated ownership/source preflight, then conflict-refusing chezmoi apply
# passes and the optional private dedicated-owner aggregate.
# Run this from the public checkout; ~/.justfile points at the private repo.
just link

# Install packages (auto-selects the platform Brewfile and, on macOS, the
# work/personal overlay from the private checkout). Never run raw `brew install` / `brew bundle`:
# packages always flow through the just recipes; raw `brew bundle` is only
# for first bootstrap, before `just` itself is installed
just setup

# Declare this Mac's profile (work|personal) — required before brew bundle;
# interactive `just setup` prompts for it on first run (default: work)
just set-profile personal

# Run every repository check locally
just ci

# Attest the final clean commit before push
just ci-attest

# After the SSH push, publish exact-tip evidence for branch protection
just ci-publish

# Wire the tracked hooks in this checkout or worktree
just git-hooks

# Update everything (apt and the private Linux apps, brew, mas, mise, rust)
just update

# Bootstrap a machine: profile, packages, symlinks, runtimes, hooks, tools
just setup
```

## Cross-Platform Discipline

This repo targets **three platforms**: macOS, Linux, and WSL2. Every change must consider all three:

- Shell config: guard platform-specific code with `$PLATFORM` checks (set in `zshenv`)
- Packages: Linux and WSL have no Homebrew. CLI tools go in `config/mise/config.toml` on every platform; a tool mise cannot provide goes in the macOS `Brewfile` and, when Ubuntu ships it, the README's step 3 apt list; macOS apps that belong to only one Mac go in the private checkout's `brew/Brewfile.work` / `brew/Brewfile.personal` (see `.claude/rules/brewfile.md`)
- tmux: use `if-shell` platform detection for OS-specific commands (clipboard, terminfo)
- Never assume macOS-only tools exist (`pbcopy`, `open`) — provide WSL (`clip.exe`) and Linux (`xclip`) alternatives

## Architecture

### Platform Detection

`zshenv` detects the platform (`macos`, `wsl`, `linux`) into `$PLATFORM`. Platform-specific logic is spread across `zshenv`, `zprofile`, `zsh/zcompletion`, and `zshrc`. Always guard platform-specific code in those shell startup files with `$PLATFORM` checks. `Justfile` recipes and scripts check the kernel instead (`uname -s`, plus `/proc/version` for WSL): `bin/bootstrap-ubuntu` runs them from bash before `zshenv` is deployed, when `$PLATFORM` is unset, and an inherited value must not override what the kernel reports.

### Shell Configuration Load Order

`zshenv` → `zprofile` → `zshrc` (sources `zsh/zaliases` + `zsh/zcompletion`) →
`zlogin`. The last is a pure optimisation — it precompiles `~/.zcompdump` in the
background for the *next* login. `README.md` → Shell load order has the
per-file detail; don't duplicate that list here.

Custom functions live in `zsh/functions/`, which `zsh/zcompletion` prepends to `fpath` and autoloads. Chezmoi deploys only the `bin/` scripts linked from `home/private_dot_bin` into `~/.bin`, which `zshenv` puts on `PATH`; the other `bin/` scripts run from the checkout, through recipes or, for `bin/bootstrap-ubuntu`, by path before `just` exists. `README.md` → Scripts lists both groups, and `just test-setup-helpers` checks that list against the tracked files.

### External tool mutations

Some tools (notably Docker Desktop) prepend PATH lines to `~/.zprofile` during install and upgrades. Because chezmoi owns that file in `--error-on-conflict` mode, an unstripped mutation blocks every subsequent `just link`. The `chezmoi-cutover` operator strips known mutation patterns automatically before applying. The pattern list lives in `bin/chezmoi-cutover` (`_DOCKER_DESKTOP_BLOCK_RE`). When a new external tool starts mutating a managed file, add its pattern there and a test in `tests/test_chezmoi_cutover.py`.

### Tool Version Management (mise)

Runtime versions are managed by **mise**. The tracked file is `config/mise/config.toml`. This repository no longer deploys `~/.config/mise/config.toml`: a machine set up earlier keeps its **symlink** to the tracked file, which chezmoi leaves in place, and `just setup` and `just update-mise` create the same links where a machine has no global config, or complete the lock and sidecar links beside a config link into the checkout, until the private companion takes the global config over (#18). Mise is activated in `zshrc`. Pinned tools include node, python, ruby, go, erlang, elixir, deno, helm, and yarn. mise also owns every CLI tool on macOS: the `Brewfile` keeps the formulae mise does not pin, plus `just` itself, which bootstraps a Mac and must survive the `brew bundle cleanup` in `just update`. `update-brew` installs the mise pins before that cleanup, so Homebrew's copies of moved tools are removed only after mise's are in place. roborev is pinned only in mise, never in the Brewfiles: its clients share one daemon and restart it on a version mismatch, so this pin and every project pin must move together.

That target is a symlink because mise owns this file and rewrites it: `mise upgrade --bump` (which `just update` runs), `mise use`, and `mise settings set` all edit it in place. A deployed copy therefore drifted from tracked source on every update, and chezmoi's conflict-refusing apply then blocked `just link` and `just setup` permanently. With the symlink, a mise write lands in the checkout and shows up in `git status`, so the fix is to read that diff and commit it. The lock is the exception: the config sets `locked = true` with `locked_scopes = ["global"]`, so installs never rewrite `config/mise/mise.lock`. Only `just update-mise`, which lifts locked mode with `MISE_LOCKED=0` for its upgrade, and `just mise-lock` write it. A version named on the command line (`mise x tool@1.2.3`) stays locked in every scope, so a call for a version the lock does not hold needs `MISE_LOCKED=0`.

Recipes run this repository's Python files through the private `_python` recipe, which execs the interpreter mise resolves from the tracked `config/mise/config.toml`, never a bare `python3` from `PATH`, and ignores a `MISE_PYTHON_VERSION` override. `tests/check-chezmoi-targets` gets that interpreter through `DOTFILES_PYTHON`. The exception is the README apt-list parser in `tests/run-mise-linux.sh`, which `bin/bootstrap-ubuntu` runs before mise is installed, so it runs on Ubuntu's own `python3`. That pin is the floor: `ruff.toml`'s `target-version` and `ty.toml`'s `python-version` name its major and minor version, `just lint-python` fails when they differ, and it runs ty once for Linux and once for macOS. When `just update` bumps Python to a new minor version, raise both in the same change.

That makes mise a writer into this public repository, so `just lint-mise-config-hygiene` rejects an `[env]` table or a credential-shaped key in that file. Never route a secret through mise config here: put it in `dotfiles-private` and let mise read it from the environment.

### Performance

Shell startup is optimized with caching (kubectl context, environment vars). Avoid adding slow operations to shell init files.

### CI / Linting

The `Justfile` defines the authoritative local shipping gate:

- `just ci` runs every repository check. The individual targets are listed in `README.md`'s CI / Linting table.
- `just ci-attest` reruns that complete gate and records the exact unchanged clean `HEAD` for pre-push.
- `just ci-publish` verifies the pushed SHA and current `main` ancestry, then publishes and reads back the required `local/exact-tip` commit status.
- `just git-hooks` wires the tracked pre-commit and pre-push hooks in the current checkout.
- `just setup` runs the full machine bootstrap and includes `just git-hooks`.

GitHub Actions is disabled. Push through SSH, then publish fresh exact-tip local evidence. Strict branch protection requires that status and an up-to-date branch before squash merge.

### tmux

`tmux.conf` (deployed to `~/.tmux.conf` by chezmoi). Prefix is `C-a`, vi-style bindings, platform-aware clipboard. See `docs/tmux.md` for the full cheat sheet.

### Git Configuration

- SSH key signing via 1Password (`op-ssh-sign`)
- `gh` credential helper for GitHub HTTPS: declared as `!gh auth git-credential`, resolved via `PATH`. Never hardcode an absolute path here: `gh` comes from mise on every platform (`config/mise/config.toml`), never from Homebrew or `/usr/bin`, and this file is deployed to all three platforms. Caveat: being PATH-resolved, git invoked from a minimal-`PATH` context (a GUI client launched from Finder, `launchd`, `cron`) needs mise's shims directory on its `PATH` for the helper to resolve. That directory is `~/.local/share/mise/shims` unless `MISE_DATA_DIR` or `XDG_DATA_HOME` moves it; `zshenv` adds it for shells
- Rebase-based pulls with fast-forward only
- `~/.gitconfig.local`, included last, holds settings only some machines need and overrides tracked values. Git skips it when it does not exist, and this repository never deploys it
- Isolated worktrees go in `.claude/worktrees/<name>` (per the global
  `git-conventions.md` §Branching). That path is gitignored **and** excluded from
  the markdownlint globs, so a nested checkout can neither be swept into a commit
  nor linted as this branch's content

## Project-Local Rules

`.claude/rules/` contains rules specific to this repo (not symlinked to other projects):

| Rule | Scope | Purpose |
| --- | --- | --- |
| `brewfile.md` | `Brewfile`, `Justfile` | Brewfile sync, work/personal overlays, alphabetical sorting, native-installer pattern (`just setup` as single source of truth) |

Global Claude Code rules and skills (commit conventions, task lifecycle, code-planning, language-specific patterns, etc.) live in `dotfiles-private/claude/` and auto-load via symlinks at `~/.claude/`. Edit them there.

## Changelog

`CHANGELOG.md` tracks notable changes. This is a rolling repo with no tagged
releases, so entries are **date-based** (`## [YYYY-MM-DD]`), newest first, in
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) format. Any
user-visible change (new tool, version bump, config behavior, removed feature)
adds an entry under the current date — group it by `Added` / `Changed` /
`Removed` / `Fixed` and reference the PR. The `[Unreleased]` section holds
entries not yet dated.

## Documentation

Detailed guides live in `docs/`:

- `docs/homebrew.md` — update flow, cask-upgrade recovery, `just update` troubleshooting
- `docs/local-shipping-gate.md` — per-checkout hook setup, exact-tip operation, recovery, upgrade, and rollback
- `docs/tmux.md` — configuration overview, cheat sheet, troubleshooting
