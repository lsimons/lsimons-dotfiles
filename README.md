# lsimons-dotfiles

Homedir setup for @lsimons (and @lsimons-bot)

A modular dotfiles configuration for macOS, Ubuntu (including under WSL2) and Windows, featuring ZSH and Bash support, XDG Base Directory compliance, and 1Password CLI integration for secure secret management.

## Features

- **Modular topic-based structure** - Inspired by [holman/dotfiles](https://github.com/holman/dotfiles)
- **XDG Base Directory compliant** - Follows the [freedesktop.org specification](https://specifications.freedesktop.org/basedir-spec/latest/)
- **1Password integration** - Load secrets securely without storing them in git
- **ZSH configuration** - Clean, modular ZSH setup with Oh My Zsh
- **Bash configuration** - Modular Bash setup with the same topic-based loading
- **Python-based installation** - Idempotent installation automation
- **Cross-platform packaging** - One package name per platform: Homebrew
  on macOS, apt on Ubuntu with mise filling the gaps in its archive. Topics that only make sense on one platform declare it
  in a `platforms.txt` and are skipped elsewhere
- **Development tools** - Includes editors, terminals, CLI tools, and coding agents

## Quick Start

These dotfiles install natively on **macOS** and **Ubuntu**, including
Ubuntu under **WSL2**. Native Windows is not a target of `install.py`; the `windows/`
directory bootstraps a Windows host with PowerShell instead. Pick your
platform:

| You are on | Do this |
|------------|---------|
| macOS | [Prepare](#macos), then run the [common steps](#common-steps) |
| Ubuntu (desktop or server) | Run the [common steps](#common-steps) |
| Windows 11 | Bootstrap Windows with [windows/README.md](./windows/README.md), then optionally add [WSL2](#windows-11--wsl2) |
| Ubuntu under WSL2 | [Prepare Windows](#windows-11--wsl2), then run the common steps inside WSL |

For a fresh AI-agent VM (UTM, Little Snitch, accounts), read
[AGENT_SETUP.md](./docs/AGENT_SETUP.md) first; the Windows 11 ARM64
variant is [AGENT_WINDOWS_SETUP.md](./docs/AGENT_WINDOWS_SETUP.md).

### Common steps

Every machine must be enrolled before installing: the installer refuses
to run for a hostname without a `machines/<hostname>.json` in the private
overlay, so clone that first (see
[Machine-Specific Configuration](#machine-specific-configuration)).

```bash
mkdir -p ~/git/lsimons && cd ~/git/lsimons
git clone https://github.com/lsimons/lsimons-dotfiles.git
git clone https://github.com/lsimons/lsimons-dotfiles-private.git   # private: needs GitHub access
cd lsimons-dotfiles
hostname -s                      # enroll: create ../lsimons-dotfiles-private/machines/<this>.json if missing
./script/install.py --dry-run    # preview
./script/install.py
source ~/.zshrc                  # or open a new terminal
```

The installer needs **Python 3.11 or newer** and stops with a message if
the interpreter is too old. It bootstraps the platform's package manager
itself (Homebrew, or the vendor apt repositories) and then runs
every topic that supports the platform. Installing packages needs root
on Linux, so `sudo` may ask for your password once — the same way a
Homebrew cask does on macOS.

The 3.11 floor is only for running the installer. Development uses Python
3.15: the repo's `.mise.toml` pins it, and the `python` topic installs it
as mise's global Python (`mise use -g python@3.15`), so interactive shells
get 3.15 after the first run.

Once mise is installed you can also use `mise run install` (add
`-- --dry-run` to preview) for subsequent runs.

### macOS

macOS only ships Python 3.9 in the Command Line Tools, so install
Homebrew and a current Python first:

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
brew install python
```

That is Homebrew's documented one-liner, for a Mac with no Python new
enough to run the installer. When the installer itself has to install
Homebrew, it runs a pinned, hash-checked copy of the same script instead
(see [Pinned downloads](#pinned-downloads)).

Then run the common steps. Desktop apps (Ghostty, Zed, Vivaldi, fonts,
the 1Password app) install as Homebrew casks; the `dock/`, `terminal/`,
`swiftdialog/` and `timeout/` topics are macOS-only.

### Ubuntu

Nothing to prepare on Ubuntu 24.04 or newer, whose `python3` (3.12) is
new enough. On an older release, install a 3.11+ `python3` first (Ubuntu 22.04
ships 3.10, which is too old). Run the common steps. The bootstrap adds the
vendor apt repositories for mise, GitHub CLI, 1Password and Tailscale, which
Ubuntu's archive lacks or ships stale; the remaining developer CLIs come
from mise. Desktop topics (fonts, Ghostty, Zed, Vivaldi) install on a
desktop session and are skipped on a server or under WSL. Ghostty and
Iosevka come from Ubuntu's archive (26.04 and newer), Vivaldi from
Vivaldi's apt repository, and Zed from Zed Industries' snap. The
`gnome/` topic adds the dash favourites, default terminal and dark style
on Ubuntu Desktop, and `power/` keeps a remote-first machine awake.

### Windows 11 + WSL2

Windows itself is set up with PowerShell, not `install.py`: follow the
phases in [windows/README.md](./windows/README.md) (winget, Scoop,
profiles, Claude Code, SSH and git signing, mise runtimes). That is a
complete Windows-native setup on its own.

To also get the Linux dotfiles, add WSL2 with Ubuntu on top:

1. On Windows, make sure `npiperelay` is installed (`scoop install
   npiperelay`; it is in `windows/scoopfile.json`) and enable
   **Settings → Developer → Use the SSH agent** and **Integrate with
   1Password CLI** in the 1Password app.
2. Run `wsl --install -d Ubuntu-24.04` and open the distro.
3. Inside WSL, run the common steps **on the Linux filesystem** (your WSL
   home, not `/mnt/c`).

Under WSL the installer skips the desktop topics, since the Windows host
owns the editor, browser, fonts and 1Password app, and instead bridges
the Windows 1Password SSH agent and `op.exe` into WSL. Details and
troubleshooting: [docs/WSL_UBUNTU_SETUP.md](./docs/WSL_UBUNTU_SETUP.md).

### Validating the repo

Run `mise run check` (or `python3 script/check.py`) to validate the
repo without touching your system — this is what CI runs on every push.
Prefer `mise run check`: it provisions ruff, shellcheck and actionlint
from `.mise.toml`'s `[tools]` section at exactly the versions CI uses.
The bare `check.py` entry point fails, rather than skipping, when those
tools are not on PATH.

`mise run ci` runs everything CI runs — `check` plus the zizmor
workflow audit — and `mise run ci-watch` follows the real run on GitHub.

## What Gets Installed

The installation script (`./script/install.py`) will:

1. **Bootstrap the package manager** — Homebrew plus `python@3` on macOS;
   on Ubuntu the build prerequisites plus the vendor apt repositories for
   mise, GitHub CLI and 1Password, which Ubuntu's own archive lacks or
   ships stale
2. **Create `~/.dotfiles` symlink** pointing to this repository
3. **Set up XDG directories** (`~/.config`, `~/.local/share`, `~/.cache`, `~/.local/state`)
4. **Symlink dotfiles** to appropriate locations
5. **Run topic installers** for development tools, skipping any whose
   `platforms.txt` excludes the current platform:

| Topic | Installs |
|-------|----------|
| `1password/` | 1Password app and CLI (`op`). Under WSL: no app, but a systemd user service bridging the Windows app's SSH agent into `~/.1password/agent.sock`, and `op` running the Windows `op.exe` |
| `agents/` | Shared coding-agent instructions, links to the [lsimons-skills](https://github.com/lsimons/lsimons-skills) collection, repository config sync, and the `agent-browser` CLI (mise npm tool) |
| `agentsview/` | [AgentsView](https://www.agentsview.io) browser for past coding-agent sessions (Homebrew cask, mise on Debian/Ubuntu) |
| `ansible/` | Ansible and related tools |
| `antigravity/` | Google Antigravity CLI (`agy`; Homebrew cask, mise on Debian/Ubuntu): agent instructions, skills, terminal sandbox, Claude Code's deny and ask rules where agy can express them, compaction at 300K, git-config-ai routing, LSD Warm themes, and a status line with context, `ccusage` monthly spend and quota |
| `antigravity-desktop/` | Antigravity desktop app (Homebrew cask; Google's apt repository on Debian/Ubuntu) and the LSD Warm theme plugin. **Desktop only** |
| `aws/` | AWS CLI (`awscli`) + default `~/.aws/config`; `saml2aws` configured with the Browser provider for Okta OIE, with Chromium pre-fetched by a version-pinned Playwright run through `mise exec` |
| `azure/` | Azure CLI (`az`) |
| `bash/` | Bash configuration and directories |
| `bash-it/` | Bash-it framework (prompt, plugins) |
| `btop/` | [btop](https://github.com/aristocratos/btop) resource monitor. Also installed on Windows via Scoop (btop4win) + `windows/bootstrap-phase1.ps1` |
| `cairo/` | cairo graphics library + pycairo build deps (`pkg-config`, Python headers). Pycairo itself is used per run via `uv run --with pycairo`, not installed globally |
| `claude/` | Claude Code CLI and configuration; `claude-litellm` to run it against the LiteLLM proxy (see [Claude Code through LiteLLM](#claude-code-through-litellm)); `ccusage` (mise npm tool) for the status line's monthly spend |
| `claude-docker/` | [claude-docker](https://github.com/schubergphilis/claude-docker): checkout in `~/git/sbp/claude-docker`, a `claude-docker` wrapper on PATH, `~/.claude/settings.docker.json`, the `claude-code:local` image, and a personal `claude-code-lsimons:local` image on top of it with mise. **Opt-in per machine** via `claude.docker` |
| `claude-sbx/` | `claude-sbx`: Claude Code in a local [Docker Sandbox](https://docs.docker.com/sandboxes/get-started/), with claude-docker's tools and your Claude config. **Opt-in per machine** via `claude.sbx`; see [claude-sbx](#claude-sbx) |
| `opencode-sbx/` | `opencode-sbx`: the same for OpenCode, with GitHub Copilot and LiteLLM. **Opt-in per machine** via `opencode.sbx`; see [opencode-sbx](#opencode-sbx) |
| `sbx/` | The Docker Sandboxes CLI (Homebrew cask, telemetry off), installed when either of those two is enabled, and the code and image they share. **macOS only** |
| `colors/` | `pastel` color CLI + docs for theme/palette files across tools |
| `codex/` | OpenAI Codex CLI: shared instructions and skills, sandboxed auto-review, LSD Warm Light/Dark themes, AI Git config, and a native footer with model/reasoning, directory, branch, remaining context and `ccusage` session/month cost estimates |
| `copilot/` | GitHub Copilot CLI: agent instructions, skills, Copilot Fusion, autopilot and Assisted Permissions by default, no `Co-authored-by` trailer, the terminal's colours as theme, git-config-ai routing, sandbox paths preset (opt in with `/sandbox enable`; commits can't be signed inside it), Claude Code's deny and ask rules where Copilot can express them, a quieter screen (no tab bar or duplicated footer items), and a status line with context, session spend and `ccusage` monthly spend |
| `docker/` | Rancher Desktop on macOS; the docker engine, compose and buildx on Linux |
| `dock/` | Pins apps to the macOS Dock via dockutil (runs last). **macOS only** |
| `gemini/` | Uninstalls Gemini CLI (replaced by `antigravity/`) and moves its own files in `~/.gemini` to `~/.dotfiles-backup/` |
| `fnox/` | fnox (1Password secret injection, via mise) |
| `fonts/` | Fonts (Cascadia Code, Iosevka, JetBrains Mono, Lilex, Lilex Nerd Font). On Debian/Ubuntu, Lilex Nerd Font comes from the pinned Nerd Fonts release into `~/.local/share/fonts`; plain Lilex has no package there. **Desktop only** |
| `gh/` | GitHub CLI + extensions (`gh stack`) |
| `glab/` | GitLab CLI (`glab`) |
| `gnome/` | GNOME desktop layer (Ubuntu Desktop): dash favourites (the `dock/` apps), Ghostty as the default terminal (`xdg-terminals.list`), dark style and Yaru dark themes, monospace font. Skipped where gnome-shell is absent. **Linux desktop only** |
| `go/` | Go (via mise) |
| `gnu-tools/` | GNU sed (`gsed`) and `watch`. **macOS only** — Linux already has both |
| `ghostty/` | Ghostty terminal (Ubuntu's archive from 26.04; config only on older releases) |
| `git/` | Git + credential helpers (`gh` for GitHub, `glab` per GitLab host, Git Credential Manager for Azure DevOps: Homebrew, or upstream's release through mise on Debian/Ubuntu), git-filter-repo, Git LFS (installed and initialized) |
| `herdr/` | herdr terminal agent multiplexer + LSD Warm Light theme |
| `jdk/` | OpenJDK (via mise) |
| `jq/` | jq JSON processor (used by the coding-agent status lines) |
| `memex/` | memex agent-transcript search + its herdr plugin |
| `micro/` | [micro](https://micro-editor.github.io/) terminal editor with the LSD Warm Light (default) and LSD Warm Dark colorschemes. Also installed on Windows via Scoop + `windows/bootstrap-phase1.ps1` |
| `mise/` | mise (polyglot tool version manager) |
| `node/` | Node.js (via mise) + pnpm (via corepack, at a pinned version); a 7-day release-age window for npm and pnpm, which also applies to project installs (see [Platform Support](#platform-support)) |
| `oh-my-zsh/` | Oh My Zsh + powerlevel10k |
| [`opencode/`](opencode/README.md) | OpenCode 2 CLI, replacing v1 (shared background service disabled, native permissions and hard-deny policies, read-only reviewer, quiet TUI/mini settings, LSD Warm theme, git-config-ai routing) |
| `openspec/` | openspec (mise npm tool) |
| `pi-coding-agent/` | pi-coding-agent (mise npm tool; settings, private-overlay models, LSD Warm themes, git-config-ai routing; `pi update` runs `mise upgrade`) |
| `power/` | Whether the machine may sleep: `power.sleep: false` writes a systemd-sleep drop-in disallowing suspend and hibernate. **Linux desktop only**; see [Power](#power-power) |
| `postgres/` | PostgreSQL 16 client, keg-only and **not linked** (a project puts `/opt/homebrew/opt/postgresql@16/bin` on its own PATH). **macOS only** |
| `python/` | Python (via mise) + XDG config |
| `quarto/` | Quarto (Homebrew cask; upstream's release through mise on Debian/Ubuntu) |
| `rex/` | [Rex](https://superlogical.com) personal server on Ubuntu Desktop (Superlogical's apt repository, snapshot suite, pinned so Ubuntu's unrelated Perl `rex` never wins), `rex.socket` + `rex.service` as user units, lingering on. Serving it on the tailnet is **opt-in per machine** via `remoteAccess.rex`. macOS GUI not set up yet. In any Rex terminal or SSH session used from another machine, `zed PATH` opens Zed on that machine over SSH (see Remote access) |
| `ruby/` | Ruby (via mise) |
| `rust/` | Rust (via mise) + CARGO_HOME |
| `secretive/` | [Secretive](https://github.com/maxgoedjen/secretive) (Secure Enclave SSH agent; cask, needs admin) and `age-plugin-se`. Key creation and GitHub registration stay manual; 1Password stays the default agent. **macOS only** |
| `sh/` | Shared shell configuration (PATH, XDG, settings) |
| `ssh/` | SSH configuration (post-quantum warning, 1Password agent, agent forwarding to my own SSH hosts), and on Linux an `ssh-agent` systemd user unit holding the AI signing key; `ssh-add-ai` loads it by passphrase from a remote (SSH or Rex) session |
| `sshd/` | OpenSSH server: `authorized_keys` from the machine config, keys-only login, port 22 in ufw. On macOS it writes `authorized_keys` and turns off password login; Remote Login itself stays a System Settings choice. **Opt-in per machine** via `remoteAccess.sshd` |
| `swiftdialog/` | swiftDialog (via Homebrew cask; skipped if already present, e.g. via MDM). **macOS only** |
| `tailscale/` | Tailscale (Homebrew cask on macOS, Tailscale's apt repository on Debian/Ubuntu). Joining the tailnet stays manual |
| `terminal/` | macOS Terminal.app "LSD Warm Light" profile (mirrors Ghostty). **macOS only** |
| `terraform/` | tfenv and Terraform |
| `timeout/` | `timeout` command for macOS (via the `aisk/tap` Homebrew tap). **macOS only** — Linux coreutils already has it |
| `tmux/` | tmux |
| `toolbelt/` | CLI toolbelt via mise: ripgrep, fd, bat, yq, ast-grep, shellcheck, shfmt, hyperfine, typst, pandoc, cloudflared, age; plus socat and tokei from the platform package manager |
| `topgrade/` | topgrade (automated updates). Before each run, `refresh_uv_tools.py` reinstalls uv tools whose local checkout has an `install:cli` mise task |
| `uv/` | uv (Python package manager) |
| `vivaldi/` | Vivaldi Browser (Vivaldi's apt repository on Debian/Ubuntu, which the package then maintains itself) |
| `wordpress/` | WordPress shell environment |
| `zed/` | Zed editor (Zed Industries' classic snap on Debian/Ubuntu; no aarch64 Linux build — config only there) |
| `zsh/` | ZSH itself and its directories |

### Claude Code through LiteLLM

`claude` keeps its normal login. `claude-litellm` runs the same host install
against the LiteLLM proxy, for that one process: it reads the API key from
1Password (see [Provider credentials](#provider-credentials-providers)) and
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

### claude-sbx

`claude.sbx` runs the `claude-sbx/` topic (macOS). The `sbx/` topic installs the
CLI and turns off its telemetry. Run `sbx login` once yourself, then `mise run
install` again to build the image with your docker engine. An sbx daemon that was
already running keeps sending telemetry until `sbx daemon restart`, which stops
all sandboxes.

```bash
claude-sbx                      # sandbox for this repo, created on first use
claude-sbx ~/repo ~/docs:ro     # extra directories, fixed at creation
claude-sbx --direct             # edit the host checkout itself, no clone
claude-sbx -- --continue        # arguments for claude
claude-sbx -- --permission-mode auto  # auto mode instead of no prompts
claude-sbx --build              # rebuild the image; then `sbx rm` old sandboxes
claude-sbx --sync               # copy transcripts, list unpushed work, e.g. before `sbx rm`
```

The sandbox is named after the repository, without a `lsimons-` or `labs-`
prefix. Claude works on a private clone inside the sandbox, at the
repository's own path (sbx "clone mode"). The clone starts at the branch the
host has checked out, without uncommitted or ignored files. The host checkout
is mounted read-only at `/run/sandbox/source`: the sandbox can't change it or
its `.git`, but can read all of it, ignored files included.

Work comes back through Git. Claude pushes to GitHub as usual, or you run
`git fetch sandbox-<sandbox>` while the sandbox runs. When Claude exits, the
wrapper lists unpushed commits with a command that fetches, merges, signs
(`git sign`) and pushes them, and counts uncommitted files. `sbx rm` deletes both.

A new clone has none of the project's own tools or dependencies yet, so run its
setup (such as `mise install`) once inside the sandbox.

`--direct` mounts the directory read-write instead, for working on the same
files together and for directories that aren't a Git repository's main
checkout. The sandbox can then also write `.git/hooks` and anything else you
later run on the host. The mode is fixed when the sandbox is created; pass
`--direct` on every later start of such a sandbox too.

Every start copies `CLAUDE.md`, `agents/`, `commands/`, `skills/`, `themes/`, the
status line, your git name and email, and claude-docker's variant of
`claude/settings.json.base` into the sandbox. Only local sandboxes are used, never sbx's
cloud mode.

Commits are signed with the machine's AI signing key (`ssh.aiKey`), as in
host sessions. sbx forwards the SSH agent in `SSH_AUTH_SOCK`, so the key stays
on the host; load it there with `ssh-add`. Without it, commits are unsigned and
the wrapper warns. An agent that offers any other key is not forwarded, and the
wrapper refuses to start if the sandbox reaches one anyway, for example through
sbx's `ssh.agentSocketPath` setting. `git sign` still re-signs a branch with
your own key.

Claude runs without permission prompts and without its own Bash sandbox,
also where a repository's `.claude/settings.local.json` turns that on: the
sbx sandbox takes their place. The deny and ask rules still apply.

The status line's monthly cost comes from the host's `ccusage`, which the
wrapper runs at the start and every five minutes; only the total goes into
the sandbox. It includes sandbox sessions once their transcripts are copied.

When Claude exits, the sandbox's session transcripts are copied to
`~/.claude/projects/-sandboxes-<sandbox>-<project>/`, one way and without
deleting anything. They stay apart from the host's own projects, so host
sessions don't resume them, and the sandbox's `memory/` is not copied. If the
terminal was closed first, the next exit or `--sync` catches up. `sbx rm`
deletes the sandbox's own copy.

Not there yet compared with claude-docker: cloud logins, and the filtering of
GitHub API calls.

Tokens come from 1Password. Name `op://` references in the machine's profile
in the private overlay (a string, or `ref` plus `account`; `github` and
`openai` are supported):

```json
{
  "claude": {
    "sbx": true,
    "sbxSecrets": {
      "github": { "ref": "op://Work/github-pat/token", "account": "work" }
    }
  }
}
```

Each start registers them for that sandbox with `sbx secret set --command
"op read ..."`, so sbx reads the value on the host when it needs it.

`"github": "gh"` uses the host's `gh` login (`gh auth token`) instead. The
sandbox never sees the token, but can do on GitHub whatever that login's
scopes allow, in every repository; a fine-grained token in 1Password is
narrower.

`"gitlab": "glab"` does the same with the host's `glab` login, for every host
in `git.gitlabHosts` that has one. Both `glab` and Git over HTTPS then work in
the sandbox with a placeholder, which sbx's proxy replaces with the token from
`glab auth git-credential`. The wrapper also allows that sandbox to reach those
hosts. SSH remotes don't work, as the sandbox has no SSH login key. This uses
sbx's custom secrets, which Docker calls experimental.

### opencode-sbx

`opencode.sbx` runs the `opencode-sbx/` topic (macOS). It works like
[claude-sbx](#claude-sbx): the same options, clone mode, commit signing, reminder
of unpushed work and `claude.sbxSecrets`. The sandbox is a separate one, named
`<repository>-opencode`, because sbx ties a sandbox to one agent.

```bash
opencode-sbx                    # sandbox for this repo, created on first use
opencode-sbx -- --continue      # arguments for opencode
opencode-sbx -- run "fix it"    # one prompt, without the full-screen interface
opencode-sbx --build            # rebuild the image; then `sbx rm` old sandboxes
opencode-sbx --sync             # list unpushed work, e.g. before `sbx rm`
```

Every start copies the OpenCode config installed on the host: `opencode.json`
(with the private overlay merged in), `cli.json`, `AGENTS.md`, `skills/`,
`themes/` and the context bar. OpenCode approves permission requests by itself,
since the sbx sandbox takes the place of the prompts, so the approval plugin is
left out. Deny rules and policies still apply. `opencode mini` has no such mode
and still asks. The image pins OpenCode's version; keep it at the host's.

Two kinds of model provider work, without a key in the sandbox:

- **GitHub Copilot** uses the `github` secret, so its account needs Copilot
  access. `"github": "gh"` works; personal access tokens do not work with
  Copilot. Pick a model with `/models`, or `-- run -m github-copilot/<model>`.
- **LiteLLM** uses `providers.litellm` (see
  [Provider credentials](#provider-credentials-providers)) for every HTTPS provider
  in `opencode.json` with `"apiKey": "{env:LITELLM_API_KEY}"`. OpenCode gets a
  placeholder, which sbx's proxy replaces with the key in requests to that
  provider's host. sbx reads the key with `op` and keeps it for 55 minutes.

Sessions stay in the sandbox and are not copied to the host; `sbx rm` deletes
them.

### Codex appearance and approvals

The model catalog lists only the current GPT-6 and Claude 5.5 proxy models,
with `azure/gpt-6-1-sol` first (the catalog default). The private overlay
sets the active model and provider. Older entries in `codex/models.json.base`
are compatibility templates for the generator, not installed model choices.

Codex installs the LSD Warm Light and Dark TextMate themes into
`~/.codex/themes`; Light is the default. Use `/theme` to preview or switch
to `lsd-warm-dark`. The themes reuse Claude Code's palette for syntax,
diff backgrounds and supported UI accents; they do not reproduce every
Claude UI element. Pair them with the matching terminal theme for the
terminal background and ANSI colours.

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

Eligible approval requests use Auto-review, with the workspace-write
sandbox still enforced. Provider-qualified proxy models review with the
selected model rather than requiring `codex-auto-review` on the proxy.
Live reviewer availability depends on the provider; use `/status` to check
the active permissions and `/approve` to inspect review denials. To return
to manual review, set `approvals_reviewer = "user"` in the base config.
See [the sandbox trust model](docs/AGENT_SANDBOX_TRUST_MODEL.md) for the
command-rule boundaries.

## For AI Agents

If you're an AI coding agent (GitHub Copilot, Claude Code, etc.) working on this repository, please read [AGENTS.md](AGENTS.md) for detailed instructions and guidelines.

## Structure

```
.
├── script/           # Installation scripts and helpers
│   ├── install.py    # Main installer (supports --dry-run)
│   ├── check.py      # Validation checks (py_compile, ruff, shellcheck, actionlint, JSON, tests, install dry-run)
│   └── helpers.py    # Shared functions for topic installers
├── tests/fixtures/private-overlay/machines/  # Neutral stand-in profiles for the dry run and CI
└── <topic>/          # One directory per topic (see table above)
```

### File Naming Convention

- `*.symlink` - Files symlinked to home directory or XDG directories
- `path.sh` / `path.zsh` / `path.bash` - Loaded first, for PATH configuration
- `rc.sh` / `rc.zsh` / `rc.bash` - Loaded next: environment, functions, aliases
- `completion.sh` / `completion.zsh` / `completion.bash` - Loaded last

  In each phase `.sh` is shared by bash and zsh and loads first, then the
  shell's own `.zsh` / `.bash`. Only these names are sourced: any other
  shell file in a topic root fails `check.py`, and scripts that are run
  rather than sourced live in a subdirectory such as `bin/`.
- `install.py` - Topic-specific installation script
- `dependencies.txt` - Other topics that must install first, one per line
- `platforms.txt` - Platforms this topic supports, one per line: `macos`,
  `linux`, or `linux-desktop` for a Linux with a graphical session of its
  own (everything but WSL). Absent means every platform, which is the
  usual case

Loading order: shared and shell-specific `path.*` files first, ordinary shared
and shell-specific files second, then shared and shell-specific `completion.*`
files.

## Platform Support

| Platform | Installer | Packages from | Desktop topics | Notes |
|----------|-----------|---------------|----------------|-------|
| macOS | `install.py` | Homebrew (formulae and casks) | yes | Needs `brew install python` first; see [Quick Start](#macos) |
| Ubuntu / Debian | `install.py` | apt, mise for the rest | on a desktop session | Tested on real hardware: Ubuntu 26.04 LTS Desktop (GNOME) on an Intel Mac mini (Late 2014); remote use is SSH and Rex. Ubuntu's archive has no mise or 1Password CLI and a stale gh; the bootstrap adds the vendors' apt repositories for those |
| Ubuntu under WSL2 | `install.py` | apt, mise for the rest | no | The Windows host owns editor, browser, fonts and the 1Password app; the `1password/` topic bridges the Windows app's SSH agent and CLI into WSL. See [docs/WSL_UBUNTU_SETUP.md](./docs/WSL_UBUNTU_SETUP.md) |
| Windows 11 (native) | `windows/*.ps1` | winget, Scoop, mise | yes | Not handled by `install.py`. PowerShell bootstrap for the Windows host, x64 or ARM64; see [windows/README.md](./windows/README.md). Pair with WSL2 above for the Linux shell |

Topic installers should not branch on the platform themselves. Call
`ensure_package()` from `script/helpers.py` with a package name per
platform, and let it pick the manager:

```python
ensure_package("GitHub CLI", brew="gh", apt="gh", command="gh")
ensure_package("topgrade", brew="topgrade", mise="topgrade", command="topgrade")
ensure_package("Ghostty", brew="ghostty", cask=True, apt="ghostty",
               command="ghostty", optional=True)
```

`command=` (or `macos_app=`) is the presence probe. `apt=` is for what
Debian and Ubuntu package well; `mise=` names a tool in the mise
registry (or a `github:owner/repo` release) and is the fallback wherever
no native name is given, which on Ubuntu is most developer CLIs.
`snap=` (plus `snap_classic=True` for classic confinement) is Debian and
Ubuntu's choice for a desktop app with no apt package but a snap from its
own vendor; Zed is the one user. `optional=True` turns "no package for this platform" and "the install
failed" into warnings, which is how the topics for software with no
aarch64 Linux build — Ghostty, Zed, Vivaldi, Quarto — avoid failing the
whole run.

npm command-line tools (ccusage, openspec, pi,
agent-browser) are mise npm-backend tools rather than `npm install -g`
packages. Install one with `install_npm_tool("npm:<package>@<version>")`,
which runs `mise use -g` and removes any copy an earlier `npm install -g`
left behind:

```python
install_npm_tool("npm:ccusage@20")
install_npm_tool("npm:@fission-ai/openspec@2")
```

The version is a prefix on purpose: a major, or major.minor below 1.0.
mise applies the `mise` topic's 7-day `minimum_release_age` to a prefix
and to the tool's dependencies, but not to an exact version. Keep the
spec a string literal in the installer: a Renovate custom manager in
`renovate.json` finds it there and moves the prefix to the next major.
mise's npm tools do not live under one node version, so a node upgrade
no longer strands them, and topgrade's `mise` step upgrades them within
their prefixes.

Global mise tools (these npm tools, node, python, fnox, ...) are also
checksum-locked in `~/.config/mise/mise.lock`. mise only creates a global
lockfile through `mise lock --global`, so `mise_use()` in
`script/helpers.py` runs `mise lock --global --platform <this machine>`
when the file is missing. After that mise keeps it current itself: every
`mise use -g`, `mise install` and `mise upgrade` (topgrade's `mise` step)
rewrites it. The lock keeps locked versions that still match their
request, and a version it picks for a prefix still has to pass the 7-day
`minimum_release_age`. `locked = true` is not set, so a tool missing from
the lockfile still installs (and is then added). The file is per machine
and not in this repository.

Globals installed by hand get the same 7-day window: the `node` topic
sets npm's `min-release-age=7` (days, in `~/.npmrc`) and pnpm's
`minimum-release-age=10080` (minutes, in pnpm's global config), so
topgrade's `node` and `pnpm` steps stay on. pnpm's update also keeps
each package's range; `npm update -g` does not, and moves to the newest
release that passes the window, across majors. Prefer
`pnpm add -g <pkg>@^N` or `mise use -g npm:<pkg>@N` for a hand-picked
global. Side effect: both settings also apply to `npm install` /
`pnpm install` in every project on the machine, so a release younger
than 7 days does not resolve there either. A project that needs one
overrides it in its own config (`min-release-age=0` in its `.npmrc`,
or pnpm's `minimumReleaseAgeExclude` in `pnpm-workspace.yaml`).

Work that is genuinely platform-shaped, rather than just a different
package name, is the exception and does test `IS_MACOS` / `IS_LINUX` /
`IS_WSL`: the mise GUI PATH hook (a LaunchAgent vs. a systemd
`environment.d` drop-in), the 1Password SSH agent socket and its WSL
bridge, and the docker engine.

A whole topic that only belongs on one platform says so in a
`platforms.txt` instead; a desktop topic lists `linux-desktop` rather
than `linux` so it stays off WSL. `script/install.py` skips the others
and drops any dependency on a skipped topic.

## XDG Base Directory Compliance

This setup follows the XDG Base Directory specification:

| Variable | Default | Purpose |
|----------|---------|---------|
| XDG_CONFIG_HOME | ~/.config | Configuration files |
| XDG_DATA_HOME | ~/.local/share | Data files |
| XDG_CACHE_HOME | ~/.cache | Cache files |
| XDG_STATE_HOME | ~/.local/state | State files (logs, history) |

All tools are configured to respect these directories:
- ZSH history: `~/.local/state/zsh/history`
- Bash history: `~/.local/state/bash/history`
- Python history: `~/.local/state/python/history`
- Git config: `~/.config/git/config`
- mise installs/shims: `~/.local/share/mise/`

## Machine-Specific Configuration

Each machine has a JSON profile that decides what the installer does on
it: which SSH keys the 1Password agent exposes, which key signs commits,
which topics install, and which remote access it opens. Profiles live
**only in the [private overlay](#private-overlay-lsimons-dotfiles-private)**,
not in this public repository:

```
lsimons-dotfiles-private/machines/
├── default.json      # Defaults merged under every machine profile
└── <hostname>.json   # One per enrolled machine (`hostname -s`)
```

Keeping them private means someone who gets a change into this
repository cannot see the settings they would want to subvert (key
fingerprints, `auth`/`sign` flags, `remoteAccess`) and cannot add to
them: `get_machine_config()` in `script/helpers.py` never reads a
`machines/` directory here, and `mise run check` fails if one appears.

`get_machine_config()` loads `machines/default.json` and deep-merges
`machines/<hostname>.json` over it: objects merge key by key, and any
other value, lists included, replaces the default outright. Set
`DOTFILES_MACHINE_HOSTNAME` to load another machine's profile.

**Every machine must be enrolled before installing.** `default.json` intentionally has no SSH keys and no git signing key, so `get_machine_config()` refuses to fall back to it for a hostname with no dedicated file. The installer exits with an error rather than quietly generating a git config that signs commits with no signing key, or a 1Password SSH agent config that exposes no keys. To enroll a new machine, create `machines/<hostname>.json` in the private overlay before running the installer. The installer also stops if the overlay or its `default.json` is missing.

`mise run check` validates every profile in the overlay against the
schema below, when the overlay is present. CI has no overlay; there,
the check and the install dry run use the neutral profiles in
`tests/fixtures/private-overlay/machines/` (`default.json` and `ci.json`).

### Profile structure

Every key is optional in `<hostname>.json`. `default.json` must set
`git.user.name`, `git.user.email` and `git.user.signingkey` (normally
`null`). Unknown keys are errors.

| Key | Type | Purpose |
|-----|------|---------|
| `topics` | array of topic names | Install only these topics; see [Lean machines](#lean-machines-topics) |
| `git.user.name`, `git.user.email` | string | Commit identity |
| `git.user.signingkey` | string or `null` | Name of an `ssh.keys` entry with `sign: true` |
| `git.sign` | boolean | `false` turns commit signing off; see [Commit signing](#commit-signing-gitsign) |
| `git.gitlabHosts` | array of bare hostnames | See [Git credential helpers](#git-credential-helpers-gitgitlabhosts) |
| `ssh.keys` | array of key objects | Keys this machine knows about; see [SSH keys](#ssh-keys-ssh) |
| `ssh.aiKey` | string | Name of the `ssh.keys` entry (with `sign: true`) that AI agents sign with |
| `docker.vmMemoryGB`, `docker.vmCPUs` | positive integer | See [Rancher Desktop](#rancher-desktop-docker) |
| `docker.kubernetes` | boolean | See [Rancher Desktop](#rancher-desktop-docker) |
| `providers.litellm.op_account`, `.op_ref` | string | See [Provider credentials](#provider-credentials-providers) |
| `remoteAccess.sshd`, `.rex` | boolean | See [Remote access](#remote-access-remoteaccess) |
| `remoteAccess.allowFrom` | string (CIDR) | See [Remote access](#remote-access-remoteaccess) |
| `claude.docker`, `.dockerByDefault`, `.sbx`, `.removeDenyRules` | boolean | See [Claude Code](#claude-code-claude) |
| `claude.sbxSecrets` | object | See [claude-sbx](#claude-sbx); also used by `opencode-sbx` |
| `opencode.sbx` | boolean | See [opencode-sbx](#opencode-sbx) |
| `power.sleep` | boolean | See [Power](#power-power) |

A complete example, with placeholder values:

```json
{
  "git": {
    "user": { "signingkey": "me_id_ed25519" }
  },
  "ssh": {
    "aiKey": "me_ai_ed25519",
    "keys": [
      {
        "name": "me_id_ed25519",
        "fingerprint": "SHA256:...",
        "public_key": "ssh-ed25519 AAAA... me@example",
        "op_vault": "Private",
        "op_account": "my.1password.example",
        "auth": true,
        "sign": true
      },
      {
        "name": "me_ai_ed25519",
        "fingerprint": "SHA256:...",
        "public_key": "ssh-ed25519 AAAA... me_ai@example",
        "op_vault": "Private",
        "op_account": "my.1password.example",
        "auth": false,
        "sign": true
      }
    ]
  },
  "docker": { "vmMemoryGB": 8, "vmCPUs": 4 },
  "remoteAccess": { "sshd": true, "allowFrom": "192.168.1.0/24" }
}
```

### SSH keys (`ssh`)

Each `ssh.keys` entry describes one key held in 1Password. All seven
fields are required:

- `name`: the key's 1Password item name, and the value
  `git.user.signingkey` / `ssh.aiKey` refer to. Names must be unique.
- `op_vault`, `op_account`: where the item lives. `op_account` must be
  a sign-in address (`my.1password.eu`), not the CLI shorthand (`my`):
  the 1Password agent config only matches the former.
- `public_key`: the public half, used for the git signing key,
  `allowed_signers`, and `authorized_keys`.
- `fingerprint`: required for reference, so a profile can be checked by
  eye against 1Password; no installer reads it.
- `auth`: list the key in the 1Password SSH agent config (only
  `auth: true` keys are exposed) and, on an `sshd` machine, in
  `authorized_keys`.
- `sign`: the key may sign commits; it goes in `allowed_signers`.
  `git.user.signingkey` and `ssh.aiKey` must name a key with
  `sign: true`; `mise run check` rejects a reference to a missing or non-signing key.

### Private overlay (`lsimons-dotfiles-private`)

This repository is public. Anything that must not be — work machine
profiles, internal hostnames, work 1Password accounts, internal LLM
endpoints — lives in a separate private repository checked out next to
this one, at `../lsimons-dotfiles-private` (override with
`DOTFILES_PRIVATE_ROOT`). It holds every machine profile, so installing
requires it; only CI, which never installs for real, runs without it.

It mirrors this repository's layout, and only these paths are read:

| Path in the overlay | Effect |
|---------------------|--------|
| `machines/default.json`, `machines/<hostname>.json` | The machine profile; see [Machine-Specific Configuration](#machine-specific-configuration). This repository has no `machines/` |
| `<topic>/path.sh`, `rc.sh`, `completion.sh` (and `.zsh` / `.bash`) | Sourced by bashrc/zshrc right after this repository's files of the same phase, through the `$XDG_CONFIG_HOME/dotfiles/private` link `script/install.py` creates |
| `claude/settings.litellm.json` | Linked as `~/.claude/settings.litellm.json`, used by `claude-litellm` |
| `codex/config.toml` | Merged into `~/.codex/config.toml`: its top-level keys go before `codex/config.toml.base`, its tables after it |
| `opencode/opencode.json` | Deep-merged into `~/.config/opencode/opencode.json` |
| `pi-coding-agent/models.json` | Deep-merged into `~/.pi/agent/models.json` |
| `zed/settings.json` | Deep-merged into `~/.config/zed/settings.json` |

Without an overlay file, the OpenCode, Pi, and Zed configs are symlinks into
this repository, as usual. With one, they become regular files, so a
setting changed from inside the app is overwritten by the next install
(the previous file goes to `~/.dotfiles-backup/` first): make the change
in this repository or in the overlay instead.

### Lean machines (`topics`)

A machine that should not get the full setup lists the topics it wants:

```json
{
  "topics": ["bash", "claude", "git", "jq", "mise", "node", "zsh"]
}
```

Only those topics run. A dependency on a topic outside the list is
dropped rather than pulled in, so the list is the complete set: `claude`
depends on `ssh`, which depends on `1password`, and a machine that lists
`claude` without them gets neither. `mise run check` rejects a name that
is not a topic. Without `topics`, every topic runs as usual.

Shared lab machines use this. They run Claude Code agents for lsimons-bot inside
[claude-docker](https://github.com/schubergphilis/claude-docker), so they
get Claude Code, Rancher Desktop, git, gh, Tailscale and a shell, and
nothing else: no 1Password, no SSH keys, no other agents and no desktop
apps beyond the Tailscale menu-bar app. Joining the tailnet
(`tailscale up`) stays a manual step, as on every machine. Git
commits as lsimons-bot, unsigned (`git.sign: false`), over HTTPS with
gh's credential helper. To set one up, starting from Homebrew:

```bash
brew install python
mkdir -p ~/git/lsimons && cd ~/git/lsimons
git clone https://github.com/lsimons/lsimons-dotfiles.git
git clone https://github.com/lsimons/lsimons-skills.git
cd lsimons-dotfiles
./script/install.py         # also starts Rancher Desktop and builds the claude-docker image
gh auth login               # as lsimons-bot
```

### Commit signing (`git.sign`)

Commits are signed unless a machine sets `"git": {"sign": false}`. That is
for machines that hold no signing key at all; with signing on and no key,
every commit fails.

### Git credential helpers (`git.gitlabHosts`)

HTTPS remotes authenticate through the CLI that already holds a login:
`gh auth git-credential` is the default helper and answers for github.com
(and any host `gh auth login` was run for); each host in `git.gitlabHosts`
gets `glab auth git-credential`, so run `glab auth login --hostname <host>`
once per machine. `machines/default.json` lists `gitlab.com`; a machine
that uses a self-hosted GitLab overrides the list:

```json
{
  "git": {
    "gitlabHosts": ["gitlab.com", "gitlab.example.internal"]
  }
}
```

Both CLIs keep their token in the system keyring where one is reachable
(macOS Keychain, Secret Service on Linux) and fall back to a mode-0600
config file on a headless box. Azure DevOps is the exception: it needs
Entra ID OAuth, so `dev.azure.com` is scoped to Git Credential Manager,
written only where GCM is installed (Homebrew; mise on Debian and
Ubuntu, which have no package), with `credentialStore = secretservice` on Linux because GCM
refuses to run there without a store named.

### Rancher Desktop (`docker`)

```json
{
  "docker": {
    "vmMemoryGB": 4,
    "vmCPUs": 2,
    "kubernetes": false
  }
}
```

On macOS the `docker/` topic sizes Rancher Desktop's VM from these and
gives every Mac the same fixed settings: the moby engine (the docker CLI
needs it), no autostart, manual PATH management and no updater (Homebrew
and these dotfiles own both), no telemetry, and VZ with virtiofs.
`kubernetes` defaults to `false`; memory and CPUs are left alone when
unset. The whole `docker` key is optional.

A Rancher Desktop that has never been opened is started once with
`rdctl start --no-modal-dialogs --wait` and all of these settings, which
skips its first-run dialog and creates `~/.rd/bin` with the docker CLI.
After that the installer uses `rdctl set`, and only for settings that
differ. `rdctl set` only reaches a running Rancher Desktop; a stopped one
is left stopped and the installer prints the command instead. Linux has
no VM and ignores this key.

### Provider credentials (`providers`)

Some tools (currently the Codex, OpenCode and `claude-litellm` shell
wrappers, see `codex/rc.sh`, `opencode/rc.sh` and `claude/rc.sh`) need an LLM provider API key
that lives in 1Password under a different account on different machines
— e.g. a work account on a work laptop, a personal account
elsewhere. This is configured per machine under `providers`, mirroring
the shape of the existing `ssh.keys[].op_account`/`op_vault` fields:

```json
{
  "providers": {
    "litellm": {
      "op_account": "work",
      "op_ref": "op://Work/litellm-pat/token"
    }
  }
}
```

- `op_account` is passed to `op read --account`.
- `op_ref` is a full `op://vault/item/field` reference.
- Only a reference is stored here, never the secret itself.

Resolution happens at **call time**: `codex()`/`opencode()`/`claude-litellm()` invoke
`script/provider_credential.py <provider>`, which reads the CURRENT
machine's config (via `get_machine_config()`/`get_provider_credential()`
in `helpers.py`) and prints the account/reference for `op read` to
consume. A machine with no `providers.<provider>` entry configured fails
closed — the wrapper returns a non-zero exit and an explicit error
instead of falling back to another machine's account or reference.

### Remote access (`remoteAccess`)

Hosting SSH or Rex on the tailnet is opt-in per machine,
since each one lets another machine in:

```json
{
  "remoteAccess": {
    "allowFrom": "192.168.2.0/24",
    "rex": true,
    "sshd": true
  }
}
```

- `rex` makes the `rex/` topic serve Rex on the tailnet as well: a
  `rex.service` drop-in adds `--tailscale --tailscale-hostname
  <host>-rex`. Without it the server listens on its local socket only.
  The topic never restarts the server (that ends every session); it says
  when a restart is needed. In a Rex terminal `ssh/rc.sh` does not ask
  1Password for the AI key's passphrase (the dialog would open on the
  machine's screen); run `ssh-add-ai` and paste it, once per boot.
  Also in a Rex terminal, `zed` is a shell function (`rex/rc.sh`, on
  every machine, no opt-in). When the Rex app that owns the terminal is
  on another machine, `zed PATH...` asks that app to open
  `zed://ssh/<this host>/<absolute path>`, so Zed starts in front of you
  and edits here over SSH; with no path it opens the current directory.
  When the app is on this machine the real `zed` runs. This needs the
  host to accept SSH from the other machine (`sshd` below), Remote
  Control turned on in that Rex app (Settings > General), and its "Links
  That Open Apps" setting not on "never". A Rex app too old to offer
  `client.url.open` gets the URL printed as a link to click. The same
  goes for a plain SSH session (`SSH_CONNECTION` set, outside Rex): `zed`
  prints the links, and clicking one in the terminal on the other machine
  opens Zed there. Only paths are passed on:
  options such as `--wait` are refused, so keep a terminal editor as
  `$EDITOR`. A client counts as remote when it is connected over anything
  but the server's unix socket (in practice: Tailscale).
- `sshd` runs the `sshd/` topic: OpenSSH server enabled, `authorized_keys`
  generated from this machine's `ssh.keys` entries with `auth: true`,
  and password/root login disabled once at least one key is present.
  The config's keys live in a `# BEGIN lsimons-dotfiles` ... `# END
  lsimons-dotfiles` block that every run rewrites, so removing a key or
  setting `auth: false` revokes it; other lines are kept, except a copy
  of a key the config lists. The keys-only snippet is written before the
  server starts, and the server is stopped if `sshd -T` does not show it
  in effect (for example a `sshd_config` without the `Include` of
  `sshd_config.d`). Port 22 in ufw follows `allowFrom`: older rules this
  topic added (comment `ssh`) are deleted. Turning `sshd` off again
  stops and disables the server, deletes those rules and empties the
  block.
  On macOS it does the `authorized_keys` and password/root login parts
  (the same `/etc/ssh/sshd_config.d/10-lsimons-dotfiles.conf` snippet)
  and nothing else: turning the server on or off is Remote Login in
  System Settings (General > Sharing), which the topic reports but never
  changes.
  Agent forwarding to these hosts has two halves. `ssh/config.symlink`
  sets `ForwardAgent yes` for each host by name on every machine, and
  the generated `~/.ssh/config.agent` makes an SSH session that arrived
  with a forwarded agent use it instead of the local 1Password agent.
  Git commit signing in that session still goes through the local
  `op-ssh-sign`, not the forwarded agent. Rex has no agent forwarding,
  so a Rex terminal always uses the machine's own agent.
- `allowFrom` scopes the `sshd` ufw rule to one CIDR, normally the home
  LAN. Omit it to allow from anywhere the firewall already permits.

Both hosts depend on the `tailscale/` topic, which installs Tailscale on
every machine but leaves `tailscale up` to the user.

### Claude Code (`claude`)

```json
{
  "claude": {
    "docker": true,
    "dockerByDefault": false,
    "removeDenyRules": false
  }
}
```

- `docker` runs the `claude-docker/` topic. It checks out
  [claude-docker](https://github.com/schubergphilis/claude-docker) in
  `~/git/sbp/claude-docker` (not pinned: its upstream is trusted, see N4 in
  [THREAT-MODEL.md](./THREAT-MODEL.md)), links
  `~/.local/bin/claude-docker` to `claude-docker/bin/claude-docker.sh`,
  `~/.local/bin/git-sign` to `claude-docker/bin/git-sign.sh` and
  `~/.local/bin/claude-docker-sync` to `claude-docker/bin/claude-docker-sync.sh`,
  and builds the `claude-code:local` image if it is missing and docker is
  running. The wrapper runs the checkout's `run.sh` with
  `CLAUDE_DOCKER_IMAGE=claude-code-lsimons:local`, a personal image built
  from `claude-docker/image/` that adds mise and build-essential: projects
  get their `mise.toml` tool versions and `[env]` inside the container,
  and mise installs Linux builds into the persistent `claude-code-root`
  volume on first use (`mise install`). The image also has the shared
  libraries Playwright's Chromium needs, so `playwright install chromium`
  works inside the container, and minisign. `claude-docker-sync` copies the
  container's session transcripts from the `claude-code-home` volume into
  `~/.claude/projects`, one way and without deleting anything, using a small
  `claude-docker-sync:local` image (alpine plus rsync, from
  `claude-docker/sync-image/`). Only container projects are copied: they
  keep their `-workspaces-<name>` names, any other directory in the volume
  is skipped, and so are their `memory/` directories in any letter case, so
  container transcripts never land in a host project and container
  auto-memory never reaches host sessions. Without a running docker
  it warns and exits 0. uv, pnpm, cargo, Python
  and ruff are set to keep their bulk on the volume rather than on the
  slow workspace bind mount: `.venv` and `node_modules` hold symlinks,
  `target/` only final binaries. An existing `.venv` or `node_modules`
  keeps its old layout until removed. It also
  writes `~/.claude/settings.docker.json` from `claude/settings.json.base`,
  without `sandbox` or `hooks` and with `autoUpdates` off, since the image
  pins Claude Code. Opt-in because it needs a container engine and a
  ~2.4 GB image. After pulling the checkout, rebuild both images, in order:
  `docker build -t claude-code:local ~/git/sbp/claude-docker` and then
  `docker build -t claude-code-lsimons:local claude-docker/image`.
  `CLAUDE_DOCKER_IMAGE=claude-code:local claude-docker` runs the
  upstream image as-is. The container commits unsigned; `git sign
  [--no-push] [<base>]` on the host re-signs every commit since the
  branch forked from `<base>` (default `origin/main`), checks each
  signature, then pushes to origin's branch of the same name with
  `--force-with-lease`. The container can write the workspace, so `git
  sign` runs git with hooks and `core.fsmonitor` off and no pager, refuses
  a repository whose own config sets a key that runs a program, picks the
  signing key or redirects the push (`gpg.*`, `core.sshCommand`, `url.*`,
  `remote.*.pushurl`, includes, ...), refuses an origin that is not an
  `https://`, `ssh://` or `user@host:` URL, and pushes with an explicit
  `HEAD:refs/heads/<branch>` so no upstream or push refspec can send it to
  `main`. On a machine with claude-docker installed, `claude-docker/rc.sh`
  also exports `core.fsmonitor=false` as command-scope git config
  (`GIT_CONFIG_COUNT`), because the shell prompts run `git status` in
  whatever checkout you `cd` into.
- `dockerByDefault` (requires `docker`) makes `claude` in an interactive
  shell run `claude-docker --gh --glab`, and adds `claude-local` for the
  host install. `claude-local` loads project settings and skills, even a
  `.claude/` that a container session wrote: an accepted risk for now
  (`THREAT-MODEL.md` N5, issue #30). Both are shell functions in `claude-docker/rc.sh`, active
  while `~/.config/claude-docker/default-claude` exists; the installer
  writes that file, and removes it when the key is unset. Scripts that
  call `claude` still get the host install.
- `removeDenyRules` drops the `permissions.deny` list from both settings
  files.

### Power (`power`)

A machine used remotely must not suspend: a sleeping box drops off the
tailnet and nothing can wake it from another machine. The `power/`
topic turns sleep off per machine:

```json
{
  "power": {
    "sleep": false
  }
}
```

- `sleep: false` writes `/etc/systemd/sleep.conf.d/10-lsimons-dotfiles.conf`
  with `AllowSuspend=no`, `AllowHibernation=no`,
  `AllowSuspendThenHibernate=no` and `AllowHybridSleep=no`. logind then
  reports suspend as unavailable, so GNOME hides it and never suspends on
  idle (the login screen included), and `systemctl suspend` refuses.
  This replaces masking `sleep.target` and friends by hand.
- `true`, or no key, removes that drop-in if an earlier run wrote it.
  Masks set by hand are left alone; undo them with
  `sudo systemctl unmask sleep.target suspend.target hibernate.target hybrid-sleep.target`.

## 1Password Integration

Secrets are loaded from 1Password, not stored in git. See the [1Password topic](./1password).

Where the 1Password desktop app is installed, `op` is a shell function
(`1password/rc.sh`) that picks how to authenticate on every call:

- **Used from this machine** (a local terminal, or a Rex terminal whose
  app runs here): `OP_BIOMETRIC_UNLOCK_ENABLED=true`, so the desktop app
  approves the request. Needs **Settings → Developer → Integrate with
  1Password CLI** in the app.
- **Used from another machine** (SSH, or a Rex terminal whose app is
  elsewhere): plain `op`, with a session token from
  `eval $(op signin)`. The app's dialog would open on this machine's
  screen. The same applies when Rex cannot say which it is.

"Used from" is decided as for `zed`: by the Rex app that currently owns
the terminal (see [rex/README.md](./rex/README.md)). Set
`OP_BIOMETRIC_UNLOCK_ENABLED` yourself to override it. Scripts that run
the `op` binary directly do not go through the function.

## Customization

### Adding a New Topic

1. Create a directory:
   ```bash
   mkdir ~/.dotfiles/mytopic
   ```

2. Add files:
   - `rc.sh` - Shared shell config (auto-loaded in both bash and zsh)
   - `rc.zsh` - ZSH-specific config (optional)
   - `rc.bash` - Bash-specific config (optional)
   - `mytopic.symlink` - File to symlink
   - `install.py` - Installation script (optional)

3. Re-run installer:
   ```bash
   ~/.dotfiles/script/install.py
   ```

## Troubleshooting

### `ModuleNotFoundError: No module named 'tomllib'`

The installer needs Python 3.11 or newer, and macOS ships 3.9 in the
Command Line Tools. Install a newer Python and re-run:

```bash
brew install python              # macOS
sudo apt-get install -y python3  # Debian/Ubuntu
./script/install.py
```

On a Mac with no Homebrew either, install Homebrew first (see
https://brew.sh). The installer does that itself normally, but it cannot
get that far on Python 3.9.

### A topic was skipped on Linux

Expected for `dock`, `terminal`, `swiftdialog` and `timeout`, and under
WSL also for `fonts`, `ghostty`, `gnome`, `power`, `vivaldi` and `zed` — see
Platform Support above. The installer names every topic it skips and
why.

### Commit signing fails on Linux

Git signs through 1Password's `op-ssh-sign`, which needs the desktop app
running with the SSH agent enabled (Settings → Developer → Use the SSH
agent). `~/.ssh/config.agent`, generated by `ssh/install.py`, points ssh
at `~/.1password/agent.sock`.

Under WSL there is no `op-ssh-sign`; git signs with `ssh-keygen` through
the same socket, which the `1password-agent-bridge` systemd user service
provides from the Windows app. Check it with
`systemctl --user status 1password-agent-bridge` and
`SSH_AUTH_SOCK=~/.1password/agent.sock ssh-add -l`. It needs `npiperelay`
on the Windows side (`scoop install npiperelay`) and the SSH agent enabled
in the Windows 1Password app.

### AI commits fail to sign over SSH on Linux

The AI signing key is a passphrase-protected file in `~/.ssh`, named
after the machine's `ssh.aiKey` (its 1Password item, e.g.
`~/.ssh/lsimons_ai_ed25519`), not a 1Password agent key, so it needs an
ssh-agent. Naming it after the item keeps it apart from an AI key
forwarded from another machine's agent. Older installs had it as
`~/.ssh/ai_ed25519`; `ssh/install.py` renames that file. `ssh/install.py`
enables the `ssh-agent.socket` systemd user unit (or writes an equivalent
service where the distro ships none), and `ssh/rc.sh` exports its
socket as `SSH_AUTH_SOCK` when nothing else has set one. The socket is
`$XDG_RUNTIME_DIR/openssh_agent` with Debian/Ubuntu's unit and
`$XDG_RUNTIME_DIR/ssh-agent.socket` with the installer's own service. Where GNOME's own SSH
agent is installed (`gcr-ssh-agent.socket`, Ubuntu's desktop), the
installer masks it, so the desktop and SSH sessions share one agent.
That takes effect after a reboot: lingering keeps the systemd user
manager, and GNOME's agent with it, running across logouts. The GNOME
keyring itself keeps running. Interactive
shells then load the key with the passphrase from 1Password. Over SSH
there is no desktop app to approve that read, so the shell prints a hint
and you load it by hand once per boot:

```bash
ssh-add ~/.ssh/<aiKey>   # the IdentityFile in ~/.ssh/config.ai
```

Check with `ssh-add -l` and `systemctl --user status ssh-agent.socket`.

### XDG directories not created

Re-run installer:
```bash
~/.dotfiles/script/install.py
```

## Security

This is a personal project. Do not depend on it, and in particular do
not depend on its security. There is no support.

### Pinned downloads

What the installers fetch from upstream and then run, source in every
shell or trust as a signing key is pinned, so a compromised upstream or
download host cannot change it unnoticed
([THREAT-MODEL.md](./THREAT-MODEL.md), W1 and P1):

| What | Pin | Where |
| --- | --- | --- |
| Oh My Zsh, powerlevel10k, Bash-it | git commit, checked out detached and verified | `oh-my-zsh/`, `bash-it/` |
| Homebrew's `install.sh`, Scoop's `install.ps1` | git commit plus the file's SHA-256 | `script/install.py`, `windows/bootstrap-phase1.ps1` |
| mise, GitHub CLI, 1Password and Tailscale apt keys, 1Password debsig key | key fingerprints, checked before anything is written | `script/install.py` `APT_REPOS` |
| Lilex Nerd Font (Debian/Ubuntu) | Nerd Fonts release version plus the archive's SHA-256 | `fonts/install.py` |
| Vivaldi apt key | key fingerprint, checked before anything is written (expires 2027-02-07; see the comment there) | `vivaldi/install.py` |
| Claude Code (macOS, Linux) | release manifest signature, by the release key's fingerprint, then the binary's SHA-256 from it | `claude/install.py` |
| Claude Code (Windows) | WinGet `Anthropic.ClaudeCode` (hash in the winget-pkgs manifest) | `windows/bootstrap-phase1.ps1` |
| Terraform | version, plus tfenv's `use-gpgv` signature check against HashiCorp's key fingerprint | `terraform/install.py` |
| `gh stack` extension, memex herdr plugin | release tag (`gh extension install --pin`), tag commit (`herdr plugin install --ref`) | `gh/`, `memex/install.py` |
| mise in CI | `version:` on `jdx/mise-action` | `.github/workflows/ci.yml` |

Each pin carries a `# renovate:` comment that a custom manager in
`renovate.json` reads, so updates arrive as pull requests. Commit pins
that follow a branch have no release date for the 7-day
`minimumReleaseAge`, so Renovate opens them without the wait and never
automerges them: review the upstream diff before merging. A Renovate
bump of a commit whose file is also pinned by SHA-256 fails the
`Verify pinned downloads` CI step (`python3 script/verify_pins.py`) until
the new hash, which that step prints, is filled in by hand.

A merged pin reaches a machine on the next installer run. Checkouts
the installer made are moved to the new commit; topgrade's `shell` step,
which would pull Oh My Zsh and Bash-it to upstream HEAD, is disabled.

claude-docker is deliberately not pinned: the owner develops it and
reviews what is upstream before each install (THREAT-MODEL.md N4).

To report a vulnerability, use the "Report a vulnerability" button under
this repository's Security tab on GitHub.

## License

Apache License 2.0. See the [LICENSE](./LICENSE) file.

## Inspiration

- [holman/dotfiles](https://github.com/holman/dotfiles)
- [iheitlager/dotfiles](https://github.com/iheitlager/dotfiles)
- [XDG Base Directory Specification](https://specifications.freedesktop.org/basedir-spec/latest/)
