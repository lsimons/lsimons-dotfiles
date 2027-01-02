#!/usr/bin/env python3
"""claude-sbx: run Claude Code in a local Docker Sandbox (sbx) for this repo.

    claude-sbx [--direct] [DIR [EXTRA_DIR[:ro] ...]] [-- claude args]
    claude-sbx --build
    claude-sbx --sync [DIR]

The sandbox is named after the repository (or directory) and created on
first use from the claude-sbx:local template; later runs reuse it. Claude works
on a private clone at the repo's host path, with the repo itself mounted
read-only at /run/sandbox/source ("clone mode"). --direct mounts the directory
read-write instead. Each start copies your Claude config and git identity into
the sandbox, as claude-docker does. Commits are signed with the AI signing key
through the forwarded SSH agent. When Claude exits, its transcripts are copied
to the host and unpushed work is listed; --sync does only that.

Claude skips permission prompts and its own Bash sandbox: the sbx sandbox
replaces both. Deny and ask rules still apply.

~/.local/bin/claude-sbx links here; see claude-sbx/install.py. What it shares
with opencode-sbx is in sbx/sandbox.py.
"""

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO_ROOT / "script"), str(REPO_ROOT / "sbx")]
from helpers import HOME, get_machine_config
from sandbox import (
    Agent,
    Error,
    copy_config,
    copy_instructions,
    in_sandbox,
    main,
    stash_and_read,
    write_file,
)

SANDBOX_CLAUDE_DIR = "/home/agent/.claude"
# Copied from ~/.claude on every start, replacing what the sandbox has.
CONFIG_ITEMS = ("agents", "commands", "skills", "themes", "statusline-command.sh")
# Passed on claude's command line, which a repository's .claude/settings.json
# and settings.local.json (shared with host sessions) can't override. The mode
# is a flag, not a defaultMode setting: a resumed session's saved mode beats
# that. The caller's own --permission-mode comes later and wins.
SESSION_ARGS = (
    "--permission-mode", "bypassPermissions",
    "--settings", json.dumps({"sandbox": {"enabled": False}}),
)  # fmt: skip
# Where statusline-command.sh looks, on the host and in the sandbox.
COST_CACHE = "/home/agent/.cache/claude/ccusage-monthly.json"
COST_INTERVAL = 300
# What a transcript path may hold. ASCII only, so that no name can become
# another one on a filesystem that ignores case or normalises Unicode.
TRANSCRIPT_PART = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._-]*")


