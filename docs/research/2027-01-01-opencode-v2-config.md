# OpenCode V2 configuration for a Claude Code user

Date: 2027-01-01. Target installation: **OpenCode v2.7.0**.

## Question and conclusion

Which V2 features can mirror the useful parts of the existing Claude Code setup—better allow/deny rules, safe automatic approvals, and further UI tuning—without changing models or weakening host protections?

**Recommendation:** retain permission prompts, migrate to native V2 ordered permissions and global hard-deny policies in a separate implementation task, and tune the existing global `cli.json`. Try `opencode mini` for a Claude-like scrollback interface. **Do not treat `session.permissions: "autoaccept"` or `--auto` as safe classifier mode.** These automatically approve requests; they do not classify safety. V2 documents a permission-review plugin hook suitable for implementing a classifier, but no built-in Claude-style classifier mode or equivalent config block. [1][2][3][4]

Research only: no source, tests, live settings, providers, or model selections were changed; private overlays were not opened. Current official V2 docs are unversioned, not release-pinned to v2.7.0. “Documented” below therefore does not mean runtime-tested on this installation. Deprecated schema fields were not used to infer new V2 recommendations.

The parent session reports that installed `opencode --help` describes `--auto` as **“Auto-approve permissions that are not explicitly denied”**, corroborating the docs. It did not invoke that option or change live settings. The parent also reports `mise run ci` passed; this is repository validation, not a runtime security test of the proposed configuration.

## 1. Existing configuration: strengths and shortcomings

| Finding | Assessment and local evidence |
| --- | --- |
| V2 installation and separate UI config | Already implemented: V2 Homebrew formula / `opencode@2`, CLI/theme symlinks, and retirement of legacy config symlinks. [`opencode/install.py`, lines 31–93, 112–147](../../opencode/install.py). |
| Private server | Deliberate credential-lifetime choice, **not a sandbox**. Installer disables shared service; wrapper supplies the API-key environment and agent Git config. Official CLI supports this; pairing is unavailable while service is disabled. [`opencode/install.py`, lines 96–109](../../opencode/install.py); [`opencode/rc.sh`, lines 1–29](../../opencode/rc.sh); [5]. |
| Legacy permissions | `permission.external_directory` and `permission.bash` remain supported migration input. Their presence is **not evidence that upgrade broke enforcement**; native conversion is optional. [`opencode/opencode.json.symlink`, lines 4–101](../../opencode/opencode.json.symlink); [6]. |
| Outside-project access | Already asks. Keep this because V2 otherwise allows external directories by default. Tests protect this intent. [`opencode/opencode.json.symlink`, line 5](../../opencode/opencode.json.symlink); [`tests/test_agent_integrations.py`, lines 109–111](../../tests/test_agent_integrations.py); [1]. |
| Repository-code execution | Runners ask rather than inheriting Claude's allows. This is intentional given host-authorized shell execution. [`opencode/opencode.json.symlink`, lines 49–73](../../opencode/opencode.json.symlink); [`docs/AGENT_SANDBOX_TRUST_MODEL.md`, lines 83–118](../AGENT_SANDBOX_TRUST_MODEL.md); [1]. |
| UI | Already selects `lsd-warm`, enables notifications, disables sound. No explicit session/input/tabs/diff/mini/keybind tuning: opportunities, not defects. [`opencode/cli.json.symlink`, lines 1–10](../../opencode/cli.json.symlink); [2]. |
| Claude baseline | Template requests `permissions.defaultMode: "auto"`, supplies allow/ask/deny lists, sandbox settings, custom statusline/theme, and empty `hooks`. This records intended template behavior, not the effective live mode. [`claude/settings.json.base`, lines 13–181, 182–223](../../claude/settings.json.base); [7][8]. |
| Claude installer | Generates settings, adds signing-key sandbox read paths, and can conditionally remove denies from machine configuration. Live behavior cannot be inferred without that configuration; it was not inspected. [`claude/install.py`, lines 73–126](../../claude/install.py). |
| Repository generator | Requested `script/sync_repo_config.py` is absent. Actual file is `agents/sync-repo-config.py`; it emits V1 OpenCode task `ask` rules, backs up/replaces generated configs rather than merging hand edits, and skips this checkout. [`agents/sync-repo-config.py`, lines 125–139, 216–245, 276–304](../../agents/sync-repo-config.py). |

Specific improvements, without claiming existing rules are wholly ineffective:

1. **Use command-token boundaries.** Current `ls*`, `head*`, `git status*`, etc. can match more than the intended program/subcommand. V2 `ls *` matches `ls` and its arguments, not `lsof`. This tightening is not a behavior-preserving textual rename. [`opencode/opencode.json.symlink`, lines 8–17, 40–44](../../opencode/opencode.json.symlink); [1].
2. **Separate Git inspection from mutation.** Existing allows include branch changes, add, commit, rm, pull/rebase, and bare push. Branch deletion is not inspection; commit hooks can execute code. Asking for mutation/commit/pull is the safer staged proposal, at a workflow cost. Even inspection must not be described as sandboxed. [`opencode/opencode.json.symlink`, lines 12–18](../../opencode/opencode.json.symlink); [`docs/AGENT_SANDBOX_TRUST_MODEL.md`, lines 130–139](../AGENT_SANDBOX_TRUST_MODEL.md); [1].
3. **Review lexical flag coverage.** Current `git commit --amend*` and `--no-verify*` specify one position; later flags such as `git commit -m x --no-verify` require consideration. Push denies cover more positions but are not an exhaustive semantic policy. Aliases, global Git options, wrappers and configuration remain reasons for narrow grants. [`opencode/opencode.json.symlink`, lines 75–99](../../opencode/opencode.json.symlink); [1].
4. **Add an independent hard-deny layer.** Current denies are ordinary permissions; later agent rules can override them. Global `policies` hard-deny after permissions/saved approvals and outrank project policies. [`opencode/opencode.json.symlink`](../../opencode/opencode.json.symlink); [1][9].
5. **Do not mistake static tests for V2 integration tests.** Local `opencode_decision` is a simple glob loop over a legacy map, not the V2 scanner/normalizer, durable approval system, agent merge or policy engine. Generator tests also depend on V1 shape. [`tests/test_agent_integrations.py`, lines 693–699, 820–838](../../tests/test_agent_integrations.py); [`tests/test_sync_repo_config.py`, lines 240–267](../../tests/test_sync_repo_config.py).

