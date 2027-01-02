#!/usr/bin/env python3
"""claude-sbx: run Claude Code in a local Docker Sandbox (sbx) for this repo.

    claude-sbx [DIR [EXTRA_DIR[:ro] ...]] [-- claude args]
    claude-sbx --build
    claude-sbx --sync [DIR]

The sandbox is named after the repository (or directory) and created on
first use from the claude-sbx:local template; later runs reuse it. The repo
is mounted read-write at its host path ("direct mode"). Each start copies
your Claude config and git identity into the sandbox, as claude-docker does.
When Claude exits, its transcripts are copied to the host; --sync does only that.

Claude skips permission prompts and its own Bash sandbox: the sbx sandbox
replaces both. Deny and ask rules still apply.

Local sandboxes only: nothing here ever passes sbx's --cloud.

~/.local/bin/claude-sbx links here; see claude-sbx/install.py.
"""

import argparse
import importlib.util
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "script"))
from helpers import HOME, get_machine_config, op_read_command

TEMPLATE = "claude-sbx:local"
IMAGE_DIR = REPO_ROOT / "claude-sbx" / "image"
# Shared with claude-docker's image: claude_env.sh and session_start.sh.
BUILD_CONTEXT = REPO_ROOT / "claude-docker" / "image"
MARKER = "/usr/local/share/claude-sbx"
SANDBOX_CLAUDE_DIR = "/home/agent/.claude"
STRIP_PREFIXES = ("lsimons-", "labs-")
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


class Error(Exception):
    pass


def sandbox_name(directory):
    """Derive a valid sbx sandbox name from a directory name."""
    name = Path(directory).name
    for prefix in STRIP_PREFIXES:
        if name.startswith(prefix) and len(name) > len(prefix):
            name = name[len(prefix) :]
            break
    name = re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-")[:63].rstrip("-")
    if len(name) < 2 or name == "default":
        name = f"sbx-{name}".rstrip("-")
    return name


