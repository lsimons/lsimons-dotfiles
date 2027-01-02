# Threat model: lsimons-dotfiles
<!-- threat-model-format: 1 -->

> First draft written by an agent from the code and docs. This file is a
> draft until the owner has read it.

## System
Personal dotfiles for one owner's workstations: macOS, Ubuntu (also under WSL2),
plus a PowerShell bootstrap for Windows (`windows/`). Python installers (`script/install.py`, `*/install.py`) run
as the owner, use sudo for system files, download and run upstream installers, and write shell rc files,
SSH/1Password/git signing config and coding-agent configs and permissions. The repository is public on GitHub;
private details and every machine profile (`machines/*.json`) live in a separate private overlay checkout
that the installers and shells merge in.
`tests/`, `script/check.py` and the CI workflow do not ship to a machine. CI runs checks, a dry-run install and
a small real Ubuntu install on GitHub-hosted runners; it never runs the full installer.

Deployment facts:
- Each machine has one human user, the owner; the installer refuses to run on a machine without a
  `machines/<hostname>.json` in the private overlay (`script/helpers.py` `get_machine_config`). A shared multi-user machine is
  not a target, but is in scope as a hostile-neighbour case.
- `.github/workflows/ci.yml` references no repository secrets and sets `permissions: contents: read`.
- Coding agents (Claude Code, Codex, OpenCode, Antigravity, Copilot, pi) are used on third-party repositories,
  not only the owner's own.
- An enrolled machine can be employer-owned (for example a dedicated build machine for open source
  projects) while holding no work content. Its `machines/*.json` naming only personal accounts and vaults
  is intended.
- The private overlay holds no API keys or tokens; agent wrappers resolve credentials from 1Password at
  call time.
- Sensitive or high-security projects run Claude Code inside `claude-docker/`, which is the strong sandbox.
  On the host, Claude's own sandbox plus the `auto` permission classifier is the intended control for
  low-security projects.

## Principals
- P1 Network attacker or compromised upstream: anyone who can alter what an installer downloads (vendor
  install scripts fetched with curl or Invoke-RestMethod, apt keys and repositories, Homebrew/mise/npm
  packages, container base images, git clones). Controls: bytes of downloaded scripts, keys, packages and
  images. Trusted for: nothing.
- P2 Untrusted repository content: files, issues, PR text and `mise.toml`/`.mise.toml` in a repository that
  a coding agent configured by this repo opens, including a compromised or misbehaving agent process steered
  by that content. Controls: prompt text the agent reads, task definitions, mise config inside claude-docker
  workspaces. Trusted for: nothing.
- P3 PR author or dependency bot (Renovate): proposes changes to this repository that CI executes.
  Controls: any file in the PR, including workflow, `.mise.toml`, `mise.lock`, digests in Dockerfiles.
  Trusted for: nothing until the owner merges.
- P4 Other local user on the same machine. Controls: files they can write in shared locations
  (`/tmp`, world-writable dirs), local sockets they can connect to. Trusted for: nothing.
- P5 Owner. Controls: the repository, the private overlay (including `machines/*.json`), 1Password vaults, the
  command line of every installer. Trusted for: everything.

## Assets
- A1 SSH authentication and commit-signing keys: the owner's 1Password-held keys reached through the agent
  socket, and the on-disk AI signing key under `~/.ssh/` (named by `ssh.aiKey`).
- A2 1Password sessions and `op` access: anything that can run `op read` as the owner reads vault secrets.
- A3 LLM provider API keys, resolved from 1Password at call time by agent wrappers.
- A4 GitHub and GitLab tokens held by `gh`/`glab`, which can push, merge and change repository settings.
- A5 The owner's user account and sudo on each machine (code execution through rc files, installers,
  agent hooks, systemd user units, LaunchAgents).
- A6 Integrity of this public repository and its CI (a merged change runs on every enrolled machine on the
  next install).
- A7 Privacy of the owner's work details: hostnames, internal endpoints, vault and account names belong only
  in the private overlay (`AGENTS.md`, "This repository is public").

## Wanted
- W1 An installer runs or trusts downloaded code or keys whose integrity rests only on TLS to a mutable URL,
  where the repo already pins elsewhere, or a pin (SHA, digest, version, fingerprint) is dropped or widened.
  Where: S1, S6. Why: P1 gets code execution as the owner or root on every machine.