## 2. Native V2 permissions and compatibility

New server examples belong in `opencode.json(c)`:

```jsonc
{
  "$schema": "https://opencode.ai/config.json",
  "permissions": [
    { "action": "shell", "resource": "*", "effect": "ask" },
    { "action": "shell", "resource": "git status *", "effect": "allow" },
    { "action": "shell", "resource": "git push *", "effect": "deny" }
  ]
}
```

Each rule requires string `action`, `resource`, `effect`; effects are `allow`, `ask`, `deny`. **Last matching rule wins**, not specificity. Claude instead uses **deny > ask > allow**: do not mechanically concatenate its lists. Whole-value wildcards are `*` (including `/`) and `?`. Shell patterns ending in ` *` also match the bare command. Paths and scanner-produced command strings are different resource types. [1][7]

| Existing V1 form | Native V2 form |
| --- | --- |
| `permission` tool map | `permissions` ordered array |
| `bash`, `task` actions | `shell`, `subagent` |
| `write` / `patch` permissions | `edit`, covering all three mutation tools |
| `agent.<id>.permission` | `agents.<id>.permissions` |
| Agent `prompt`, `disable`, `maxSteps` | `system`, `disabled`, `steps` |
| `command`, `plugin` maps/lists | `commands`, `plugins` |
| `tui.json` preferences | One global `cli.json` |

These mappings and legacy support are documented in [6]. Supported old/new fields may coexist at the top level, but valid native values win for the same canonical setting. Do not split permissions between both forms expecting additive behavior. Convert each nested agent/provider/command entry as one format; nested mixing is bounded. Preserve unrelated provider/model settings during any later migration. Existing `tui.json` is ignored once `cli.json` exists. [6]

### Defaults, merging and durable approvals

- “No match means ask” is **not** “default installation asks”: every agent starts with a broad `*/* allow`, then `.env` read prompts and `.env.example` exception. Add shell/external-directory prompts explicitly. A later broad read allow erases sensitive-file prompts unless restored afterward. [1]
- Global rules precede agent-specific rules, which append rather than replace. Custom subagents use their own permissions, **not a subset of their parent's**. Constrain children and the parent's `subagent` launch action. Session-scoped permissions are another API mechanism, not a guessed global config field. [1][4][10]
- `Allow once` applies to the request. `Allow always` saves durable, project-scoped, tool-proposed patterns, sometimes broader than the exact input. These do not override configured denies. Reject rejects all pending permission requests in that session. Review saved approvals rather than treating them as temporary. [1]
- Policies reverse ordinary configuration precedence: global outranks project; managed/system/Console authorities outrank global. Policy allow only lifts an earlier policy deny, never grants tool access. Invalid statements may be dropped with a warning, so check logs after adding critical denies. [9]
- Ordinary project settings are discovered outward to filesystem root and merged outer-to-inner; all `.opencode/opencode.json(c)` configs override direct `opencode.json(c)` configs. This makes inspecting every discovered source important. [15]

### Scanner and host trust

V2 scans compound commands across Bash, Zsh, POSIX sh and PowerShell, checks extracted subcommands/`cd` targets, and infers external directories best effort. Dynamic/unanalyzable commands fail with a scanner error if shell deny rules apply; otherwise they need whole-command and wildcard external-directory approval, neither saved as a pattern. Strict denies can therefore reject legitimate complex commands rather than prompt: test this tradeoff. [1]

**Permissions are not an OS sandbox.** Shell runs with the host user's filesystem, process and network authority. File-tool rules cannot contain a permitted shell that independently reads/writes files, and directory inference cannot recognize every dynamic path. Keep prompt-before-repository-code controls; use an independently isolated VM/container/account for untrusted code. Claude/Codex signing-key/socket exceptions in the local trust model are not an OpenCode isolation facility. [1]; [`docs/AGENT_SANDBOX_TRUST_MODEL.md`, lines 9–81, 96–144](../AGENT_SANDBOX_TRUST_MODEL.md).

Additional surfaces: `grep` resources are regexes, not paths; MCP actions are sanitized `<server>_<tool>` names (hyphens remain). `execute` is Code Mode, with nested tool checks still enforced. `opencode_api` governs Code Mode calls to OpenCode's API, is base-allowed, and is not covered by shell denies. A shell policy does not constrain every integration/API route. `doom_loop` and `lsp` are not current Core permission actions; V2 accepts legacy LSP config but does not run language servers or expose diagnostics. [1][6]

## 3. Safe auto versus autoaccept

