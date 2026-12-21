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

# Platform-specific package manager paths
if [[ $PLATFORM == "macos" ]]; then
  [[ -d "/opt/homebrew/bin" ]] && path+="/opt/homebrew/bin"
fi

# WSL: Add Windows interop paths
if [[ $PLATFORM == "wsl" ]]; then
  # Windows system utilities (clip.exe, explorer.exe, cmd.exe, pwsh.exe)
  [[ -d "/mnt/c/Windows/System32" ]] && path+="/mnt/c/Windows/System32"
  [[ -d "/mnt/c/Windows" ]] && path+="/mnt/c/Windows"
  [[ -d "/mnt/c/Program Files/PowerShell/7" ]] && path+="/mnt/c/Program Files/PowerShell/7"
  # WSL-only wrappers for Windows tools, such as `op` for the WinGet 1Password CLI
  [[ -d "${HOME}/.bin/wsl" ]] && path+="${HOME}/.bin/wsl"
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

export PATH

# Machine-local environment, kept in dotfiles-private rather than here. Every
# zsh reads zshenv, scripts and `zsh -c` included, so this file must stay fast
# and silent; it runs last so it can override anything above. The if form keeps
# zshenv's own status 0 when the file is absent, for callers that source it
# under errexit.
if [[ -r ${HOME}/.zshenv.local ]]; then
  source ${HOME}/.zshenv.local
fi
