# Claude Code

The Claude Code CLI and its configuration, `claude-litellm`, and `ccusage` (an
npm tool through mise) for the status line's monthly spend. To run Claude in a
container or sandbox, see [claude-docker](../claude-docker/README.md) and
[claude-sbx](../claude-sbx/README.md).

## Claude Code through LiteLLM

`claude` keeps its normal login. `claude-litellm` runs the same host install
against the LiteLLM proxy, for that one process: it reads the API key from
1Password (see [Provider credentials](../docs/MACHINE_CONFIG.md#provider-credentials-providers)) and
adds `~/.claude/settings.litellm.json` with `--settings`. Everything else in
`~/.claude` is shared. It always runs on the host, never in claude-docker.

The settings file comes from the private overlay. It needs:

- `env.ANTHROPIC_BASE_URL`: the proxy, without `/v1`.
- `env.ANTHROPIC_DEFAULT_{OPUS,SONNET,HAIKU}_MODEL`: the proxy's names for the
  models behind `opus`, `sonnet` and `haiku`. Use the `-invoke` variants: auto
  mode's safety check runs on the server, and the proxy's other Claude routes
  drop it, so auto mode refuses commands there.
- `modelOverrides`: each Anthropic model ID mapped to the same proxy name, so
  Claude Code recognizes the model and its context window.

`/status` shows the base URL and whether `Auto mode server` is enabled.

## Deny rules (`claude.removeDenyRules`)

`"claude": {"removeDenyRules": true}` in the machine's profile drops the
`permissions.deny` list from `~/.claude/settings.json` and
`~/.claude/settings.docker.json`.