| Mechanism | Actual meaning | Recommendation |
| --- | --- | --- |
| Claude `permissions.defaultMode: "auto"` | Background safety/intent classifier for actions it reviews, alongside deterministic rules. Distinct from bypass. Narrow shell allows can avoid classification; `autoMode.classifyAllShell` is a Claude-only setting. [7][8] | Functional comparison, not portable config. |
| OpenCode `session.permissions: "prompt"` | Interactive permission prompts remain visible. [2] | Explicitly retain. |
| OpenCode `session.permissions: "autoaccept"` | TUI automatically accepts every permission request. [2] | Not classifier mode; avoid on this credential-bearing host. |
| OpenCode `--auto` / documented `run --auto` | Automatically approves permissions not explicitly denied. [3]; installed-help observation above. | Bypass-like convenience, not risk review. |
| OpenCode all-allow permissions | Deterministic grants, not classification. [1] | Avoid blanket grants. |
| `ctx.permission.hook("evaluate", ...)` | Plugin reviews allow/ask before execution/prompt publication, may change effect to allow/ask/deny. Configured deny is final and skips the hook. [4] | Possible later classifier spike, not turnkey parity. |

Autoaccept does not negate an already resolved deny. That does **not** make it safe: normally prompted repository-code execution and external access can proceed automatically. No documented mode here adds Claude-style filesystem/network sandboxing. [1][2][3]

### If classifier parity is mandatory

The hook exposes `sessionID`, `agent`, `action`, `resources`, optional metadata/source, mutable `effect` and explanatory `message`. The official example reads session context, invokes experimental generation, parses a safety decision and changes the effect. This demonstrates an extension point, **not a shipped safety policy, validated classifier prompt or fail-closed error guarantee**. [4]

Requirements for a later spike (recommendations, not built-in guarantees):

1. Keep the client in `prompt`; do not use autoaccept to complete the design.
2. Preserve deterministic configured denies/global hard policies. Review allow decisions too if the aim is “classify all shell”; prompt-only review misses existing grants.
3. Missing context, malformed output, timeout, unavailable reviewer and low confidence must preserve/return ask, or deny unattended—not silently allow. Verify actual hook-error behavior.
4. Separate trusted user authorization from repository/web/tool text. Log concise decisions/rationale, not secrets/full contexts.
5. Test child sessions, compound commands, API/MCP routes, durable approvals, cancellation/concurrency, cost and latency. Experimental generation may change.
6. Choose any reviewer provider/model only in a separate explicit decision. None is proposed or installed here.

Plugin code/dependencies and transmitted context also need security review. Server APIs allow plugins to inspect credentials, run shells, register tools and reply to permissions. Thus do not assume agent rules sandbox plugin implementations; this conclusion follows from API capabilities, not a tested exploit. [4]

## 4. Staged recommendations and snippets

**Proposal only:** snippets are not complete live-config replacements. Review all existing fields, sources and saved approvals before implementation.

### Stage A: native rules and manual safety (P0)

First convert the **complete** legacy policy to one native array preserving order/behavior. Then review intentional tightening separately. Do not enable a short native array beside the legacy map assuming old denies remain. [6]

Illustrative conservative baseline:

```jsonc
{
  "$schema": "https://opencode.ai/config.json",
  "permissions": [
    { "action": "shell", "resource": "*", "effect": "ask" },
    { "action": "external_directory", "resource": "*", "effect": "ask" },
    { "action": "subagent", "resource": "*", "effect": "ask" },
    { "action": "shell", "resource": "git status *", "effect": "allow" },
    { "action": "shell", "resource": "git diff *", "effect": "allow" },
    { "action": "shell", "resource": "git log *", "effect": "allow" },
    { "action": "shell", "resource": "git show *", "effect": "allow" },
    { "action": "shell", "resource": "git remote -v", "effect": "allow" },
    { "action": "shell", "resource": "gh pr view *", "effect": "allow" },
    { "action": "shell", "resource": "gh pr checks *", "effect": "allow" },
    { "action": "shell", "resource": "ls *", "effect": "allow" },
    { "action": "shell", "resource": "wc *", "effect": "allow" },
    { "action": "shell", "resource": "git diff *--output*", "effect": "deny" },
    { "action": "shell", "resource": "git log *--output*", "effect": "deny" },
    { "action": "shell", "resource": "git show *--output*", "effect": "deny" },
    { "action": "shell", "resource": "git commit *--amend*", "effect": "ask" },
    { "action": "shell", "resource": "git commit *--no-verify*", "effect": "deny" }
  ]
}
```

Shapes/matching: [1]. This reduced allowlist intentionally makes branch mutation, commit/rm/pull/push, find/head and task runners prompt. Reintroduce only reviewed commands; retain the existing complete dangerous-command denies during migration. Amend ask is an **optional** change from the current deny, reflecting conditional history-preservation instructions: confirm it first. Keep the no-verify deny last so combining both flags cannot override it. Flags remain lexical, not exhaustive Git semantics.

Add global hard ceilings for genuinely non-negotiable actions. Example:

```jsonc
{
  "$schema": "https://opencode.ai/config.json",
  "policies": [
    { "action": "tool.use", "resource": "shell:git commit *--no-verify*", "effect": "deny" },
    { "action": "tool.use", "resource": "shell:git credential *", "effect": "deny" },
    { "action": "tool.use", "resource": "shell:gh auth token *", "effect": "deny" },
    { "action": "tool.use", "resource": "shell:gh auth status *--show-token*", "effect": "deny" }
  ]
}
```

