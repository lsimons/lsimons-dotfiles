# Machine-specific configuration

Each machine has a JSON profile that decides what the installer does on
it: which SSH keys the 1Password agent exposes, which key signs commits,
which topics install, and which remote access it opens. Profiles live
**only in the [private overlay](#private-overlay)**,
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

## Profile structure

Every key is optional in `<hostname>.json`. `default.json` must set
`git.user.name`, `git.user.email` and `git.user.signingkey` (normally
`null`). Unknown keys are errors.

| Key | Type | Purpose |
|-----|------|---------|
| `topics` | array of topic names | Install only these topics; see [Lean machines](#lean-machines-topics) |
| `git.user.name`, `git.user.email` | string | Commit identity |
| `git.user.signingkey` | string or `null` | Name of an `ssh.keys` entry with `sign: true` |
| `git.sign` | boolean | `false` turns commit signing off; see [Commit signing](../git/README.md#commit-signing-gitsign) |
| `git.gitlabHosts` | array of bare hostnames | See [Git credential helpers](../git/README.md#credential-helpers-gitgitlabhosts) |
| `ssh.keys` | array of key objects | Keys this machine knows about; see [SSH keys](../ssh/README.md#keys-sshkeys) |
| `ssh.aiKey` | string | Name of the `ssh.keys` entry (with `sign: true`) that AI agents sign with |
| `docker.vmMemoryGB`, `docker.vmCPUs` | positive integer | See [Rancher Desktop](../docker/README.md) |
| `docker.kubernetes` | boolean | See [Rancher Desktop](../docker/README.md) |
| `providers.litellm.op_account`, `.op_ref` | string | See [Provider credentials](#provider-credentials-providers) |
| `remoteAccess.sshd`, `.rex` | boolean | Let other machines in: see [sshd](../sshd/README.md) and [Rex](../rex/README.md#serving-rex-on-the-tailnet-remoteaccessrex) |
| `remoteAccess.allowFrom` | string (CIDR) | See [sshd](../sshd/README.md) |
| `claude.docker`, `.dockerByDefault` | boolean | See [claude-docker](../claude-docker/README.md) |
| `claude.removeDenyRules` | boolean | See [Claude Code](../claude/README.md#deny-rules-clauderemovedenyrules) |
| `claude.sbx` | boolean | See [claude-sbx](../claude-sbx/README.md) |
| `claude.sbxSecrets` | object | For `claude-sbx` and `opencode-sbx`; see [Secrets](../sbx/README.md#secrets-claudesbxsecrets) |
| `opencode.sbx` | boolean | See [opencode-sbx](../opencode-sbx/README.md) |
| `power.sleep` | boolean | See [Power](../power/README.md) |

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

## Private overlay

This repository is public. Anything that must not be — work machine
profiles, internal hostnames, work 1Password accounts, internal LLM
endpoints — lives in a separate private repository checked out next to
this one, at `../lsimons-dotfiles-private` (override with
`DOTFILES_PRIVATE_ROOT`). It holds every machine profile, so installing
requires it; only CI, which never installs for real, runs without it.

It mirrors this repository's layout, and only these paths are read:

| Path in the overlay | Effect |
|---------------------|--------|
| `machines/default.json`, `machines/<hostname>.json` | The machine profile; see [above](#profile-structure). This repository has no `machines/` |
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

## Lean machines (`topics`)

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

## Provider credentials (`providers`)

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
