# Environment variables (loaded for all shells)

# Platform detection
if [[ "$OSTYPE" == "darwin"* ]]; then
  export PLATFORM="macos"
elif [[ "$OSTYPE" == "linux-gnu"* ]] && grep -qi microsoft /proc/version 2>/dev/null; then
  export PLATFORM="wsl"
elif [[ "$OSTYPE" == "linux-gnu"* ]]; then
  export PLATFORM="linux"
else
  export PLATFORM="unknown"
fi

# Common environment variables
export CDPATH="${CDPATH}:${HOME}/Workspace"
export GOPATH=~/Workspace/go
export HOMEBREW_BUNDLE_NO_LOCK=true
export HOMEBREW_CURLRC="${HOME}/.config/homebrew/curlrc"
export HOMEBREW_NO_ENV_HINTS=true
# Casks marked auto_updates update themselves; leave them to it. The Justfile
# exports the same variable for recipes. See docs/homebrew.md.
export HOMEBREW_NO_UPGRADE_AUTO_UPDATES_CASKS=1
export KERL_BUILD_DOCS=yes
# wx (the observer GUI) only on macOS. On Linux and WSL its configure step needs
# GL/glu.h on the system include path. Erlang 29.1.2 built without the wx driver
# there; 29.2 stops at configure instead.
if [[ $PLATFORM == "macos" ]]; then
  export KERL_CONFIGURE_OPTIONS="--disable-debug --without-javac --with-wx"
else
  export KERL_CONFIGURE_OPTIONS="--disable-debug --without-javac --without-wx"
fi
export LANG=en_US.UTF-8
export LC_ALL=en_US.UTF-8
export OP_BIOMETRIC_UNLOCK_ENABLED=true
export TERM=xterm-256color
export WORDCHARS='*?.[]~=&;!#$%^(){}<>'
export HISTFILE=${HOME}/.zhistory
export HISTSIZE=50000
export SAVEHIST=50000

# Platform-specific environment variables
case $PLATFORM in
  macos)
    export SSH_AUTH_SOCK=~/Library/Group\ Containers/2BUA8C4S2C.com.1password/t/agent.sock
    export HOMEBREW_BUNDLE_FILE=${HOME}/.Brewfile
    ;;
  wsl)
    # WSLg sets DISPLAY to its own X server. Without WSLg, use an X server on
    # the Windows host.
    [[ -d /mnt/wslg ]] || export DISPLAY=$(grep nameserver /etc/resolv.conf | awk '{print $2}'):0
    export GIT_SSH_COMMAND="/mnt/c/Windows/System32/OpenSSH/ssh.exe"
    export SSH_AUTH_SOCK=~/.1password/agent.sock
    ;;
  linux)
    export DISPLAY=:0
    export SSH_AUTH_SOCK=~/.1password/agent.sock
    ;;
esac

# Optimized PATH construction
typeset -U path  # Remove duplicates automatically

# Build path array based on platform
path=(./bin)

# User-specific paths (common)
[[ -d "${HOME}/.bin.local" ]] && path+="${HOME}/.bin.local"
[[ -d "${HOME}/.bin" ]] && path+="${HOME}/.bin"
# rustup's toolchain proxies, for every shell: a non-login shell (GNOME
# Terminal's default) skips zprofile, and a project's mise rust pin leaves
# rustup/cargo shims that fail outside it unless this is on PATH. zprofile
# moves it to the front again in login shells.
[[ -d "${HOME}/.cargo/bin" ]] && path+="${HOME}/.cargo/bin"

# Platform-specific package manager paths
if [[ $PLATFORM == "macos" ]]; then
  [[ -d "/opt/homebrew/bin" ]] && path+="/opt/homebrew/bin"
  [[ -d "/opt/homebrew/opt/openjdk/bin" ]] && path+="/opt/homebrew/opt/openjdk/bin"
  [[ -d "/opt/homebrew/opt/sqlite/bin" ]] && path+="/opt/homebrew/opt/sqlite/bin"
fi

# WSL: Add Windows interop paths
if [[ $PLATFORM == "wsl" ]]; then
  # VS Code (detect Windows user dynamically)
  _vscode=(/mnt/c/Users/*/AppData/Local/Programs/Microsoft\ VS\ Code/bin(NY1))
  (( ${#_vscode} )) && path+="$_vscode[1]"
  # Windows system utilities (clip.exe, explorer.exe, cmd.exe, pwsh.exe)
  [[ -d "/mnt/c/Windows/System32" ]] && path+="/mnt/c/Windows/System32"
  [[ -d "/mnt/c/Windows" ]] && path+="/mnt/c/Windows"
  [[ -d "/mnt/c/Program Files/PowerShell/7" ]] && path+="/mnt/c/Program Files/PowerShell/7"
  # WSL-only wrappers for Windows tools, such as `op` for the WinGet 1Password CLI
  [[ -d "${HOME}/.bin/wsl" ]] && path+="${HOME}/.bin/wsl"
  unset _vscode
fi

# mise's shims, so non-interactive shells (zsh -c, zsh-shebang just recipes)
# find mise-pinned tools; on Linux and WSL mise is their only source. After
# Homebrew, so macOS keeps Homebrew's copies first; an interactive shell's
# `mise activate` (zshrc) still puts the real install paths in front.
_mise_shims="${MISE_DATA_DIR:-${XDG_DATA_HOME:-${HOME}/.local/share}/mise}/shims"
[[ -d "$_mise_shims" ]] && path+="$_mise_shims"
unset _mise_shims

# Common paths (including standard system paths)
path+=(
  /usr/local/bin
  /usr/local/sbin
  /usr/bin
  /usr/sbin
  /bin
  /sbin
)

# Tool-specific paths (check if they exist)
[[ -d "${GOPATH}/bin" ]] && path+="${GOPATH}/bin"

export PATH

# Prefer VS Code as editor on a local GUI session, fall back to vim over SSH
# or when code is not installed. `code --wait` over SSH would block git commit,
# rebase -i, crontab, visudo, etc. waiting on a GUI window we cannot see.
if [[ -z "$SSH_CONNECTION" && -z "$SSH_TTY" ]] && command -v code >/dev/null 2>&1; then
  export EDITOR="code --wait"
  export GIT_EDITOR="code --wait"
else
  export EDITOR=vim
  export GIT_EDITOR=vim
fi
