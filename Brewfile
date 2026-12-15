# CLI Tools & Development
brew "autoconf"
brew "automake"
brew "cairo"
brew "cocoapods"
brew "coreutils"
brew "ctags"
brew "curl"
brew "duti"
brew "ethereum"
brew "ffmpeg"
brew "flux"
brew "fontconfig"
brew "freetype"
brew "gdbm"
brew "gettext"
brew "git"
brew "glib"
brew "gnupg"
## hermes-agent: native installer via `just setup` (self-updates via `hermes update`)
brew "htop"
brew "httpie"
brew "iftop"
brew "imagemagick"
brew "iperf3"
brew "jpeg"
brew "jpegoptim"
## just: also pinned in mise, kept here as the Mac's bootstrap entry point:
## `brew bundle cleanup` in `just update` must not remove the running just,
## which re-invokes itself afterwards
brew "just"
brew "libevent"
brew "libffi"
brew "libpng"
brew "libpq"
brew "librsvg"
brew "libtiff"
brew "libtool"
brew "libyaml"
brew "mas"
brew "nginx"
brew "nss"
brew "openclaw-cli"
brew "openconnect"
brew "openssl"
brew "optipng"
brew "pango"
brew "perl"
brew "pixman"
brew "pkg-config"
brew "podman"
brew "poppler"
brew "python@3.13"
brew "redis"
brew "rustup"
brew "sox"
brew "sqlite"
brew "svn"
brew "telnet"
brew "tmux"
brew "tree"
brew "unixodbc"
brew "unzip"
brew "urlview"
brew "watch"
brew "wget"
brew "wxwidgets"
brew "zsh-completions"

# Applications
cask "1password"
cask "1password-cli"
cask "android-studio"
cask "antigravity"
cask "antigravity-cli"
cask "antigravity-ide"
cask "caffeine"
cask "claude"
## claude-code: native installer via `just setup` (auto-updates, no deps)
cask "copilot-cli"
cask "cursor"
cask "docker-desktop"
cask "firefox"
cask "gcloud-cli"
cask "ghostty"
cask "gitify"
cask "google-chrome"
cask "lm-studio"
cask "obsidian"
cask "parsec"
cask "pocket-casts"
cask "postman"
cask "signal"
cask "slack"
cask "spotify"
cask "visual-studio-code"
cask "vlc"
cask "whatsapp"

# Fonts
cask "font-fira-code"
cask "font-source-code-pro"

# Mac App Store Applications
mas "1Password for Safari", id: 1569813296
mas "Keynote", id: 361285480
mas "Numbers", id: 361304891
mas "Pages", id: 361309726
mas "Xcode", id: 497799835

# Profile overlay
# Everything above is shared by every macOS machine. Machine-specific entries
# live in the private companion checkout, at brew/Brewfile.work and
# brew/Brewfile.personal, and are merged in here so that `brew bundle` AND
# `brew bundle cleanup` operate on the full per-machine set.
# The profile is read from ~/.config/dotfiles/profile (set it with
# `just set-profile work|personal`; interactive `just setup` prompts for it
# on first run, defaulting the answer to "work" so a fresh machine never
# installs personal apps by accident — non-interactive runs fail instead of
# guessing). An absent, empty, or unknown marker fails loud: silently merging
# the wrong overlay would let `brew bundle cleanup --force` (in `just
# update-brew`) uninstall every overlay app on the machine.
profile_path = File.expand_path("~/.config/dotfiles/profile")
profile = File.exist?(profile_path) ? File.read(profile_path).strip : ""
unless %w[work personal].include?(profile)
  raise "No valid machine profile in #{profile_path} (got #{profile.inspect}) — run 'just set-profile work|personal'"
end
# `brew` clears the environment before this evaluation, keeping HOMEBREW_*
# variables and a short fixed list (HOME and PATH among them), so the Justfile
# exports HOMEBREW_DOTFILES_PRIVATE_DIR from DOTFILES_PRIVATE_DIR. A
# plain `brew bundle` falls back to the same default checkout path. A missing
# overlay fails loud for the same cleanup reason as a missing marker. The one
# exception is `just setup`, which sets HOMEBREW_DOTFILES_ALLOW_BASE_ONLY=1: it
# only installs, and on a fresh Mac 1Password (needed to clone the private
# checkout) comes from this base. Only "no such file" counts as absent: a
# checkout without the overlay, a dangling symlink, or a path that cannot be
# inspected (an unreadable parent) is a broken checkout and still fails.
private_dir = ENV.fetch("HOMEBREW_DOTFILES_PRIVATE_DIR", "")
private_dir = "~/Workspace/tgautier/dotfiles-private" if private_dir.empty?
private_dir = File.expand_path(private_dir)
overlay = File.join(private_dir, "brew", "Brewfile.#{profile}")
checkout_absent = begin
  File.lstat(private_dir)
  false
rescue Errno::ENOENT
  true
rescue SystemCallError => e
  raise "Cannot inspect the private checkout at #{private_dir}: #{e.message}"
end
if File.file?(overlay)
  instance_eval(File.read(overlay), overlay)
elsif ENV["HOMEBREW_DOTFILES_ALLOW_BASE_ONLY"] == "1" && checkout_absent
  $stderr.puts "No private checkout at #{private_dir}: installing the shared Brewfile only. Clone it there (or set DOTFILES_PRIVATE_DIR) and rerun 'just setup' to add the #{profile} apps."
else
  raise "Missing overlay #{overlay}: clone the private companion checkout to #{private_dir}, or run through just with DOTFILES_PRIVATE_DIR set to where it is"
end
