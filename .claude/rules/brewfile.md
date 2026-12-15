---
paths:
  - Brewfile
  - Justfile
---

# Brewfile Conventions

The Brewfiles are macOS-only and must stay sorted. Linux and WSL have no Homebrew: apt owns their system layer. mise owns CLI tools on every platform, macOS included. Tools enter a machine through exactly one channel: a mise pin, a `brew` entry, or the native-installer pattern below. `just` is the one tool in both mise and the `Brewfile`, for the reason the rules below give.

## Files

- `Brewfile` — macOS **shared base**: every package common to all Macs, plus a profile-overlay tail that merges the machine-specific overlay via `instance_eval`
- `brew/Brewfile.work` / `brew/Brewfile.personal` in the private companion checkout (`DOTFILES_PRIVATE_DIR`): macOS **per-machine overlays**: casks/mas/brew that belong on only that profile. That repository owns them and its own gate checks each overlay alone. Each Mac picks one via the marker at `~/.config/dotfiles/profile` (set with `just set-profile work|personal`; interactive `just setup` prompts on first run, default `work`; non-interactive runs fail instead of guessing). An absent/empty/unknown marker makes `brew bundle` fail loud. Never silently merge the wrong overlay, since `brew bundle cleanup --force` would then uninstall every overlay app

Because the overlay is merged into the same `brew bundle` evaluation, both `brew bundle install` and `brew bundle cleanup` operate on the full per-machine set, so cleanup never uninstalls a sibling profile's apps on that machine. A missing overlay fails the evaluation for the same reason. The one exception is the install-only step in `just setup`, which bundles the base alone when the private checkout is absent, because on a fresh Mac 1Password comes from that base.

## Rules

- Before adding an entry to **any** Brewfile, grep the base, both overlays in the private checkout and `config/mise/config.toml` for an existing entry: the package may already live in an overlay. Promoting an overlay package to the base means **removing** the overlay entry in the same change. `lint-brewfile` now catches a duplicate `brew`/`cask`/`mas` name across the merged base + overlay set (its harness records entry names during the eval), but grep first: a clear diff beats a CI failure
- A CLI tool goes in `config/mise/config.toml`, never also in a Brewfile. Only a formula mise cannot provide goes in the `Brewfile`, and when Ubuntu ships it, also in the README's step 3 apt list. The one exception is `just`, which bootstraps a Mac and must survive `brew bundle cleanup`; its Brewfile comment says why
- A package shared by **all** Macs goes in the `Brewfile` base
- A package for **one Mac profile only** goes in that profile's overlay in the private checkout, never in the shared `Brewfile` base
- The macOS `Brewfile` base is organized into comment-delimited blocks: `# CLI Tools & Development`, `# Applications`, `# Fonts`, `# Mac App Store Applications`. The overlays use the same block names in the same order, but carry only the blocks they need — a `brew` formula in an overlay goes under `# CLI Tools & Development`, never into `# Applications`
- Within each block in each file, entries are sorted alphabetically (a-z) by package name
- Tap entries (`tap`) come before all blocks
- For tap-prefixed formulae (e.g., `brew "owner/tap/formula"`), sort by the full string including the tap prefix
- Keep `lint-brewfile` in the `Justfile` in sync with this file set. It runs `ruby -c` on the base, evaluates the merge against fixture private checkouts for every profile, the default checkout path, the absent-marker, absent-checkout, broken-checkout, dangling-checkout and unreadable-checkout failures, the Justfile's exports (an inherited base-only value is cleared, a relative checkout path made absolute, an empty one means the default), the setup-only base install and the duplicate-entry guard (each with its fixture), and merges the real overlays with the base when the private checkout is present

## Native-installer tools

Some tools are installed via their official installer script instead of brew, because the tool self-updates through its own channel (`claude update`, `hermes update`) and a brew-managed copy would fight it or lag behind. Current examples: claude-code, hermes-agent.

Adding one requires **all three** parts:

1. **Idempotent line in the `setup` recipe** of the `Justfile`: `command -v <tool> >/dev/null 2>&1 || curl -fsSL <installer-url> | bash`. The recipe is the **single source of truth** for the install command — it is the only place the installer URL appears in the repo
2. **Brewfile comment** at the tool's alphabetical slot in `Brewfile`: a `##` comment of the form `<tool>: native installer via just setup`. Comments reference the recipe and **never** duplicate the install command, because duplicated commands drift
3. **PATH stays dotfiles-owned** — `~/.local/bin` is already exported in `zprofile`, which is why well-behaved installers skip their "append PATH to rc file" branch. Never let an installer mutate `~/.zshrc` / `~/.zprofile` / `~/.profile`: they are managed by chezmoi from this repo, so the mutation lands in the working tree. After running an installer, verify `git status` shows no rc-file changes; if it does, revert them and put the PATH line in `zprofile` deliberately

Before running an unfamiliar installer, download it and read it (PATH handling, rc-file writes, sudo use) — don't pipe straight to bash.
