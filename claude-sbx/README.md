# claude-sbx

Claude Code in a local [Docker
Sandbox](https://docs.docker.com/sandboxes/get-started/), with claude-docker's
tools and your Claude config. Opt-in per machine with `"claude": {"sbx": true}`.
[sbx/README.md](../sbx/README.md) has the setup, clone and direct mode, commit signing
and secrets.

```bash
claude-sbx                      # sandbox for this repo, created on first use
claude-sbx ~/repo ~/docs:ro     # extra directories, fixed at creation
claude-sbx --direct             # edit the host checkout itself, no clone
claude-sbx -- --continue        # arguments for claude
claude-sbx -- --permission-mode auto  # auto mode instead of no prompts
claude-sbx --build              # rebuild the image; then `sbx rm` old sandboxes
claude-sbx --sync               # copy transcripts, list unpushed work, e.g. before `sbx rm`
```

## Configuration

Every start copies `CLAUDE.md`, `agents/`, `commands/`, `skills/`, `themes/`, the
status line, your git name and email, and claude-docker's variant of
`claude/settings.json.base` into the sandbox.

Claude runs without permission prompts and without its own Bash sandbox,
also where a repository's `.claude/settings.local.json` turns that on: the
sbx sandbox takes their place. The deny and ask rules still apply.

The status line's monthly cost comes from the host's `ccusage`, which the
wrapper runs at the start and every five minutes; only the total goes into
the sandbox. It includes sandbox sessions once their transcripts are copied.

## Transcripts

When Claude exits, the sandbox's session transcripts are copied to
`~/.claude/projects/-sandboxes-<sandbox>-<project>/`, one way and without
deleting anything. They stay apart from the host's own projects, so host
sessions don't resume them, and the sandbox's `memory/` is not copied. If the
terminal was closed first, the next exit or `--sync` catches up. `sbx rm`
deletes the sandbox's own copy.