- W2 Secret material (A1-A4) written with a permissive mode, into a world-readable location, onto the
  command line or into logs/shell history, or exposed through a socket other local users can reach.
  Where: S2, S5. Why: P4 or any process reads keys or tokens.
- W3 Content from an untrusted repository makes a coding agent run a command, read a secret or reach the
  network beyond what the generated permissions, sandbox and deny rules intend, for example a generated allow
  rule wider than one task, or a deny rule dropped. Where: S3, S4. Why: P2 turns into A2-A5.
- W4 A PR or Renovate change gets a write token, repository secrets, or code execution outside the
  read-only checks in CI, or lands an unpinned action or tool. Where: S6. Why: A6.
- W5 A private detail (work hostname, internal endpoint, company account, vault name, email) committed to
  this public repository. Where: S2, S3, S6. Why: A7; stated as a hard rule in `AGENTS.md`.
- W6 Shell startup sources or executes a file another local user or downloaded content can write.
  Where: S5. Why: code execution in every new shell.

## Not wanted
- N1 A sandboxed coding agent can read the private AI signing key (`sandbox.filesystem.allowRead`).
  Reason: accepted risk; key is a dedicated bot signing identity, needed for signed commits in the sandbox.
  A `claude-sbx` or `opencode-sbx` sandbox can have the same key sign anything through the forwarded SSH agent, but not read it.
  Source: `docs/AGENT_SANDBOX_TRUST_MODEL.md` section 1.
- N2 A sandboxed coding agent can reach every local Unix-domain socket (Claude
  `sandbox.network.allowAllUnixSockets`, Codex `dangerously_allow_all_unix_sockets`).
  Reason: accepted risk; per-socket allowlist judged not worth the upkeep. Source:
  `docs/AGENT_SANDBOX_TRUST_MODEL.md` section 2.
- N3 Host Claude Code retries a command outside its sandbox when it fails inside it
  (`sandbox.allowUnsandboxedCommands` left at its default), and the `auto` permission classifier decides
  without a prompt. Reason: accepted risk; prompting on every retry is too disruptive for low-security
  projects, and high-security projects run in `claude-docker/` instead. Source: owner decision, 2026-12-12.
- N4 The upstream claude-docker checkout (`~/git/sbp/claude-docker`) is not pinned to a commit: whatever it
  holds is built into the image and its `run.sh` runs on the host. Reason: trusted principal; the owner is
  one of its developers, works on branches in that checkout, and knows what is upstream at each install.
  Source: owner decision, 2026-12-12.
- N5 Host Claude Code (`claude-local`, `command claude`) in a checkout a claude-docker session has written
  loads that checkout's `.claude/settings*.json`, `.mcp.json`, skills and agents, so a container session can
  give a later host session hooks, env, MCP approvals or instructions. Reason: accepted risk; `--setting-sources
  user` also dropped project skills, and a better design is tracked in issue #30. Source: owner decision,
  2026-12-17.
- N6 `claude-sbx` and `opencode-sbx` do not yet match claude-docker's host protections: the sandbox can read the whole host
  checkout, ignored files included; with `--direct` (not the default, which works on a clone and mounts the
  checkout read-only) the repository is mounted read-write including `.git` (a sandbox can write `.git/hooks`,
  tested with sbx v0.57.0); config copied into the sandbox follows symlinks
  without limit (a sandbox that can write a symlink's target directory can have a host file copied in at
  the next start), and the GitHub and GitLab tokens sbx's proxy injects are not limited to safe API calls.
  Claude also skips permission prompts and its own Bash sandbox there, and OpenCode approves every request
  no rule denies, so only the sbx sandbox and the deny rules (for Claude also the ask rules) limit a session. Reason:
  accepted for now, feature parity first. Source: owner decision, 2027-01-02.

## Validation
- V1 A finding names the principal (P1-P4), the input it controls, and the path from that input to the sink
  through named files and functions. A finding that needs P5 to act against themselves is not a finding.
- V2 A download-integrity finding (W1) names the URL, what runs or is trusted from it, and which pin or
  signature check is absent on that path.
