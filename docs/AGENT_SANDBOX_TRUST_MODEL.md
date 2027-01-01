# Agent sandbox trust model

What the coding-agent sandboxes (Claude Code, Codex) are allowed to touch
on the host, and why. Both `claude/settings.json.base` and
`codex/config.toml.base` grant two broad permissions beyond a typical
sandbox default. This document records the reasoning so the trade-off
isn't re-litigated (or silently narrowed) by accident.

This is about the *sandbox's* reach into the host — not about the VM
setup in [`AGENT_SETUP.md`](./AGENT_SETUP.md), which is a separate,
stronger isolation boundary for a dedicated bot account.

## 1. Read access to the private SSH signing key

`sandbox.filesystem.allowRead` in the generated `~/.claude/settings.json`
lists:

- `~/.ssh/<aiKey>` — the **private** half of the dedicated agent
  signing key, named after the machine's `ssh.aiKey` and added by
  `claude/install.py`
- `~/.ssh/<aiKey>.pub` (added likewise) and
  `~/.config/git/allowed-signers` (from `claude/settings.json.base`)

**Why:** git commit signing (`git config commit.gpgsign` with
`gpg.format = ssh`) needs to read the private key at commit time. If the
sandboxed process can't read it, every sandboxed `git commit` either
fails or has to shell out unsandboxed just to sign, which defeats the
point of sandboxing commits in the first place.

**Accepted risk:** any sandboxed agent process — including a
compromised or misbehaving one — can read this key. It can sign
arbitrary commits as the agent identity, or exfiltrate the key itself
(e.g. over an allowed network domain, or by writing it somewhere it can
later retrieve it). The key is scoped to the dedicated AI
signing identity, not a human's primary key, which bounds the blast
radius to "commits attributed to the bot" rather than to Leo.

**Why not a narrower alternative:** the safer shape is a small signing
helper/agent outside the sandbox that receives a digest and returns a
signature, so the sandbox never sees key material. This was not built
because it adds a process boundary and IPC just to protect a key whose
compromise only lets an attacker sign bot-attributed commits — mitigated
today by the dedicated identity, branch protection, and code review
before merge. Revisit if the bot identity ever gets broader push/merge
rights, or if the key is reused for anything beyond commit signing.

## 2. Unrestricted Unix-domain socket access

`claude/settings.json.base` sets `sandbox.network.allowAllUnixSockets:
true`; `codex/config.toml.base` sets
`features.network_proxy.dangerously_allow_all_unix_sockets = true` (the
name is Codex's own naming, not this repo's judgment on the setting).

