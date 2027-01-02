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

## Quick start

These dotfiles install natively on **macOS** and **Ubuntu**, including
Ubuntu under **WSL2**. Native Windows is not a target of `install.py`; the `windows/`
directory bootstraps a Windows host with PowerShell instead. Pick your
platform:

| You are on | Do this |
|------------|---------|
| macOS | [Prepare](docs/MACOS_SETUP.md), then [install](#install) |
| Ubuntu (desktop or server) | [Install](#install); see [notes](docs/UBUNTU_SETUP.md) |
| Windows 11 | Bootstrap Windows with [windows/README.md](windows/README.md), then optionally add [WSL2](docs/WSL_UBUNTU_SETUP.md) |
| Ubuntu under WSL2 | [Prepare Windows](docs/WSL_UBUNTU_SETUP.md), then install inside WSL |

For a fresh AI-agent VM (UTM, Little Snitch, accounts), read
[AGENT_SETUP.md](docs/AGENT_SETUP.md) first; the Windows 11 ARM64
variant is [AGENT_WINDOWS_SETUP.md](docs/AGENT_WINDOWS_SETUP.md).

### Install

Every machine must be enrolled before installing: the installer refuses
to run for a hostname without a `machines/<hostname>.json` in the private
overlay, so clone that first (see
[Machine-Specific Configuration](docs/MACHINE_CONFIG.md)).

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

### Validate the repo

Run `mise run check` (or `python3 script/check.py`) to validate the
repo without touching your system — this is what CI runs on every push.
Prefer `mise run check`: it provisions ruff, shellcheck and actionlint
from `.mise.toml`'s `[tools]` section at exactly the versions CI uses.
The bare `check.py` entry point fails, rather than skipping, when those
tools are not on PATH.

`mise run ci` runs everything CI runs — `check` plus the zizmor
workflow audit — and `mise run ci-watch` follows the real run on GitHub.

## What gets installed

The installation script (`./script/install.py`) will:

1. **Bootstrap the package manager** — Homebrew plus `python@3` on macOS;
   on Ubuntu the build prerequisites plus the vendor apt repositories for
   mise, GitHub CLI and 1Password, which Ubuntu's own archive lacks or
   ships stale
2. **Create `~/.dotfiles` symlink** pointing to this repository
3. **Set up XDG directories** (`~/.config`, `~/.local/share`, `~/.cache`, `~/.local/state`)
4. **Symlink dotfiles** to appropriate locations
5. **Run topic installers** for development tools, skipping any whose
   `platforms.txt` excludes the current platform

### Topics

Topics with a link have a README with their details and settings; for the others,
see the top of their `install.py`.

| Topic | Installs |
|-------|----------|
| [`1password/`](1password/README.md) | 1Password app and CLI (`op`) |
| [`agents/`](agents/README.md) | Shared coding-agent instructions, [lsimons-skills](https://github.com/lsimons/lsimons-skills) links, repository config sync, `agent-browser` CLI |
| `agentsview/` | [AgentsView](https://www.agentsview.io) browser for past coding-agent sessions |
| `ansible/` | Ansible and related tools |
| [`antigravity/`](antigravity/README.md) | Google Antigravity CLI (`agy`) and configuration |
| `antigravity-desktop/` | Antigravity desktop app and the LSD Warm theme plugin. **Desktop only** |
| `aws/` | AWS CLI and default config; `saml2aws` with the Browser provider for Okta OIE and a pinned Playwright Chromium |
| `azure/` | Azure CLI (`az`) |
| `bash/` | Bash configuration and directories |
| `bash-it/` | Bash-it framework (prompt, plugins) |
| `btop/` | [btop](https://github.com/aristocratos/btop) resource monitor |
| `cairo/` | cairo graphics library and pycairo build deps; use pycairo with `uv run --with pycairo` |
| [`claude/`](claude/README.md) | Claude Code CLI and configuration; `claude-litellm` runs it against a LiteLLM proxy |
| [`claude-docker/`](claude-docker/README.md) | [claude-docker](https://github.com/schubergphilis/claude-docker), Claude Code in a container, and `git sign`. **Opt-in** via `claude.docker` |
| [`claude-sbx/`](claude-sbx/README.md) | Claude Code in a local Docker Sandbox. **macOS only**, **opt-in** via `claude.sbx` |
| [`codex/`](codex/README.md) | OpenAI Codex CLI and configuration |
| [`colors/`](colors/README.md) | `pastel` color CLI, and docs for theme files across tools |
| [`copilot/`](copilot/README.md) | GitHub Copilot CLI and configuration |
| `dock/` | Pins apps to the macOS Dock. **macOS only** |
| [`docker/`](docker/README.md) | Rancher Desktop on macOS; the docker engine, compose and buildx on Linux |
| `fnox/` | fnox (1Password secret injection, via mise) |
| `fonts/` | Cascadia Code, Iosevka, JetBrains Mono, Lilex, Lilex Nerd Font. **Desktop only** |
| `gemini/` | Uninstalls Gemini CLI (replaced by `antigravity/`), keeping its files in `~/.dotfiles-backup/` |
| `gh/` | GitHub CLI + extensions (`gh stack`) |
| `ghostty/` | Ghostty terminal. **Desktop only** |
| [`git/`](git/README.md) | Git, credential helpers, git-filter-repo, Git LFS |
| `glab/` | GitLab CLI (`glab`) |
| `gnome/` | GNOME dash favourites, default terminal, dark style and monospace font. **Linux desktop only** |
| `gnu-tools/` | GNU sed (`gsed`) and `watch`. **macOS only** |
| `go/` | Go (via mise) |
| `herdr/` | herdr terminal agent multiplexer + LSD Warm Light theme |
| `jdk/` | OpenJDK (via mise) |
| `jq/` | jq JSON processor (used by the coding-agent status lines) |
| `memex/` | memex agent-transcript search + its herdr plugin |
| `micro/` | [micro](https://micro-editor.github.io/) terminal editor with the LSD Warm colorschemes |
| [`mise/`](mise/README.md) | mise (polyglot tool version manager) |
| [`node/`](node/README.md) | Node.js (via mise) and pnpm (via corepack), with a 7-day release-age window |
| `oh-my-zsh/` | Oh My Zsh + powerlevel10k |
| [`opencode/`](opencode/README.md) | OpenCode 2 CLI and configuration |
| [`opencode-sbx/`](opencode-sbx/README.md) | OpenCode in a local Docker Sandbox, with GitHub Copilot and LiteLLM. **macOS only**, **opt-in** via `opencode.sbx` |
| `openspec/` | openspec (mise npm tool) |
| `pi-coding-agent/` | pi coding agent (mise npm tool) and configuration |
| `postgres/` | PostgreSQL 16 client, keg-only and **not linked**. **macOS only** |
| [`power/`](power/README.md) | Whether the machine may sleep, via `power.sleep`. **Linux desktop only** |
| `python/` | Python (via mise) + XDG config |
| `quarto/` | Quarto |
| [`rex/`](rex/README.md) | [Rex](https://superlogical.com) personal server on Ubuntu Desktop, and `zed` across machines |
| `ruby/` | Ruby (via mise) |
| `rust/` | Rust (via mise) + CARGO_HOME |
| [`sbx/`](sbx/README.md) | Docker Sandboxes CLI, and what the two `-sbx` topics share. **macOS only** |
| `secretive/` | [Secretive](https://github.com/maxgoedjen/secretive) (Secure Enclave SSH agent) and `age-plugin-se`; key creation stays manual. **macOS only** |
| `sh/` | Shared shell configuration (PATH, XDG, settings) |
| [`ssh/`](ssh/README.md) | SSH client configuration and agents |
| [`sshd/`](sshd/README.md) | OpenSSH server, keys-only. **Opt-in** via `remoteAccess.sshd` |
| `swiftdialog/` | swiftDialog. **macOS only** |
| `tailscale/` | Tailscale; joining the tailnet stays manual |
| `terminal/` | Terminal.app "LSD Warm Light" profile. **macOS only** |
| `terraform/` | tfenv and Terraform |
| `timeout/` | `timeout` command. **macOS only** |
| `tmux/` | tmux |
| `toolbelt/` | ripgrep, fd, bat, yq, ast-grep, shellcheck, shfmt, hyperfine, typst, pandoc, cloudflared, age, socat, tokei |
| `topgrade/` | topgrade (automated updates), which also refreshes uv tools from local checkouts |
| `uv/` | uv (Python package manager) |
| `vivaldi/` | Vivaldi browser. **Desktop only** |
| `wordpress/` | WordPress shell environment |
| `zed/` | Zed editor. **Desktop only** |
| `zsh/` | ZSH itself and its directories |

## Documentation

- [Platforms](docs/PLATFORMS.md), with setup notes for [macOS](docs/MACOS_SETUP.md),
  [Ubuntu](docs/UBUNTU_SETUP.md), [WSL2](docs/WSL_UBUNTU_SETUP.md) and
  [Windows](windows/README.md), and installer troubleshooting
- [Machine-specific configuration](docs/MACHINE_CONFIG.md): profiles, the private
  overlay, lean machines and provider credentials
- [Writing a topic](docs/TOPICS.md): structure, file naming, packages and XDG
  directories
- [Pinned downloads](docs/PINNED_DOWNLOADS.md)
- [Threat model](THREAT-MODEL.md) and [sandbox trust model](docs/AGENT_SANDBOX_TRUST_MODEL.md)
- [AGENTS.md](AGENTS.md): instructions for AI coding agents working on this repository

## Structure

```
.
├── script/           # Installation scripts and helpers
│   ├── install.py    # Main installer (supports --dry-run)
│   ├── check.py      # Validation checks (py_compile, ruff, shellcheck, actionlint, JSON, tests, install dry-run)
│   └── helpers.py    # Shared functions for topic installers
├── tests/fixtures/private-overlay/machines/  # Neutral stand-in profiles for the dry run and CI
└── <topic>/          # One directory per topic (see the table above)
```

## Security

This is a personal project. Do not depend on it, and in particular do
not depend on its security. There is no support.

What the installers download and then run is pinned; see
[Pinned downloads](docs/PINNED_DOWNLOADS.md).

To report a vulnerability, use the "Report a vulnerability" button under
this repository's Security tab on GitHub.

## License

Apache License 2.0. See the [LICENSE](LICENSE) file.

## Inspiration

- [holman/dotfiles](https://github.com/holman/dotfiles)
- [iheitlager/dotfiles](https://github.com/iheitlager/dotfiles)
- [XDG Base Directory Specification](https://specifications.freedesktop.org/basedir-spec/latest/)
