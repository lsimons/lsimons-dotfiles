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

Local sources are linked inline with line ranges, referring to this checkout rather than effective installed/private settings.
