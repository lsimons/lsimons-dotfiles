# Route git inside Copilot CLI sessions to the AI-specific git config so
# commits are signed with an on-disk SSH key (ssh-keygen) instead of
# op-ssh-sign -- no 1Password prompt mid-session. Mirrors the git-config-ai
# routing in the claude, codex, and pi-coding-agent topics. Copilot CLI has
# no config env block, so we scope GIT_CONFIG_GLOBAL to the launched process
# (like opencode/rc.sh / codex/rc.sh). Requires the git topic's config.ai.
#
# A sandboxed session replaces GIT_CONFIG_GLOBAL, which would leave commits
# silently unsigned. GIT_CONFIG_PARAMETERS survives, so signing is required
# there too and such a commit fails instead.
#
# Deny rules exist only as launch flags, so this also passes the ones
# install.py derives from Claude Code's settings.
copilot() {
  local config="${XDG_CONFIG_HOME:-$HOME/.config}" rule key
  local params="${GIT_CONFIG_PARAMETERS-}"
  local flags=()
  if [ -r "$config/copilot-dotfiles/deny-tools" ]; then
    while IFS= read -r rule; do
      flags+=("--deny-tool=$rule")
    done <"$config/copilot-dotfiles/deny-tools"
  fi
  if key=$(git config -f "$config/git/config.ai" user.signingkey 2>/dev/null); then
    params="${params:+$params }'commit.gpgsign'='true' 'gpg.format'='ssh' 'user.signingkey'='$key'"
  fi
  GIT_CONFIG_PARAMETERS="$params" GIT_CONFIG_GLOBAL="$config/git/config.ai" command copilot "${flags[@]}" "$@"
}