- V3 A finding about sandbox key or socket reach (W3) must go beyond the grants accepted in N1 and N2.
- V4 Check with `mise run check` (runs `script/check.py`: py_compile, ruff, shellcheck, actionlint, JSON and
  machine-config validation, `python3 -B -m unittest discover -s tests`, and `script/install.py --dry-run`).
  Unit tests for most controls are under `tests/` (for example `test_provider_credentials.py`,
  `test_machine_enrollment.py`, `test_claude_docker.py`, `test_platform_layer.py`). Never run the installer
  without `--dry-run` to validate a finding: it configures the machine it runs on.

## Surfaces
### S1 Installer bootstrap and downloads
- paths: `script/install.py`, `script/helpers.py`, `*/install.py`, `windows/*.ps1`, `windows/*.json`,
  `windows/*.yaml`, `.mise.toml`, `mise.lock`, `claude-docker/image/Dockerfile`,
  `claude-docker/sync-image/Dockerfile`
- reached by: P1, P3 (through merged changes), P5
- input: vendor install scripts piped to a shell (Homebrew, Claude Code, Oh My Zsh, Scoop, Claude Code for
  Windows), apt signing keys and repositories, Homebrew/mise/npm packages, base images, git clones
- invariants:
  - I1 Every vendor apt repository is written with `signed-by=` its own keyring, never a global trusted key.
    Enforced: `script/install.py` `APT_REPOS`, `ensure_apt_repo`.
  - I2 The Rex package key is trusted only when the downloaded key has exactly the pinned fingerprint.
    Enforced: `rex/install.py` `KEY_FINGERPRINT`, `fingerprints_of`, `configure_apt_repo`.
  - I3 Dev tools are exact-pinned, locked, and subject to a 7-day minimum release age.
    Enforced: `.mise.toml` `[settings] minimum_release_age`, `lockfile = true`, `[tools]`; `mise.lock`.
  - I4 Container base images are pinned by digest. Enforced: `claude-docker/image/Dockerfile`
    `COPY --from=...@sha256:`, `claude-docker/sync-image/Dockerfile` `FROM ...@sha256:`.
  - I5 The installer refuses an unenrolled hostname instead of falling back to `machines/default.json`
    (which has no keys and would silently disable signing). Enforced: `script/helpers.py` `get_machine_config`.
  - I5a Machine profiles are read only from the private overlay, so a P3 change to this repository can
    neither see nor add to the settings that pick SSH keys, signing keys and remote access; a `machines/`
    directory here is ignored. Enforced: `script/helpers.py` `get_machine_config`; `script/check.py`
    `check_machine_configs` fails if one appears.
- sinks: `bash -c "curl ... | bash"` (`claude/install.py` `main`), `sh -c "curl ... | sh"`
  (`oh-my-zsh/install.py`), `Invoke-RestMethod ... | Invoke-Expression` (`windows/bootstrap-phase1.ps1`),
  `sudo tee` of root-owned files (`script/install.py` `sudo_write`, `script/helpers.py` `sudo_write_file`),
  `git clone` of an upstream repo then `docker build` (`claude-docker/install.py` `clone_repo`, `build_image`)

### S2 Secrets, SSH and signing
- paths: `ssh/**`, `sshd/**`, `1password/**`, `secretive/**`, `fnox/**`, `git/**`,
  `script/provider_credential.py`, the overlay's `machines/*.json` (out of this repository)
- reached by: P4, P2 (through agent processes running as the owner), P5
- input: machine config (`ssh.keys`, `ssh.aiKey`, `providers.*`, `remoteAccess.allowFrom`), `op read`
  output, local socket connections
