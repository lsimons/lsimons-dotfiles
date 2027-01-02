# OpenSSH server

Opt-in per machine, since it lets other machines in:

```json
{
  "remoteAccess": {
    "allowFrom": "192.168.2.0/24",
    "sshd": true
  }
}
```

The topic depends on `tailscale/`, which installs Tailscale on every machine but
leaves `tailscale up` to the user. Rex on the tailnet is a separate choice; see
[rex](../rex/README.md#serving-rex-on-the-tailnet-remoteaccessrex).

## Linux (`remoteAccess.sshd`)

`sshd` enables the OpenSSH server, generates `authorized_keys` from this machine's
`ssh.keys` entries with `auth: true`, and disables password and root login once at
least one key is present.

The config's keys live in a `# BEGIN lsimons-dotfiles` ... `# END
lsimons-dotfiles` block that every run rewrites, so removing a key or setting
`auth: false` revokes it. Other lines are kept, except a copy of a key the config
lists.

The keys-only snippet is written before the server starts, and the server is
stopped if `sshd -T` does not show it in effect (for example a `sshd_config`
without the `Include` of `sshd_config.d`).

Turning `sshd` off again stops and disables the server, deletes this topic's ufw
rules and empties the block.

## Firewall (`remoteAccess.allowFrom`)

`allowFrom` scopes the ufw rule for port 22 to one CIDR, normally the home LAN.
Omit it to allow from anywhere the firewall already permits. Older rules this
topic added (comment `ssh`) are deleted.

## macOS

On macOS the topic does the `authorized_keys` and password/root login parts (the
same `/etc/ssh/sshd_config.d/10-lsimons-dotfiles.conf` snippet) and nothing else.
Turning the server on or off is Remote Login in System Settings (General >
Sharing), which the topic reports but never changes.

## Agent forwarding

Agent forwarding to these hosts has two halves. `ssh/config.symlink` sets
`ForwardAgent yes` for each host by name on every machine, and the generated
`~/.ssh/config.agent` makes an SSH session that arrived with a forwarded agent use
it instead of the local 1Password agent. Git commit signing in that session still
goes through the local `op-ssh-sign`, not the forwarded agent. Rex has no agent
forwarding, so a Rex terminal always uses the machine's own agent.
