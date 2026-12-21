GPG_TTY=$(tty)
export GPG_TTY

setopt EXTENDED_HISTORY
setopt INC_APPEND_HISTORY
setopt SHARE_HISTORY

bindkey -e
autoload -U edit-command-line;
zle -N edit-command-line;
bindkey '^F' edit-command-line # Edit current line with C-f
bindkey '^[[1;9D' backward-word # Alt-Left
bindkey '^[[1;9C' forward-word # Alt-Right
bindkey '^[[3~' delete-char # Delete
bindkey '^[[Z' reverse-menu-complete # Shift-Tab
bindkey '^[[A' up-line-or-search # Arrow up
bindkey '^[[B' down-line-or-search # Arrow down

_currentEnvironmentName() {
  if [ -z "${CURRENT_ENVIRONMENT_NAME}" ]; then
    echo ""
  else
    echo "%{\e[38;5;250m%}[${CURRENT_ENVIRONMENT_NAME}]%{\e[39m%} "
  fi
}

# A prompt segment for ~/.zshrc.local to redefine; empty here. It runs on
# every prompt render, so a definition there must stay fast.
_prompt_local_segment() {
  :
}

setopt PROMPT_SUBST
export PROMPT='%B%c%b%f$(_prompt_local_segment)$(_currentEnvironmentName) %(?.%F{24}❯%f.%F{198}❯%f) '

source ${HOME}/.zsh/zaliases
source ${HOME}/.zsh/zcompletion

# WSL-specific optimizations
if [[ $PLATFORM == "wsl" ]]; then
  # Disable Windows PATH pollution (optional - uncomment if needed)
  # This can significantly speed up shell startup in WSL
  # export PATH=$(echo $PATH | tr ':' '\n' | grep -v "/mnt/" | tr '\n' ':' | sed 's/:$//')

  # Set umask for better Windows interop
  umask 022
fi

[[ -r ${HOME}/.zshrc.local ]] && source ${HOME}/.zshrc.local
[[ -r ${HOME}/.config/zsh-syntax-highlighting/zsh-syntax-highlighting.zsh ]] && source ${HOME}/.config/zsh-syntax-highlighting/zsh-syntax-highlighting.zsh

# Initialize mise (version manager) if available
if command -v mise &> /dev/null; then
  eval "$(mise activate zsh)"
elif [[ -x "${HOME}/.local/bin/mise" ]]; then
  eval "$($HOME/.local/bin/mise activate zsh)"
fi