- invariants:
  - I6 Secrets read from 1Password are written with an explicit mode (0600 for private keys) and CRLF
    stripped. Enforced: `ssh/install.py` `op_write_secret`, `write_ai_ssh_key`.
  - I7 `~/.ssh` is 0700; generated SSH configs are 0600; the AI askpass helper is 0700.
    Enforced: `ssh/install.py` `main`, `write_agent_ssh_config`, `write_ai_ssh_config`, `write_ai_askpass`.
  - I8 sshd password, keyboard-interactive and root logins are disabled, but only once an authorized key
    exists; the snippet is in place and `sshd -T` confirms it before the server is left running, else
    the server is stopped. `authorized_keys` is 0600; its marked block holds exactly the config's
    `auth: true` keys, and lines outside it are kept unless they hold a key the config lists. Turning
    `remoteAccess.sshd` off or narrowing `allowFrom` stops the units and deletes the topic's
    older ufw rules. Enforced: `sshd/install.py` `HARDENING`, `configure_linux`, `verify_hardening`,
    `render_authorized_keys`, `teardown`; `script/helpers.py` `ufw_remove_stale`; port 22 in ufw
    limited by `ufw_allow(..., from_cidr=...)`.
  - I9 The WSL 1Password agent bridge socket is mode 0600 in a 0700 directory.
    Enforced: `1password/install.py` `render_bridge_script`.
  - I10 The 1Password SSH agent config lists only keys marked `auth: true` for this machine.
    Enforced: `1password/install.py` `install_1password_ssh_agent_config`.
  - I11 Provider credentials resolve only from the current machine's config and fail closed with no
    fallback; values are shell-quoted for `eval`. Enforced: `script/helpers.py` `get_provider_credential`,
    `script/provider_credential.py` `main` (`shlex.quote`); `op_read_command` quotes account and ref.
- sinks: `write_file` (`script/helpers.py`) on key paths, `op read`, `sudo_write_file` to
  `/etc/ssh/sshd_config.d/`, `eval "$cred_output"` in agent wrappers

### S3 Coding-agent configuration and permissions
- paths: `claude/**`, `codex/**`, `opencode/**`, `antigravity/**`, `antigravity-desktop/**`, `gemini/**`, `copilot/**`, `pi-coding-agent/**`,
  `agents/**`
- reached by: P2, P5
- input: prompt text in repositories the agents open; `.mise.toml` task names read by
  `agents/sync-repo-config.py`; per-machine `claude.removeDenyRules`
- invariants:
  - I12 Claude Code denies token-revealing and auth-changing `gh auth` subcommands, `git commit --no-verify`,
    `git reset --hard`, `find -exec/-delete`, all `mcp__*` tools, and asks before key, secret, visibility
    and deploy-key changes. Enforced: `claude/settings.json.base` `permissions.deny`, `permissions.ask`.
  - I13 Sandbox network egress is limited to GitHub domains for Claude and Codex. Enforced:
    `claude/settings.json.base` `sandbox.network.allowedDomains`; `codex/config.toml.base`
    `[features.network_proxy] domains`.
  - I14 The only key path added to the Claude sandbox read allowlist is this machine's AI signing key pair.
    Enforced: `claude/install.py` `write_settings` (`ai_key_paths`).
  - I15 Generated per-repository permissions cover `mise run <task>` only for plain-identifier task names
    declared in that repository, never blanket `mise run`: Claude allows, OpenCode asks, Codex gets no rule
    (tasks run inside its sandbox). Writes stay inside the repository and never follow a symlinked
    directory; this repository is skipped. Enforced: `agents/sync-repo-config.py` `parse_tasks`,
    `build_claude_settings`, `build_codex_rules`, `build_opencode_config`, `write_generated`, `sync_repo`.
  - I16 Agent wrappers read provider API keys from 1Password at launch into the child's environment only.
    Enforced: `codex/rc.sh` `codex` (and the other `*/rc.sh` agent wrappers).
- sinks: `~/.claude/settings.json` written by `write_settings`; `.claude/settings.json`,
  `.codex/rules/mise.rules`, `.opencode/opencode.json` written into other repositories by `write_generated`;
  `claude mcp add` in `install_mcp_servers`

### S4 claude-docker container sessions
- paths: `claude-docker/**`
- reached by: P2, P1 (base image and upstream run script), P5
- input: workspace files bind-mounted at `/workspaces`, including `mise.toml` (trusted inside the container
  via `MISE_TRUSTED_CONFIG_PATHS`, `MISE_YES`), commits the session makes