Policy shape/global enforcement: [9]. This is not exhaustive exfiltration protection: host shell can reach secrets other ways. Decide separately whether short token flags, private paths, config edits, API calls, MCP mutations and force pushes are absolute denies or reviewable actions. Keep private key paths/endpoints out of public examples.

### Stage B: explicit read-only reviewer (P1)

Plan blocks normal edits, but shell remains permission-controlled. A deny-by-default reviewer is easier to reason about than a “do not edit” prompt, particularly with independent child rules. [1][10]

```jsonc
{
  "$schema": "https://opencode.ai/config.json",
  "agents": {
    "reviewer": {
      "description": "Review code without executing repository code",
      "mode": "subagent",
      "permissions": [
        { "action": "*", "resource": "*", "effect": "deny" },
        { "action": "read", "resource": "*", "effect": "allow" },
        { "action": "glob", "resource": "*", "effect": "allow" },
        { "action": "grep", "resource": "*", "effect": "allow" },
        { "action": "external_directory", "resource": "*", "effect": "ask" },
        { "action": "read", "resource": "*.env", "effect": "ask" },
        { "action": "read", "resource": "*.env.*", "effect": "ask" },
        { "action": "read", "resource": "*.env.example", "effect": "allow" }
      ]
    }
  }
}
```

No shell/edit/web/MCP/API/child-launch grant. Refine only if required. No model is set: documented subagent inheritance retains the parent's model. Descriptions guide selection; permissions enforce tool access. [10]

### Stage C: quiet review-friendly UI (P1)

Extend `opencode/cli.json.symlink` later, **not server/project config**. Preserve the current theme/notifications. All fields below are documented V2 CLI settings. [2]

```jsonc
{
  "$schema": "https://opencode.ai/v2/cli.json",
  "theme": { "name": "lsd-warm", "mode": "system" },
  "animations": false,
  "prompt": { "paste": "compact", "hints": false },
  "session": {
    "sidebar": "hide", "scrollbar": true,
    "thinking": "hide", "grouping": "auto",
    "markdown": "rendered", "permissions": "prompt"
  },
  "tabs": { "mode": "auto", "scope": "cwd", "indicators": "status" },
  "diffs": { "source": "working", "view": "unified", "wrap": "word", "tree": true },
  "attention": { "notifications": true, "sound": false },
  "mini": {
    "thinking": "hide", "tools": "show", "shell_output": "hide",
    "turn_summary": "show", "footer": "show", "splash": "hide"
  },
  "keybinds": {
    "diff.open": "<leader>d",
    "session.verbosity.cycle": "<leader>v",
    "session.aside": "<leader>i"
  }
}
```

Try `opencode mini` first. Its footer shows model/usage/context; replay restores history on resume/resize. This may meet the statusline/scrollback need without a plugin. Keep tools visible during rollout. Mini and full-TUI thinking settings are independent. [2][3]

Other useful Claude-like workflows: `/diff` with `diffs.source: "turn"` for latest-turn review; `/btw` (alias `/side`) for a context-aware question outside the main conversation; Shift+Tab to cycle agents; Ctrl+T to cycle variants; Ctrl+P → Open settings; Ctrl+F to expand permission prompts. Experimental side threads add richer panels/read tools; do not depend on them for safety. [2][11][12]

Use documented keybind IDs: unknown IDs are ignored. `keybinds.leader` defaults to Ctrl+X; timing lives separately in `leader.timeout`. Alternatives use comma-separated strings or arrays; disable with `"none"` or `false`. Check OS/terminal collisions. CLI config has no project-local layer; `OPENCODE_CLI_CONFIG_CONTENT` overrides global values while set; valid CLI edits reload live. [2][12]

Custom themes use semantic `base`, `light`, `dark` trees; do not copy Claude theme JSON. Tune existing `lsd-warm` through the official theme editor if needed. TUI-only plugins belong in `cli.json.plugins`; server plugins in `opencode.json.plugins`, with V2 entrypoints. V1 hook/plugin implementations require porting, not just renaming. Prefer built-in settings/mini before a statusline plugin. [6][13][14]

### Stage D: classifier only if required (P2)

Separate security-sensitive spike with section 3's acceptance requirements. Do not change default models/providers as part of UI or permission migration. No simple OpenCode `autoMode`, `classifier`, `safe_auto`, or Claude-style hooks config block is documented. [1][2][4]

## 5. Verification plan for later implementation

No proposed rules were exercised against the live permission engine in this research.

1. Review the full public template and private merge separately with the owner; preserve unrelated settings and a legacy copy. Documented `opencode debug config` / `debug agents` help inspect sources/resolution; redact output because config may expose credentials. [3][6]
2. Update generator/tests together if converting output, preserving task ask semantics and backup/symlink safeguards. Hand edits to generated `.opencode/opencode.json` are not merged by the next sync. [`agents/sync-repo-config.py`, lines 125–139, 216–245](../../agents/sync-repo-config.py); [`tests/test_sync_repo_config.py`](../../tests/test_sync_repo_config.py).
3. In a disposable environment without real credentials, test bare/argument matching, `ls` versus `lsof`, flag positions, compound/substitution/dynamic commands, external working directories, symlink paths and scanner failures. Verify project/agent allows cannot defeat global policies. [1][9]
4. Exercise durable always approvals and each child agent. Test both full TUI and noninteractive behavior, without enabling auto on the real host. [1][3][10]
5. Validate new features against installed v2.7.0, inspect warnings, and do not infer support from schema acceptance alone. Invalid policy statements may be dropped. [6][9]

