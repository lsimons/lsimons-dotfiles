# On a machine with claude.dockerByDefault, `claude` in an interactive
# shell runs Claude Code in claude-docker, and `claude-local` runs the host
# install. Functions rather than a ~/.local/bin/claude shim: the official
# installer owns that path, and scripts calling `claude` keep the host one.
# claude-docker/install.py writes the marker; see DEFAULT_MARKER there.
#
# claude-local loads only the user's settings (--setting-sources user): a
# directory claude-docker has mounted is one the container can write, and
# its .claude/settings*.json could otherwise give the host session hooks, a
# status line command, env or auto-approved .mcp.json servers. Run
# `command claude` for the host install with project settings.
if [ -f "${XDG_CONFIG_HOME:-$HOME/.config}/claude-docker/default-claude" ]; then
  claude() {
    claude-docker --gh --glab "$@"
  }
  claude-local() {
    command claude --setting-sources user "$@"
  }
fi

# With claude-docker installed, any checkout may be a workspace a container
# session has written, and a repository's core.fsmonitor runs a command on
# every `git status`, which the bash-it and Oh My Zsh prompts run on each
# prompt. Command-scope config (GIT_CONFIG_COUNT/KEY/VALUE) beats any
# repository's, so append core.fsmonitor=false to it, once, for every git
# this shell starts. It also turns off an fsmonitor you set on purpose.
if command -v claude-docker >/dev/null 2>&1; then
  _claude_docker_n=${GIT_CONFIG_COUNT:-0}
  case "$_claude_docker_n" in
    '' | *[!0-9]*)
      echo "claude-docker/rc.sh: GIT_CONFIG_COUNT=$GIT_CONFIG_COUNT is not a number; core.fsmonitor not overridden" >&2
      ;;
    *)
      _claude_docker_i=0
      _claude_docker_have=0
      while [ "$_claude_docker_i" -lt "$_claude_docker_n" ]; do
        _claude_docker_key=
        eval "_claude_docker_key=\${GIT_CONFIG_KEY_$_claude_docker_i:-}"
        if [ "$_claude_docker_key" = core.fsmonitor ]; then
          _claude_docker_have=1
        fi
        _claude_docker_i=$((_claude_docker_i + 1))
      done
      if [ "$_claude_docker_have" = 0 ]; then
        export "GIT_CONFIG_KEY_$_claude_docker_n=core.fsmonitor"
        export "GIT_CONFIG_VALUE_$_claude_docker_n=false"
        export GIT_CONFIG_COUNT=$((_claude_docker_n + 1))
      fi
      ;;
  esac
  unset _claude_docker_n _claude_docker_i _claude_docker_have _claude_docker_key
fi