- invariants:
  - I17 `git sign` refuses to rewrite `main`/`master` or the base branch, re-signs on the host, and pushes only
    when every commit has a good signature, to `origin HEAD:refs/heads/<branch>` with `--force-with-lease
    --force-if-includes`. Enforced: `claude-docker/bin/git-sign.sh`.
  - I26 Host tooling does not run repository-local configuration that a container session wrote: `git sign`
    runs git with hooks and `core.fsmonitor` off and no pager, and refuses repo-local keys that run a program,
    choose the signing key or redirect the push, except the exact `uploadpack` command sbx writes for a
    `sandbox-<name>` remote; interactive shells on a claude-docker machine export
    `core.fsmonitor=false` as command-scope config for the prompt's `git status`. Host Claude Code is not
    covered: see N5. Enforced: `claude-docker/bin/git-sign.sh` `hostgit`, `check_local_config`,
    `check_origin_url`; `claude-docker/rc.sh`.
  - I28 `claude-sbx` and `opencode-sbx` forward no SSH agent that offers keys besides the AI signing key, and
    do not start the agent in a sandbox that reaches one. Keys added to that agent later are not checked until the next start.
    Enforced: `sbx/sandbox.py` `limit_ssh_agent`, `signing_key`.
  - I18 The volume-sync helper runs with no network, as the invoking uid, with the source volume read-only.
    Enforced: `claude-docker/bin/claude-docker-sync.sh` (`--network none`, `--user`, `:ro`).
  - I27 The volume-sync helper copies only `-workspaces-*` project directories and skips `memory/` in any
    letter case. Enforced: `claude-docker/bin/claude-docker-sync.sh` rsync filters.
  - I19 Container settings derive from `claude/settings.json.base`, not the live host settings, and apply
    the same deny-rule policy. Enforced: `claude-docker/install.py` `docker_settings`.
- sinks: host bind mount of the workspace, `exec "$run_sh"` (`CLAUDE_DOCKER_RUN_SH`) in
  `claude-docker/bin/claude-docker.sh`, `docker build` of the cloned upstream repo

### S5 Shell startup and symlinked configs
- paths: `sh/*.sh`, `zsh/*.symlink`, `bash/*.symlink`, `bash/rc.bash`, `*/rc.sh`, `*/symlinks.txt`,
  `*/*.symlink`
- reached by: P4, P5
- input: files in `$DOTFILES` and the private overlay directory, environment variables
- invariants:
  - I20 Shells source only `path.*`, `rc.*`, `completion.*` from topic roots, and only readable files;
    `check.py` fails on any other shell file in a topic root. Enforced: `zsh/zshrc.symlink` load loops,
    `bash/bashrc.symlink`; `script/check.py` `stray_shell_files`, `check_shell_layout`.
  - I21 Replacing an existing destination backs it up first. Enforced: `script/helpers.py` `link_file`,
    `backup_file`, `link_or_merge_json`.
- sinks: `source` of every matching topic file, `eval` in rc functions, status line command
  (`claude/statusline-command.sh.symlink`)

### S6 CI and dependency updates
- paths: `.github/workflows/*.yml`, `renovate.json`, `.mise.toml`, `mise.lock`, `script/check.py`,
  `tests/**`
- reached by: P3, P1 (actions and tools fetched in CI)
- input: PR contents, Renovate version and digest bumps
- invariants:
  - I22 Workflow token is read-only and the checkout does not persist credentials. Enforced:
    `.github/workflows/ci.yml` top-level `permissions: contents: read`, `persist-credentials: false`.
  - I23 Every action is pinned by commit SHA, and zizmor audits the workflows at a pinned version.
    Enforced: `.github/workflows/ci.yml` `uses: ...@<sha>`, job `zizmor` `version:`.
  - I24 CI triggers are `push`/`pull_request`/`workflow_dispatch` only, and CI never runs the full installer
    (only `--dry-run` and four named topics). Enforced: `.github/workflows/ci.yml` `on:`, jobs `validate`,
    `install-smoke`.
  - I25 Renovate config extends a shared preset; the 7-day soak is enforced on the tool side.
    Enforced: `renovate.json` `extends`; `.mise.toml` `minimum_release_age`.
- sinks: `run:` steps executing repository Python (`install.bootstrap_debian`, topic `install.py`) with
  sudo on the runner

## Global invariants
- G1 Every installer honours `--dry-run`: no file, package or sudo write happens in dry-run mode.
  Enforced: `script/helpers.py` `is_dry_run`, `write_file`, `sudo_write_file`, `run_cmd`;
  `script/install.py` `bootstrap_linux`.
- G2 Machine-specific behaviour comes only from the current host's `machines/<hostname>.json` merged over
  `machines/default.json`, both in the private overlay; no fallback to another machine, and nothing from
  this repository. Enforced: `script/helpers.py` `get_machine_config`,
  `get_provider_credential`.
