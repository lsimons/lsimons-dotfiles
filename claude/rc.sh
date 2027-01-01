# `claude-litellm` runs the host's Claude Code against the LiteLLM proxy;
# plain `claude` keeps its normal login. Same ~/.claude (settings, skills,
# history), with settings.litellm.json layered on top through --settings.
# That file holds the proxy URL and model names and comes from the private
# overlay (see link_litellm_settings in install.py).
#
# The API key is fetched from 1Password just before launch, as in
# codex/rc.sh: a machine with no "providers.litellm" config fails closed.
# ANTHROPIC_AUTH_TOKEN takes precedence over the saved claude.ai login for
# this process only. Commands Claude runs inherit it; see
# docs/AGENT_SANDBOX_TRUST_MODEL.md.
#
# `command claude`, not `claude`: claude-docker/rc.sh may redefine the
# latter to run in a container.
claude-litellm() {
  local settings="$HOME/.claude/settings.litellm.json"
  if [ ! -r "$settings" ]; then
    echo "claude-litellm: $settings not found; it is installed from the private overlay" >&2
    return 1
  fi
  local cred_output
  cred_output=$(python3 "$HOME/.dotfiles/script/provider_credential.py" litellm) || return 1
  local PROVIDER_CREDENTIAL_OP_ACCOUNT PROVIDER_CREDENTIAL_OP_REF
  eval "$cred_output"
  local api_key
  api_key=$(OP_ACCOUNT="$PROVIDER_CREDENTIAL_OP_ACCOUNT" op read "$PROVIDER_CREDENTIAL_OP_REF") || return 1
  [ -n "$api_key" ] || return 1
  ANTHROPIC_AUTH_TOKEN="$api_key" command claude --settings "$settings" "$@"
}