**Why:** the tools agents need to run day-to-day talk to local services
exclusively over Unix-domain sockets — the SSH agent (`SSH_AUTH_SOCK`,
including 1Password's SSH agent socket), the 1Password CLI/desktop app
integration, Docker's daemon socket, and similar. There is no small,
stable list of "the sockets an agent needs" — it depends on which CLI
the agent invokes, and 1Password/Docker/etc. don't publish a fixed
socket path guaranteed across versions. Blocking all sockets by default
and allowlisting per-tool would break normal workflows (`git push` over
SSH, `op` calls, `docker build`) until each one is individually
diagnosed and added.

**Accepted risk:** a sandboxed agent can reach any local Unix socket,
not just the ones it legitimately needs. In practice that means it can
talk to the SSH agent (sign/use loaded keys), the 1Password CLI socket
(read secrets the desktop app has unlocked), the Docker daemon (run
containers, mount host paths), and any other local service that happens
to be listening. This is a wide grant of local blast radius if an agent
process is compromised or goes rogue.

**Why not a narrower alternative:** an explicit per-socket allowlist
(SSH agent + 1Password + Docker, deny the rest) is the obvious
least-privilege fix, but no current incident or threat model justifies
the added complexity and maintenance burden — new sockets show up
whenever a tool is upgraded or a new local service is installed,
turning the allowlist into an ongoing chore. Revisit if agent tooling
ever runs against untrusted/third-party input at scale, or if a
sandbox-escape-via-socket incident (here or elsewhere) makes the
generic grant look too risky to keep.

## 3. Allow rules: what runs without a prompt, and where

Each agent's allow rules mean something different, so the same command
list cannot be copied between them:

| Agent | File | Rule language | What `allow` means |
| --- | --- | --- | --- |
| Claude Code | `claude/settings.json.base` | `Bash(...)` globs; deny > ask > allow | No prompt; runs in the sandbox, and an allowlisted command that fails there is retried unsandboxed with no prompt (see `claude/sandbox-tls-gotcha.md`) |
| Codex | `codex/rules/dotfiles.rules` | `prefix_rule` on argv, any trailing args; strictest match wins | No prompt **and outside the sandbox** |
| OpenCode | `opencode/opencode.json.symlink` | Native `permissions` globs; last match wins, plus global hard-deny `policies` | No prompt; OpenCode has no sandbox at all |

Rules that follow from that:

- **Nothing that executes repository code runs outside a sandbox
  without a prompt.** Build, test, lint and task runners (`cargo`,
  `go test/build/vet`, `pnpm`, `uv run`, `mise tasks`, `python3 -m`)
  have no Codex allow rule, so they run inside the workspace-write
   sandbox (still no prompt); OpenCode resolves them to `ask`, which an
   optional approval-review plugin may approve or leave for a human.
   `cargo` and `rustc`
  count too: `rust-toolchain.toml` can point rustup at a toolchain inside
  the repository. This repository's own `.codex/rules/default.rules` is
  empty for the same reason: `script/check.py` runs `tests/`, and the
  sandboxed agent can edit both. Claude keeps its runner allows: its
  unsandboxed retry is an accepted risk (threat model N3).
- **A glob or prefix cannot say "without this flag".** Where a command
  has a dangerous flag, the rule is removed (Codex: `find`, `git
  log/diff/show` for `--output=<file>`, `gh auth status` for
  `--show-token`) or paired with a deny (Claude and OpenCode: `find
  -exec/-ok/-delete/-fprint*/-fls`, `git log/diff/show --output`, Claude:
   `gh auth status -t`, `git credential`). OpenCode also hard-denies
   hook-bypass and token commands through global policies; ordinary
   project/agent allows and saved approvals cannot lift those ceilings.
   Codex's forbidden rules for
  token flags only see them in one argv position; the sandbox is the
  backstop for the rest.
- **No `gh api` allow rules.** A path glob such as
  `gh api repos/*/contents/*` also matches `-X PUT`, `-f`, `--input` and
  a `?…` suffix that routes to another endpoint, so "read-only" could not
  be expressed. Claude sends `gh api` to the classifier and asks for any
   call with a method, field or input flag; OpenCode resolves them to `ask`.

Known residuals:

- Codex routes eligible approval requests to Auto-review while keeping the
  workspace-write sandbox. Provider-qualified proxy models explicitly review
  with their own model rather than assuming the proxy serves
  `codex-auto-review`. This is a separate review invocation, not a blanket
  allow. `git commit --amend` prompts for review against `AGENTS.md`'s
  history-preservation conditions; `--no-verify` remains forbidden. Prefix
  rules see flags only in their listed positions, so this is not a complete
  flag parser.
- Codex allows `git commit` outside the sandbox, and commit hooks run.
  This relies on Codex keeping `.git/` read-only in the sandbox, so the
  agent cannot set `core.hooksPath` itself; a repository whose hooks
  path already points at tracked files (husky, lefthook) still runs
  workspace-editable hooks unsandboxed on commit.
- OpenCode exports `LITELLM_API_KEY` to every command it runs (see
  `opencode/rc.sh`). With no sandbox, those commands could reach the key
   anyway; the control is that repository code resolves to `ask` first,
   rather than a static allow. If an approval-review plugin is enabled,
   its classifier can approve that request; uncertainty must still prompt.
  `opencode/install.py` disables OpenCode 2's shared background service, so
  the key lives only in a private server that ends with the session.
- `claude-litellm` (`claude/rc.sh`) likewise passes the proxy key to Claude
  Code as `ANTHROPIC_AUTH_TOKEN`, which the commands it runs inherit.
- OpenCode 2 allows access outside the project by default;
   the `external_directory` ask rule in `opencode/opencode.json.symlink`
   restores approval review. For shell commands the directory detection
   is best effort.
