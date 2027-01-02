# claude-docker

Runs Claude Code in a container with
[claude-docker](https://github.com/schubergphilis/claude-docker). Opt-in per
machine, because it needs a container engine and a ~2.4 GB image:

```json
{
  "claude": {
    "docker": true,
    "dockerByDefault": false
  }
}
```

## What `docker` installs

- A checkout of claude-docker in `~/git/sbp/claude-docker`. It is not pinned: its
  upstream is trusted, see N4 in [THREAT-MODEL.md](../THREAT-MODEL.md).
- Links in `~/.local/bin`: `claude-docker` to `bin/claude-docker.sh`, `git-sign`
  to `bin/git-sign.sh` and `claude-docker-sync` to `bin/claude-docker-sync.sh`.
- The `claude-code:local` image, if it is missing and docker is running, and
  `claude-code-lsimons:local` on top of it.
- `~/.claude/settings.docker.json`, from `claude/settings.json.base` without
  `sandbox` or `hooks` and with `autoUpdates` off, since the image pins Claude
  Code.

## Images

The wrapper runs the checkout's `run.sh` with
`CLAUDE_DOCKER_IMAGE=claude-code-lsimons:local`, a personal image built from
`image/` that adds mise and build-essential. Projects get their `mise.toml` tool
versions and `[env]` inside the container, and mise installs Linux builds into
the persistent `claude-code-root` volume on first use (`mise install`). The image
also has minisign and the shared libraries Playwright's Chromium needs, so
`playwright install chromium` works inside the container.

uv, pnpm, cargo, Python and ruff are set to keep their bulk on the volume rather
than on the slow workspace bind mount: `.venv` and `node_modules` hold symlinks,
`target/` only final binaries. An existing `.venv` or `node_modules` keeps its
old layout until removed.

After pulling the checkout, rebuild both images, in order:

```bash
docker build -t claude-code:local ~/git/sbp/claude-docker
docker build -t claude-code-lsimons:local claude-docker/image
```

`CLAUDE_DOCKER_IMAGE=claude-code:local claude-docker` runs the upstream image
as-is.

## Transcripts (`claude-docker-sync`)

`claude-docker-sync` copies the container's session transcripts from the
`claude-code-home` volume into `~/.claude/projects`, one way and without deleting
anything, using a small `claude-docker-sync:local` image (alpine plus rsync, from
`sync-image/`). Only container projects are copied: they keep their
`-workspaces-<name>` names, any other directory in the volume is skipped, and so
are their `memory/` directories in any letter case. So container transcripts never
land in a host project and container auto-memory never reaches host sessions.
Without a running docker it warns and exits 0.

## Signing commits (`git sign`)

The container commits unsigned. `git sign [--no-push] [<base>]` on the host
re-signs every commit since the branch forked from `<base>` (default
`origin/main`), checks each signature, then pushes to origin's branch of the same
name with `--force-with-lease`.

The container can write the workspace, so `git sign`:

- runs git with hooks and `core.fsmonitor` off and no pager;
- refuses a repository whose own config sets a key that runs a program, picks the
  signing key or redirects the push (`gpg.*`, `core.sshCommand`, `url.*`,
  `remote.*.pushurl`, includes, ...);
- refuses an origin that is not an `https://`, `ssh://` or `user@host:` URL;
- pushes with an explicit `HEAD:refs/heads/<branch>`, so no upstream or push
  refspec can send it to `main`.

On a machine with claude-docker, claude-sbx or opencode-sbx installed, `rc.sh`
also exports `core.fsmonitor=false` as command-scope git config
(`GIT_CONFIG_COUNT`), because the shell prompts run `git status` in whatever
checkout you `cd` into.

## Container by default (`dockerByDefault`)

`dockerByDefault` (requires `docker`) makes `claude` in an interactive shell run
`claude-docker --gh --glab`, and adds `claude-local` for the host install.
`claude-local` loads project settings and skills, even a `.claude/` that a
container session wrote: an accepted risk for now
([THREAT-MODEL.md](../THREAT-MODEL.md) N5, issue #30).

Both are shell functions in `rc.sh`, active while
`~/.config/claude-docker/default-claude` exists; the installer writes that file,
and removes it when the key is unset. Scripts that call `claude` still get the
host install.