def host_settings():
    """claude-docker's container settings: the same base, without host-only keys."""
    spec = importlib.util.spec_from_file_location(
        "claude_docker_install", REPO_ROOT / "claude-docker" / "install.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    base = json.loads(module.SETTINGS_BASE.read_text())
    return module.docker_settings(base, get_machine_config()[0])


def guard_hook(hook):
    """Make a hook do nothing when its program is missing.

    sbx v0.57.0 configures /usr/local/bin/sbx-claude-hook without always
    installing it, and then every prompt reports a failed hook.
    """
    command = hook.get("command", "")
    program = command.partition(" ")[0]
    if not program.startswith("/"):
        return hook
    return {**hook, "command": f"if [ -x {program} ]; then {command}; fi"}


def merge_settings(sandbox, ours):
    """Ours wins, but sbx's own hooks, env and other keys (auth helper) stay."""
    merged = {**sandbox, **ours}
    merged["env"] = {**sandbox.get("env", {}), **ours.get("env", {})}
    hooks = {
        event: [
            {**entry, "hooks": [guard_hook(hook) for hook in entry.get("hooks", [])]}
            for entry in entries
        ]
        for event, entries in sandbox.get("hooks", {}).items()
    }
    for event, entries in ours.get("hooks", {}).items():
        hooks[event] = hooks.get(event, []) + entries
    merged["hooks"] = hooks
    return merged


def sync_config(name, claude_dir):
    copy_config(name, claude_dir, SANDBOX_CLAUDE_DIR, CONFIG_ITEMS)
    copy_instructions(name, claude_dir, SANDBOX_CLAUDE_DIR, "CLAUDE.md")
    sandbox_settings = json.loads(stash_and_read(name, SANDBOX_CLAUDE_DIR, "settings.json", "{}"))
    merged = merge_settings(sandbox_settings, host_settings())
    write_file(name, SANDBOX_CLAUDE_DIR, "settings.json", json.dumps(merged, indent=2) + "\n")


def monthly_cost():
    """This month's spend from the host's ccusage, in its JSON shape, or None.

    It counts sandbox sessions too, once sync_transcripts has copied them.
    Only the total goes into the sandbox, not the usage history.
    """
    result = subprocess.run(
        ["ccusage", "claude", "monthly", "--json"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        env={**os.environ, "CCUSAGE_TELEMETRY_DISABLED": "1"},
        check=True,
    )
    month = datetime.now().astimezone().strftime("%Y-%m")
    for row in json.loads(result.stdout).get("monthly", []):
        if row.get("period", row.get("month")) == month:
            return {"monthly": [{"period": month, "totalCost": row["totalCost"]}]}
    return None


def share_monthly_cost(name, stop):
    """Keep the status line's monthly figure current until stop is set.

    Runs beside Claude's full-screen interface, so it can't print: on a
    failure the figure is missing or stays as it was.
    """
    while not stop.is_set():
        try:
            cost = monthly_cost()
            if cost and not stop.is_set():
                script = f"mkdir -p {os.path.dirname(COST_CACHE)} && cat > {COST_CACHE}"
                in_sandbox(name, script, stdin=json.dumps(cost).encode())
        except (OSError, subprocess.CalledProcessError, ValueError, KeyError):
            pass
        stop.wait(COST_INTERVAL)


def transcript_target(name, member):
    """Where a tar member goes below the host's projects/, or None to skip it.

    The sandbox wrote the archive, so nothing in it is trusted. Its project
    directories are named after host paths, like the host's own; the prefix
    keeps them out of the projects that host sessions resume. Auto-memory is
    skipped, as host sessions would load it.
    """
    parts = member.name.split("/")
    if not member.isreg() or len(parts) < 3 or parts[0] != "projects":
        return None
    if not all(TRANSCRIPT_PART.fullmatch(part) for part in parts):
        return None
    if any(part.lower() == "memory" for part in parts):
        return None
    return Path(f"-sandboxes-{name}-{parts[1]}", *parts[2:])


def sync_transcripts(name, claude_dir):
    """Copy the sandbox's session transcripts to the host.

    One-way and additive, like claude-docker-sync: nothing is deleted on
    either side, and a host file is only replaced by a newer version.
    """
    projects = claude_dir / "projects"
    script = f"cd {SANDBOX_CLAUDE_DIR} && mkdir -p projects && tar -cf - projects"
    copied = 0
    command = ["sbx", "exec", name, "sh", "-c", script]
    with subprocess.Popen(command, stdout=subprocess.PIPE) as proc:
        with tarfile.open(fileobj=proc.stdout, mode="r|") as tar:
            for member in tar:
                relative = transcript_target(name, member)
                if relative is None:
                    continue
                target = projects / relative
                if target.exists():
                    have = target.stat()
                    newer = int(member.mtime) > int(have.st_mtime)
                    # Same second, but the session wrote more since.
                    grown = int(member.mtime) == int(have.st_mtime) and member.size > have.st_size
                    if not (newer or grown):
                        continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as out:
                    try:
                        shutil.copyfileobj(tar.extractfile(member), out)
                        out.close()
                        os.utime(out.name, (member.mtime, member.mtime))
                        os.replace(out.name, target)
                    except BaseException:
                        os.unlink(out.name)
                        raise
                copied += 1
        proc.stdout.read()  # the padding after the last member
    # 1 is GNU tar's "file changed as we read it": another session is running.
    if proc.returncode not in (0, 1):
        raise Error(f"reading the transcripts of sandbox '{name}' failed")
    return copied


class Claude(Agent):
    kind = "claude"
    sync_help = "only copy transcripts and list unpushed work"

    def __init__(self):
        self.host_dir = Path(os.environ.get("CLAUDE_CONFIG_DIR") or HOME / ".claude")

    def configure(self, name):
        sync_config(name, self.host_dir)
        return []

    def command(self, args):
        return ["claude", *SESSION_ARGS, *args]

    def while_running(self, name, stop):
        share_monthly_cost(name, stop)

    def copy_back(self, name):
        return f"{sync_transcripts(name, self.host_dir)} transcript file(s)"


if __name__ == "__main__":
    sys.exit(main(Claude()))
