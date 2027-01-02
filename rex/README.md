# Rex

[Rex](https://superlogical.com) personal server on Ubuntu Desktop: Superlogical's
apt repository (snapshot suite, pinned so Ubuntu's unrelated Perl `rex` never
wins), with `rex.socket` and `rex.service` as user units and lingering on. The
macOS app is not set up yet. `install.py` documents the server setup.

## Serving Rex on the tailnet (`remoteAccess.rex`)

Opt-in per machine, since it lets other machines in:

```json
{
  "remoteAccess": { "rex": true }
}
```

This makes the topic serve Rex on the tailnet as well: a
`rex.service` drop-in adds `--tailscale --tailscale-hostname
<host>-rex`. Without it the server listens on its local socket only.
The topic never restarts the server (that ends every session); it says
when a restart is needed. In a Rex terminal `ssh/rc.sh` does not ask
1Password for the AI key's passphrase (the dialog would open on the
machine's screen); run `ssh-add-ai` and paste it, once per boot.

This depends on the `tailscale/` topic, which installs Tailscale on every machine
but leaves `tailscale up` to the user.

## `zed` from another machine

In a Rex terminal, `zed` is a shell function (`rex/rc.sh`, on
every machine, no opt-in). When the Rex app that owns the terminal is
on another machine, `zed PATH...` asks that app to open
`zed://ssh/<this host>/<absolute path>`, so Zed starts in front of you
and edits here over SSH; with no path it opens the current directory.
When the app is on this machine the real `zed` runs. This needs the
host to accept SSH from the other machine ([sshd](../sshd/README.md)), Remote
Control turned on in that Rex app (Settings > General), and its "Links
That Open Apps" setting not on "never". A Rex app too old to offer
`client.url.open` gets the URL printed as a link to click. The same
goes for a plain SSH session (`SSH_CONNECTION` set, outside Rex): `zed`
prints the links, and clicking one in the terminal on the other machine
opens Zed there. Only paths are passed on:
options such as `--wait` are refused, so keep a terminal editor as
`$EDITOR`. A client counts as remote when it is connected over anything
but the server's unix socket (in practice: Tailscale).

## Is this terminal used from here or from another machine?

This is how the topic tells a local Rex terminal from a remote one.

### Where the logic lives

| File | Role |
|------|------|
| `zed_remote.py`, `remote_client()` | The detection: the remote Rex app a terminal is used from, or `None` if local |
| `session_is_local.py` | The same answer as an exit code, for shell scripts: 0 local, 1 remote. Uses `SSH_CONNECTION` outside Rex |
| `rc.sh` | `zed` opens on the machine you are using |
| `../1password/rc.sh` | `op` uses the desktop app only when local |

Reuse these instead of testing `REX_BLOCK`: Rex sets that in every
terminal, local or remote. `../ssh/rc.sh` is the exception: it runs at
shell startup and treats every Rex terminal as remote, so it never
prompts through 1Password there.

### How it decides

1. `rex block inspect "$REX_BLOCK" --json` gives the block's `owner` and
   session.
2. `rex client ls --json` gives the connected clients. The owner is local
   if its `principal.transport` is `unix`, and remote otherwise (in
   practice `tailscale`).
3. If the owner is not attached, the only remote app attached to the
   session counts. With several, it is an error rather than a guess;
   `session_is_local.py` then reports remote.

The **owner** is the app that currently holds the terminal, which takes
its size and colors from it. It is not the app that created the terminal:
another app can claim it (`session.own_block`), and it passes on when the
owner disconnects. `rex api describe session.own_block` has the rules.
So check at the moment of use; an answer from shell startup goes stale.

### What has been checked

With Rex 1.0.2 (app) and a 1.1.0 snapshot (server), on 2027-01-01:

- A terminal used over Tailscale is detected as remote, also when it is
  older than the connection that owns it.
- A terminal used through the app on the same machine is local.

Not checked:

- With a local and a remote app attached to one terminal, whether
  clicking into it is enough for an app to become its owner.
- Connections through an `ssh://` endpoint. If Rex tunnels those to the
  server's unix socket, they would look local.

To check, run this in the terminal from each machine in turn:

```sh
python3 ~/.dotfiles/rex/session_is_local.py && echo local || echo remote
```