def repo_root(directory):
    """The git checkout holding directory, or directory itself."""
    result = subprocess.run(
        ["git", "-C", str(directory), "-c", "core.fsmonitor=false", "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        check=False,
    )
    return Path(result.stdout.strip()) if result.returncode == 0 else Path(directory)


def sbx(*args, **kwargs):
    check = kwargs.pop("check", True)
    return subprocess.run(["sbx", *args], check=check, **kwargs)


def in_sandbox(name, script, *, user=None, stdin=None, check=True):
    args = ["exec"]
    if stdin is not None:
        args.append("-i")
    if user:
        args += ["-u", user]
    return sbx(*args, name, "sh", "-c", script, input=stdin, capture_output=True, check=check)


def sandbox_exists(name):
    return name in sbx("ls", "-q", capture_output=True, text=True).stdout.split()


def check_ours(name):
    if in_sandbox(name, f"test -d {MARKER}", check=False).returncode != 0:
        raise Error(
            f"sandbox '{name}' exists but claude-sbx did not create it; "
            f"remove it (this deletes its sessions) with: sbx rm {name}"
        )


def ensure_sandbox(name, workspaces):
    """Create the sandbox, or check that the existing one is ours and fits."""
    if not sandbox_exists(name):
        sbx(
            "create", "claude",
            "--name", name,
            "--template", TEMPLATE,
            "--pull", "never",
            # The shared skills store would mount over the skills copied below.
            "--skills", "off",
            *workspaces,
        )  # fmt: skip
        return
    check_ours(name)
    for workspace in workspaces:
        path = workspace.removesuffix(":ro")
        if sbx("exec", name, "test", "-d", path, check=False).returncode != 0:
            raise Error(
                f"sandbox '{name}' does not mount {path} (another directory with the same name, "
                f"or a workspace added later); remove it with: sbx rm {name}"
            )


def set_secrets(name):
    """Point this sandbox's sbx secrets at their host source (claude.sbxSecrets).

    sbx runs the command on the host when its proxy needs the value, so no
    token is on a command line, in this process or inside the sandbox.
    """
    secrets = get_machine_config()[0].get("claude", {}).get("sbxSecrets", {})
    if not secrets:
        return
    for service, source in secrets.items():
        if source == "gh":
            command = "gh auth token --hostname github.com"
        else:
            command = op_read_command(source)
        # Absolute, because sbx runs the command from a temporary directory.
        tool, _, arguments = command.partition(" ")
        path = shutil.which(tool)
        if not path:
            raise Error(f"claude.sbxSecrets.{service} needs {tool}, which is not on PATH")
        command = f"{shlex.quote(path)} {arguments}"
        sbx("secret", "set", service, "--sandbox", name, "--command", command, "--force")


def config_tar(claude_dir):
    """A tar of CONFIG_ITEMS with symlinks followed, as they can't leave the host."""

    def keep(info):
        info.uid = info.gid = 1000
        info.uname = info.gname = "agent"
        return info

    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", dereference=True) as tar:

        def add(path, arcname):
            if not path.exists():  # also a dangling symlink
                return
            if path.is_dir():
                tar.add(path, arcname, recursive=False, filter=keep)
                for child in sorted(path.iterdir()):
                    add(child, f"{arcname}/{child.name}")
            else:
                tar.add(path, arcname, filter=keep)

        for item in CONFIG_ITEMS:
            add(claude_dir / item, item)
    return buffer.getvalue()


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


def stash_and_read(name, filename, empty):
    """Read sbx's own version of a file, saved before the first overwrite."""
    script = (
        f"cd {SANDBOX_CLAUDE_DIR} && "
        f"{{ [ -e {filename}.sbx ] || cp {filename} {filename}.sbx 2>/dev/null "
        f"|| printf '%s' '{empty}' > {filename}.sbx; }} && cat {filename}.sbx"
    )
    return in_sandbox(name, script).stdout.decode()


def write_file(name, filename, text):
    in_sandbox(name, f"cat > {SANDBOX_CLAUDE_DIR}/{filename}", stdin=text.encode())


def sync_config(name, claude_dir):
    in_sandbox(
        name,
        f"mkdir -p {SANDBOX_CLAUDE_DIR} && cd {SANDBOX_CLAUDE_DIR} && "
        f"rm -rf {' '.join(CONFIG_ITEMS)} && tar -xf -",
        stdin=config_tar(claude_dir),
    )
    # sbx's CLAUDE.md explains the sandbox; keep it, after the user's own.
    guide = stash_and_read(name, "CLAUDE.md", "")
    own = claude_dir / "CLAUDE.md"
    own_text = own.read_text() if own.is_file() else ""
    write_file(name, "CLAUDE.md", "\n\n".join(t for t in (own_text, guide) if t))
    sandbox_settings = json.loads(stash_and_read(name, "settings.json", "{}"))
    merged = merge_settings(sandbox_settings, host_settings())
    write_file(name, "settings.json", json.dumps(merged, indent=2) + "\n")


def sync_git_identity(name):
    for key in ("user.name", "user.email"):
        result = subprocess.run(
            ["git", "config", "--global", "--get", key],
            capture_output=True,
            text=True,
            check=False,
        )
        value = result.stdout.strip()
        if value:
            sbx("exec", "-u", "root", name, "git", "config", "--system", key, value)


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


def build():
    """Build the template with the host's docker and load it into sbx."""
    command = ["docker", "build", "-t", TEMPLATE, "-f", str(IMAGE_DIR / "Dockerfile")]
    command += ["--build-context", f"sbx={IMAGE_DIR}", str(BUILD_CONTEXT)]
    subprocess.run(command, check=True)
    with tempfile.TemporaryDirectory() as tmp:
        archive = str(Path(tmp) / "claude-sbx.tar")
        subprocess.run(["docker", "image", "save", "-o", archive, TEMPLATE], check=True)
        sbx("template", "load", archive)


def parse_args(argv):
    claude_args = []
    if "--" in argv:
        split = argv.index("--")
        argv, claude_args = argv[:split], argv[split + 1 :]
    parser = argparse.ArgumentParser(
        prog="claude-sbx",
        usage="claude-sbx [DIR [EXTRA_DIR[:ro] ...]] [-- claude args]",
        description="Run Claude Code in a local Docker Sandbox for this repository.",
        allow_abbrev=False,
    )
    parser.add_argument("dirs", nargs="*", help="workspace (default: .), then extra ones")
    parser.add_argument("--build", action="store_true", help="(re)build the template and exit")
    parser.add_argument("--sync", action="store_true", help="only copy transcripts to the host")
    return parser.parse_args(argv), claude_args


def run(argv):
    args, claude_args = parse_args(argv)
    if args.build:
        build()
        return 0

    first, *extra = args.dirs or ["."]
    if first.endswith(":ro"):
        raise Error("the first directory is the working one and can't be read-only")
    directory = Path(first).resolve()
    if not directory.is_dir():
        raise Error(f"not a directory: {first}")
    root = repo_root(directory).resolve()
    if HOME.resolve().is_relative_to(root):
        raise Error(f"refusing to mount {root}: it holds your whole home directory")
    workspaces = [str(root)]
    for item in extra:
        path = item.removesuffix(":ro")
        workspaces.append(str(Path(path).resolve()) + item[len(path) :])

    name = sandbox_name(root)
    claude_dir = Path(os.environ.get("CLAUDE_CONFIG_DIR") or HOME / ".claude")
    if args.sync:
        if not sandbox_exists(name):
            raise Error(f"no sandbox named '{name}'")
        check_ours(name)
        print(f"claude-sbx: copied {sync_transcripts(name, claude_dir)} transcript file(s)")
        return 0
    ensure_sandbox(name, workspaces)
    set_secrets(name)
    sync_config(name, claude_dir)
    sync_git_identity(name)

    tty = ["-t"] if sys.stdin.isatty() and sys.stdout.isatty() else []
    env = [a for key in ("TERM", "COLORTERM") if key in os.environ for a in ("-e", key)]
    command = ["exec", "-i", *tty, *env, "-w", str(directory), name]
    command += ["claude", *SESSION_ARGS, *claude_args]
    stop = threading.Event()
    # In the background, as ccusage can take seconds; a daemon, so that it
    # never holds up the exit.
    threading.Thread(target=share_monthly_cost, args=(name, stop), daemon=True).start()
    returncode = sbx(*command, check=False).returncode
    stop.set()
    try:
        sync_transcripts(name, claude_dir)
    except (Error, OSError, tarfile.TarError) as e:
        print(f"claude-sbx: warning: transcripts not copied to the host: {e}", file=sys.stderr)
    return returncode


def main():
    try:
        return run(sys.argv[1:])
    except Error as e:
        print(f"claude-sbx: {e}", file=sys.stderr)
    except tarfile.TarError as e:
        print(f"claude-sbx: unreadable transcript archive: {e}", file=sys.stderr)
    except FileNotFoundError as e:
        print(f"claude-sbx: command not found: {e.filename}", file=sys.stderr)
    except subprocess.CalledProcessError as e:
        stderr = e.stderr.decode() if isinstance(e.stderr, bytes) else e.stderr
        print(f"claude-sbx: {' '.join(e.cmd[:3])} failed\n{stderr or ''}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
