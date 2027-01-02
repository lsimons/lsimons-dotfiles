# Docker Sandboxes

[claude-sbx](../claude-sbx/README.md) and [opencode-sbx](../opencode-sbx/README.md) each
run a coding agent in a local [Docker
Sandbox](https://docs.docker.com/sandboxes/get-started/). This topic holds what
they share: the sbx CLI, the image (`image/`) and the wrapper's code
(`sandbox.py`). It installs when `claude.sbx` or `opencode.sbx` is on. macOS only.
Only local sandboxes are used, never sbx's cloud mode.

## Setup

The topic installs the CLI from Docker's Homebrew tap. Run `sbx login` once
yourself, then `mise run install` again to build the image with your docker engine.

It also changes two of sbx's settings:

- `telemetry.disabled` is `true`. An sbx daemon that was already running keeps
  sending telemetry until `sbx daemon restart`, which stops all sandboxes.
- `sandbox.disk.dockerVolume` is `20g` instead of 10g: the disk for Docker images,
  containers and volumes inside each sandbox. Only new sandboxes get it; `sbx rm`
  an existing one to recreate it.

## Sandboxes

The sandbox is named after the repository, without a `lsimons-` or `labs-`
prefix; `opencode-sbx` adds `-opencode`, as sbx ties a sandbox to one agent.

### Clone mode

The agent works on a private clone inside the sandbox, at the repository's own
path (sbx "clone mode"). The clone starts at the branch the host has checked out,
without uncommitted or ignored files. The host checkout is mounted read-only at
`/run/sandbox/source`: the sandbox can't change it or its `.git`, but can read all
of it, ignored files included.

Work comes back through Git. The agent pushes to GitHub as usual, or you run
`git fetch sandbox-<sandbox>` while the sandbox runs. When the agent exits, the
wrapper lists unpushed commits with a command that fetches, merges, signs
(`git sign`) and pushes them, and counts uncommitted files. `sbx rm` deletes both.

A new clone has none of the project's own tools or dependencies yet, so run its
setup (such as `mise install`) once inside the sandbox.

### Direct mode

`--direct` mounts the directory read-write instead, for working on the same
files together and for directories that aren't a Git repository's main
checkout. The sandbox can then also write `.git/hooks` and anything else you
later run on the host. The mode is fixed when the sandbox is created; pass
`--direct` on every later start of such a sandbox too.

## Commit signing

Commits are signed with the machine's AI signing key (`ssh.aiKey`), as in
host sessions. sbx forwards the SSH agent in `SSH_AUTH_SOCK`, so the key stays
on the host; load it there with `ssh-add`. Without it, commits are unsigned and
the wrapper warns. An agent that offers any other key is not forwarded, and the
wrapper refuses to start if the sandbox reaches one anyway, for example through
sbx's `ssh.agentSocketPath` setting. `git sign` still re-signs a branch with
your own key.

## Secrets (`claude.sbxSecrets`)

Both wrappers use these. Tokens come from 1Password. Name `op://` references in
the machine's profile in the private overlay (a string, or `ref` plus `account`;
`github` and `openai` are supported):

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

## Limits

Not there yet compared with [claude-docker](../claude-docker/README.md): cloud logins,
and the filtering of GitHub API calls.
