# OpenCode configuration

`opencode.json.symlink` uses native V2 ordered permissions. Shell commands,
outside-project access and subagent launches resolve to `ask` by default.
Routine inspection has narrow command-boundary allows; Git mutations,
`go env -w`/`-u`, `head`, `find` and repository-code runners require approval review.
Existing dangerous-command denies remain, with amend/no-verify/reset flags
also covered in later positions. These are lexical rules, not an exhaustive
shell or Git security model.

Global `policies` hard-deny hook bypass and common token-revealing commands
after agent rules and saved approvals, including `git commit -n` and
`git push --no-verify`. They are not an exfiltration sandbox or an exhaustive
list of ways to disable hooks.
The optional approval plugin and its provider/model configuration live in
the private overlay. Keep CLI permission mode at `prompt`, and never use
`--auto` to approve a classifier's fallback prompts.

The separate `reviewer` subagent inherits the parent model and can only
read, glob and grep. Its deny-by-default rules block edits, shells, network,
API calls and child agents. External access and sensitive `.env` reads
require approval; `.env.example` remains readable. Grep rules match queries,
not paths, so this is not complete credential isolation.

`cli.json.symlink` preserves LSD Warm, notifications and muted sound while
hiding reasoning/sidebar clutter and using unified working-tree diffs.
The session tab strip is disabled; Rex owns terminal tabs instead.
Tools remain visible in `opencode mini`; its footer shows model and usage.

The CLI-only `plugins/context-bar/tui.tsx` adds a ten-cell context bar and
used/model-limit token counts to the full TUI footer. It preserves the built-in
cost/cache/subagent information and hides on terminals narrower than 100 columns.
Colors follow the Claude statusline: green below 50%, yellow from 50%, red from
80%. Unknown usage or model limits show `ctx unknown`, not an empty bar.
Accounting matches OpenCode 2.7.0: the latest assistant step after completed
compaction, before any undo boundary, including input/output/reasoning/cache
tokens. It is a last-step estimate, not a tokenizer for newly added context.
The plugin uses the TUI's cached data only: no model calls, network, secrets,
server hooks or permission changes. Node.js 22+ runs its dependency-free tests
inside `mise run check`; OpenCode supplies its runtime Solid/TUI dependencies.

Shortcuts use the default `Ctrl+X` leader:

- `Ctrl+X`, then `D`: open diffs.
- `Ctrl+X`, then `V`: cycle transcript verbosity.
- `Ctrl+X`, then `J`: ask a side question (leaves `I` for image attachments).

`agents/sync-repo-config.py` also emits native shell ask rules for declared
mise tasks. Its `mise run task *` pattern covers the bare task and arguments.
Regeneration still backs up and replaces existing project configuration;
it does not merge hand edits. Unit tests check lexical rules, not Core's
scanner, policy precedence or durable approvals. Test those separately on
the installed OpenCode version using harmless commands.