## 6. Open questions and documentation gaps

An independent read-only verification pass checked the principal permission, policy, auto-mode and UI claims against official V2 documentation. It found an example-ordering defect (amend ask overriding no-verify deny), corrected above. It did not runtime-test the proposed settings on v2.7.0.

- **Safety target:** fewer routine prompts, or mandatory independent intent-aware review? Narrow permissions address the first now; the second needs a plugin or continued Claude use, not autoaccept.
- **Workflow tightening:** should commits/hooks, branch changes, pull/rebase and pushes remain no-prompt? Existing convenience grants are meaningful host-risk decisions.
- **History exceptions:** retain unconditional amend/force-push denies, or allow reviewed exceptions for this session's own branch? Do not weaken these silently during migration.
- **Release verification:** official docs are not pinned to v2.7.0; isolate and verify newly proposed policies/UI/hooks on that binary.
- **Depth contradiction:** config docs say General can launch subagents up to `experimental.subagent_depth`; agents/permissions docs say General cannot launch them. Use explicit `subagent` rules and verify; do not treat depth as authorization. [1][10][15]
- **Scanner example inconsistency:** permissions page nests permissions inside `policies`, but dedicated policy docs define action/resource/effect statements. Use the unambiguous top-level permissions array and statement-shaped policies above, not that nested example. [1][9]
- **Classifier failure/trust gaps:** hook docs do not establish a production fail-closed classifier or Claude equivalence. Error behavior, policy ordering, transmitted context and prompt-injection resistance remain tests, not promises. [4]
- **UI preference:** mini/full TUI, sidebar visibility, working/last-turn diffs and key collisions are subjective. Trial before adding plugins.

## Community auto-review options

The earlier conclusion means **no built-in classifier mode**, not “no ecosystem options.” Web search found several community plugins and the still-open upstream request [16]. This review inspected four initial candidates at the exact commits below (README, package metadata, implementation and tests), but did **not** install or runtime-test them on OpenCode v2.7.0. Repository activity, package publication and README examples are not security validation.

GitHub API snapshots on 2027-01-01 showed 0–12 stars among the repositories discussed here. Stars establish neither safety nor maintainer capacity; exact source pinning and treating each upgrade as a new security review are recommendations, not conclusions drawn from popularity. In particular, dyoshikawa's reviewed main-branch commit is newer than its latest `0.13.3` release, so “pin the release” and “pin the reviewed source” are not interchangeable. [17][18]

### Source-inspected candidates

