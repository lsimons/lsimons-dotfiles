# Rex: is this terminal used from here or from another machine?

`install.py` documents the server setup, and "Remote access" in the
[main README](../README.md#remote-access-remoteaccess) the opt-in. This
file is about telling a local Rex terminal from a remote one.

## Where the logic lives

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

## How it decides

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

## What has been checked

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
