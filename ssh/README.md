# SSH client

SSH configuration: 1Password's agent, agent forwarding to my own hosts, no
post-quantum warning. On Linux also an `ssh-agent` systemd user unit that holds
the AI signing key; `ssh-add-ai` loads the key by passphrase from a remote (SSH
or Rex) session. The server side is [sshd](../sshd/README.md).

## Keys (`ssh.keys`)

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

## AI commits fail to sign over SSH on Linux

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