| Option | Source-checked behavior | v2.7.0 confidence and concerns |
| --- | --- | --- |
| [`dyoshikawa/opencode-auto-approval-plugin`](https://github.com/dyoshikawa/opencode-auto-approval-plugin/tree/7d36f97dc1c4319dd8d7362803f5a6e31fbdd457) | Current V2 `permission.evaluate` hook in default `on-ask` mode; it acts only on `ask`, never changes configured `deny`, and leaves ask intact on deny/escalation/reviewer failure. Optional `all-tools` reviews pre-execution calls; non-allow then blocks rather than prompting. The default agent reviewer is a separate read/glob/grep/lsp-only session with all other actions and `.env` reads denied. It tracks root-session user intent separately from model-authored subagent prompts, bounds conversation, and detects changed intent/input. Backends are OpenCode/Claude/Codex agent, one-shot chat, or TypeSafe Jev/Cloudflare Clef decision models. The decision backend uses allow/deny/escalate probabilities and escalates low-confidence allow, oversized input and failures. [17] | **Best of these four for a disposable spike.** Package `0.13.3` declares `@opencode/plugin >=2 <3` and develops against 2.6.7; therefore 2.7.0 is semver-compatible but untested here. It has the broadest focused test suite, including V2 deny preservation, ask fallback, subagent/root intent, concurrent calls, mutation races, reviewer isolation, malformed/timeout/oversize decision replies and probability thresholds. A release history exists and MIT applies. Pin an exact reviewed release/commit, not `latest` or model aliases. Agent review costs a model turn and may inspect workspace text; chat/decision modes send operation/user context—and potentially edit contents—to another endpoint. The README's measured Clef 0.2–0.9s and Claude Haiku ~4s/$0.001 are author measurements, not reproduced here. [17][18] |
| [`agogo233/opencode-auto-permissions`](https://github.com/agogo233/opencode-auto-permissions/tree/7d55723bf53e8eedd24c788aa7d66a2d8a380bc2) | Ask-only design: deterministic fast paths plus a hidden one-step, tool-free reviewer. Explicit denies remain upstream; model failure rejects rather than allowing, with optional same-session fallback model and guarded session-pattern reuse. It distinguishes user context from plugin denial continuations and offers privacy-minimized audit records/shadow mode. However its own recommended setup broadly allows routine edits/tests/builds and statically permits some reads/external roots; those grants are outside reviewer scope. [19] | **Do not spike unchanged on v2.7.0.** Although the README says “stable + V2,” source imports old `@opencode-ai/plugin`; package `0.2.15` pins beta API packages and its documented real-TUI baselines are stable 1.18.12 and V2 beta `202608110357`, not current `@opencode/plugin` V2. Its V2 path is a TUI event/reply adapter rather than the current server `permission.evaluate` API. It has substantial unit tests but no GitHub releases in this repository snapshot, and no v2.7.0 evidence. MIT; pinning would require a commit/package integrity decision. [19] |
| [`Widowan/opencode-auto-mode`](https://github.com/Widowan/opencode-auto-mode/tree/53f29f668c8eca90bf4c7a815c8d2a4439922b7a) | Current V2 `permission.evaluate` plugin; default scope reviews both resolved allow and ask after static tiers. Its source handles static auto-deny before checking the incoming effect, and the denial backstop can turn that result into ask: do not infer a universal incoming-deny invariant. Core's documented exclusion of final denies from this hook limits exposure, but still needs runtime verification. Chat review is two-stage and errors/uncertainty fall back to ask. Its decision backend asks separate harmful/authorized predicates and asks on ambiguous/missing/error results. It strips assistant prose/output from the transcript, retaining recent user messages and tool calls. [4][20] | **Interesting prototype, not suitable unchanged for this host.** Default static rules auto-allow broad lexical prefixes such as `cat`, `find`, `env`, `git branch`, package audit and every read/glob/grep/websearch; in-project edits are auto-allowed. It also implements “allow everything this session,” remembered always patterns and temp-file state/logging. These convenience paths can bypass the classifier and are a poor fit for credential-bearing host assumptions. No release, not npm-published per README, a very new repository, and tests are meaningful but much narrower than dyoshikawa/nuxlic. Package `0.5.2` depends on `@opencode/plugin ^2.0.14`, so likely API-compatible with 2.7.0 but runtime-untested here. Decision URLs/keys are configurable with no source-checked endpoint-origin/redirect guard comparable to dyoshikawa's. MIT. [20] |
| [`nuxlic-sh/opencode-auto-mode`](https://github.com/nuxlic-sh/opencode-auto-mode/tree/8971af1171825ae4e7153c3e5bb961287607c83e) | Reviews every tool in `tool.execute.before`, converts native asks to allows while preserving deny, and blocks (not asks) on classifier errors. It isolates a tool-free reviewer; separates encoded user authorization from untrusted assistant/project/Git context; redacts secret-shaped values; canonicalizes filesystem/symlink targets; and blocks when redaction/truncation makes the operation incomplete. Its single large test file exercises injection delimiters, dynamic shell, secrets, malformed verdicts, size limits and symlink/path escapes. [21] | **Strong defensive source, wrong plugin generation for v2.7.0.** Package `0.1.0` imports and peers only `@opencode-ai/plugin >=1.18.4` and mutates legacy `config.permission`; it does not ship a current `@opencode/plugin` V2 entrypoint. README claims should not override that package/source evidence. It has no releases and only a two-day activity window at the snapshot. Static allows (including local patch and selected shell metadata reads) still require policy review. Porting rather than installing would be a separate security project. MIT. [21] |

The current official V2 hook runs after rules are resolved but before execution/prompt publication, sees allow/ask but not final deny, and can return allow/ask/deny. This avoids relying on a later client-side permission reply, but does not by itself prove a plugin implementation safe. The installed v2.7.0 still needs a runtime compatibility test because current docs and these packages are not release-pinned to that binary. [4]

### Trust, scope and cost comparison

- **Ask-only is prompt automation, not full Claude parity.** It preserves explicit deny and touches only contextual asks, but existing static allows remain unreviewed. Reviewing allow as well adds latency/cost to nearly every call. Dyoshikawa offers both scopes with distinct failure behavior; Widowan defaults to review-all only after its own broad static tiers; agogo is ask-only; nuxlic bypasses native asks and gates tools pre-execution. [17][19][20][21]
- **Classifier isolation is necessary but insufficient.** A tool-free reviewer cannot execute operational tools; a read-only reviewer still executes its permitted inspection tools. Neither design prevents untrusted repository text from steering the verdict. Dyoshikawa separates root user intent and untrusted context and tests concurrent intent changes, but its `.env` restriction is on the read action, exempts `.env.example`, and does not establish credential isolation across grep/lsp. Nuxlic labels/encodes authorization versus untrusted sections and redacts aggressively. Widowan removes assistant prose/output but includes tool-call summaries. Agogo's README/source describe a small recent window and denial-message filtering. None was adversarially runtime-tested here. [17][19][20][21]
- **Failure policy differs.** Dyoshikawa `on-ask` leaves a human ask on failure; Widowan asks; agogo and nuxlic reject/block. Ask is fail-safe only while the client remains in `prompt`: upstream issue #37564 notes that `--auto` auto-accepts a fallback prompt, reopening the gap. Do not combine any ask-fallback classifier with `--auto`/`autoaccept`. [16]
- **Static allow is the main local pitfall.** A lexical “read-only” shell command can read credentials or execute through flags/config/plugins, and in-project edit does not imply harmlessness. Widowan's source labels prefix matches for `find`, `env` and `git branch` as safe: that covers potentially executing `find -exec`, credential-printing `env`, and mutating `git branch -D` without model review when no separate deny intervenes (source-derived examples, not executed). Prefer a spike with static fast paths disabled/minimized and hard denies retained. Do not adopt Widowan's broad defaults or agogo's README permission example as the host baseline. [19][20]
- **Reviewer/provider choice is a separate data-boundary decision.** Reusing the session model is easy but duplicates cost/latency and may mix reviewer context with a general model. A fixed cheap model is more predictable but needs explicit capability testing. Decision backends can be sub-second and probabilistically gated, but send serialized operations/context to their endpoint and cannot inspect files unless supplied. Pin the decision-model version and threshold; never put API keys in committed plugin options. [17][20]
- **Prefer dyoshikawa's OpenCode reviewer runtime for the first spike.** Its README warns that the optional Claude/Codex SDK runtimes can read outside the project; Codex's own user/system configuration (including MCP) still loads. Those backends add optional SDK dependencies and a different trust boundary, rather than strengthening the OpenCode reviewer's narrowly permitted tools. The package's sole ordinary runtime dependency is exact-pinned `zod`; optional SDK/plugin peers are version ranges. Widowan has a ranged V2 plugin dependency and UI peers; agogo/nuxlic depend on older API generations. [17][19][20][21]

Claude's first-party description explains why a single action prompt is not equivalent to Claude Code auto mode: its design first probes incoming context for prompt injection, then classifies transcript plus proposed action with a separate classifier whose reasoning is hidden from the coding agent, using a fast stage before a reasoning stage. Anthropic reported a 17% false-negative rate on 52 historical over-eager cases, 5.7% on 1,000 synthetic exfiltration cases, and 0.4% false positives on 10,000 real transcripts for the **full pipeline**. Those are March 2026 evaluation results on stated samples—not a guarantee for current Claude, OpenCode plugins, other models or this workload—and Anthropic explicitly says auto mode does not replace careful human approval for high-stakes work. [26]

Dedicated decision models offer a useful alternative to parsing an LLM's confidence statement: TypeSafe Jev and Cloudflare Clef return typed judgments and probability distributions. Their own documentation cautions that calibration is a property of groups of predictions, not a correctness guarantee for any individual action. Application code must own permission checks, deterministic vetoes and side effects, and thresholds need validation against labeled examples from our workload. A model's `0.9` allow probability must not be treated as proof that a consequential command is safe. [30][31]

### Shortlist and spike recommendation

Independent read-only verification confirmed the principal API-generation warnings, shortlist and historical benchmark caveats. It identified overstatements about read-only tool isolation and Widowan's incoming-deny invariant, corrected here. Local clones of Dyoshikawa, Noppu and Widowan match the cited source SHAs; only their files were read, with no dependency installation or code execution.

1. **Spike dyoshikawa first, only in a disposable credential-free environment.** Pin an exact reviewed artifact (not the ambiguous phrase “`0.13.3`/commit”), start with `on-ask`, no blanket OpenCode auto mode, no broad new allows, no external reviewer directories, and a deliberately selected/pinned reviewer backend. Acceptance must verify v2.7.0 loading, configured-deny finality, malformed/timeout/provider outage behavior, subagents, context injection, secret/edit transmission, compound shell, external symlinks, concurrency and auditability. Source quality makes this the strongest requested candidate for that experiment; it does not make it ready for this credential-bearing host. [17][18]
2. **Spike Noppu as the close ask-only comparison.** Source at `7e7eb4a` uses current V2 `permission.evaluate` and normally intercepts only `ask`; configured deny remains unchanged. Its reviewer session denies every action/resource except a structured decision tool, replaces context/tools, and an execute-before guard forbids operational tools. Missing/disposed event streaming, concurrency exhaustion, cancellation, or a changed request snapshot deny rather than allow; outcomes can otherwise be allow/deny/ask. README/package claims support `>=2.0.22 <3`, real-host testing through 2.6.6, and a specific 2.7.0 session-steering defense. This is credible source evidence, but still not a v2.7.0 runtime result here. Its ask-only scope also leaves existing allows outside review. [22][27]
3. **Keep Widowan as a UI/decision-backend reference, not the safety baseline.** Its ask fallback and authorization predicate are useful, but broad static allows/session bypasses and immaturity conflict with this host. [20]
4. **Do not install agogo or nuxlic on v2.7.0 without a current-V2 port/audit.** Their defensive ideas/tests may inform a design, but their package/API metadata does not establish compatibility. [19][21]

Two secondary source sets from the broader ecosystem search may merit later audit: `ocportal-dev/oc-permissions-classifier` (ask-only, confidence gate, redaction/audit, but its README broad-allow example and interaction with `--auto` require caution) and `jdjkelly/opencode-auto-approve` (allow-only review and project-local plugin settings reportedly permit weakening policy). `aaryan-rampal/jev-auto-mode` is a poor fit because its README says edits are automatically approved and evidence is sent unredacted to TypeSafe. `atvari-eu/opencode-decisions` has the largest star count in this small set and broader System One functionality, but its automatic model routing, question answering, compaction and screening expand scope beyond the requested no-model-switch classifier; consider it only as a separately audited complement. These are leads, **not source-checked conclusions in this pass**. [23][24][25][28]

OpenGuardrails is another broader architecture, not a drop-in shortlisted plugin: its OpenCode material uses V1 plugin/permission shapes and documents testing against 1.19.6, while adding a gateway/runtime and configurable open/closed failure behavior. An older upstream mention does not establish direct V2.7.0 safety compatibility. It would require its own V2 and data-boundary audit before consideration. [29]

Upstream issue #37564 remains open as of 2027-01-01, assigned, last updated 2026-12-27, with no shipped native mode. Its request is specifically for unsafe calls to fall back to ask. A bot-provided sample gates only resolved allows and explicitly warns not to combine it with `--auto`; it also notes that the earlier native V1 PR #39015 closed when development moved to V2 and needs porting. Discussion raises unresolved allow-versus-ask scope, user-intent context, subagents and observability; individual comments are proposals, not established implementation facts. An upstream implementation would reduce plugin API risk, but it would still need policy, provider, prompt-injection and v2.7.0 validation. [16]

## Sources

Official V2 pages fetched 2027-01-01 through their Markdown representations. Canonical links below are not V1 documentation or deprecated schema examples.

1. [OpenCode permissions](https://opencode.ai/docs/permissions/): rules/actions/defaults, scanner, directories, agents, approvals, policy relationship.
2. [CLI settings](https://opencode.ai/docs/cli/config/): global file, autoaccept, UI/mini fields, inline overrides, keybind shapes, live reload.
3. [CLI commands](https://opencode.ai/docs/cli/commands/): run auto, mini, debug.
4. [Server plugins](https://opencode.ai/docs/build/plugins/server/): evaluate hook, shell/tool hooks, generation, session permissions, credential APIs.
5. [CLI background service](https://opencode.ai/docs/cli/#background-service): private/shared servers, disabling service, pairing limitation.
6. [V1 → V2 migration](https://opencode.ai/docs/migrate-v1/): legacy support, native names, mixing limits, plugin/API/UI breaks, unsupported fields.
7. [Claude Code permissions](https://code.claude.com/docs/en/permissions): deterministic precedence, classifier versus bypass. Comparison only, not an OpenCode field reference.
8. [Claude auto-mode config](https://code.claude.com/docs/en/auto-mode-config): classifier rules/environment and classifyAllShell. Comparison only.
9. [OpenCode policies](https://opencode.ai/docs/policies/): hard statements, warnings and authority precedence.
10. [Agents](https://opencode.ai/docs/agents/): built-ins, modes, child permissions/model inheritance, native fields.
11. [TUI](https://opencode.ai/docs/cli/tui/): commands, side questions, agent cycling.
12. [Keybinds](https://opencode.ai/docs/cli/keybinds/): exact IDs, syntax, defaults.
13. [CLI theme](https://opencode.ai/docs/cli/theme/): semantic tokens, files and mode.
14. [TUI plugins](https://opencode.ai/docs/build/plugins/cli/): UI APIs and TUI-only loading.
15. [Config](https://opencode.ai/docs/config/): file precedence, native categories, experimental depth/todo.
16. [OpenCode issue #37564](https://github.com/anomalyco/opencode/issues/37564): open upstream auto-mode request and design discussion, fetched 2027-01-01.
17. [dyoshikawa source snapshot `7d36f97`](https://github.com/dyoshikawa/opencode-auto-approval-plugin/tree/7d36f97dc1c4319dd8d7362803f5a6e31fbdd457), committed 2026-12-31: README, package metadata, V2 hook, reviewer/context/decision implementations and tests.
18. [dyoshikawa v0.13.3](https://github.com/dyoshikawa/opencode-auto-approval-plugin/releases/tag/v0.13.3): latest repository release at review time, published 2026-10-31.
19. [agogo233 source snapshot `7d55723`](https://github.com/agogo233/opencode-auto-permissions/tree/7d55723bf53e8eedd24c788aa7d66a2d8a380bc2), committed 2026-12-10: README, package metadata, server/TUI adapters, reviewer/policy/context and tests.
20. [Widowan source snapshot `53f29f6`](https://github.com/Widowan/opencode-auto-mode/tree/53f29f668c8eca90bf4c7a815c8d2a4439922b7a), committed 2026-12-28: README, package metadata, permission hook, static tiers, reviewer/decision/transcript code and tests.
21. [nuxlic-sh source snapshot `8971af1`](https://github.com/nuxlic-sh/opencode-auto-mode/tree/8971af1171825ae4e7153c3e5bb961287607c83e), committed 2026-07-21: README, package metadata, implementation and tests.
22. [`noppu-labs/opencode-permission-reviewer`](https://github.com/noppu-labs/opencode-permission-reviewer): README, compatibility and safety documentation.
23. [`ocportal-dev/oc-permissions-classifier`](https://github.com/ocportal-dev/oc-permissions-classifier): secondary lead, not implementation-audited here.
24. [`jdjkelly/opencode-auto-approve`](https://github.com/jdjkelly/opencode-auto-approve): secondary lead, not implementation-audited here.
25. [`aaryan-rampal/jev-auto-mode`](https://github.com/aaryan-rampal/jev-auto-mode): secondary lead rejected provisionally from README behavior/data-boundary claims; implementation not audited here.
26. [Anthropic, “How we built Claude Code auto mode”](https://www.anthropic.com/engineering/claude-code-auto-mode), published 2026-03-25: two-layer architecture, evaluation samples/results and high-stakes caveat.
27. [Noppu source snapshot `7e7eb4a`](https://github.com/noppu-labs/opencode-permission-reviewer/tree/7e7eb4a606dca44f7935650b94211d35f5edb937): V2 permission hook, isolated review session/hooks and outcome handling; source-inspected but not runtime-tested here.
28. [`atvari-eu/opencode-decisions`](https://github.com/atvari-eu/opencode-decisions): broader decision-model integration lead; README scope only in this pass.
29. [OpenGuardrails OpenCode integration](https://openguardrails.com/docs/opencode): broader gateway integration documented against OpenCode 1.19.6; not audited or tested here.
30. [TypeSafe System One concepts](https://docs.typesafe.ai/concepts/system-one) and [Judgments, not decisions](https://docs.typesafe.ai/best-practices/judgments-not-decisions): typed judgments, calibration caveats and code-owned decisions.
31. [Cloudflare decision models](https://developers.cloudflare.com/workers-ai/concepts/decision-models): typed output and calibration limitations, workflow-specific evaluation, and human review for consequential actions.

Local sources are linked inline with line ranges, referring to this checkout rather than effective installed/private settings.
