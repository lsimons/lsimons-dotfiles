# OpenAI Codex

The Codex CLI with the shared instructions and skills and the AI Git config.

## Models

The model catalog lists only the current GPT-6 and Claude 5.5 proxy models,
with `azure/gpt-6-1-sol` first (the catalog default). The private overlay
sets the active model and provider. Older entries in `codex/models.json.base`
are compatibility templates for the generator, not installed model choices.

## Themes

Codex installs the LSD Warm Light and Dark TextMate themes into
`~/.codex/themes`; Light is the default. Use `/theme` to preview or switch
to `lsd-warm-dark`. The themes reuse Claude Code's palette for syntax,
diff backgrounds and supported UI accents; they do not reproduce every
Claude UI element. Pair them with the matching terminal theme for the
terminal background and ANSI colours.

## Footer

The native footer shows model/reasoning, directory, branch, remaining context
and `Est. $… session · $…/mo`, using local Codex logs and `ccusage` offline
pricing. These are API-price estimates, not subscription charges or invoices;
unknown models are labelled `incomplete pricing`. For proxy model aliases,
configure `ccusage` pricing overrides privately rather than inventing rates.
Session costs refresh every 5 seconds; the calendar-month total (local timezone,
this machine's logs, including archived sessions) refreshes every minute.
Reports run in the background and failures show `unavailable`, not a false zero.
The installer enables the custom-statusline feature (Codex 0.171.0+)
and registers the provider in the user config. Restart Codex after installing;
`/statusline` can select **Codex session and monthly costs** or the built-in footer.
Welcome tooltips are off.

## Approvals

Eligible approval requests use Auto-review, with the workspace-write
sandbox still enforced. Provider-qualified proxy models review with the
selected model rather than requiring `codex-auto-review` on the proxy.
Live reviewer availability depends on the provider; use `/status` to check
the active permissions and `/approve` to inspect review denials. To return
to manual review, set `approvals_reviewer = "user"` in the base config.
See [the sandbox trust model](../docs/AGENT_SANDBOX_TRUST_MODEL.md) for the
command-rule boundaries.
