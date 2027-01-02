#!/usr/bin/env python3
"""claude-sbx: run Claude Code in a local Docker Sandbox (sbx) for this repo.

    claude-sbx [--yolo] [DIR [EXTRA_DIR[:ro] ...]] [-- claude args]
    claude-sbx --build

The sandbox is named after the repository (or directory) and created on
first use from the claude-sbx:local template; later runs reuse it. The repo
is mounted read-write at its host path ("direct mode"). Each start copies
your Claude config and git identity into the sandbox, as claude-docker does.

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


def ensure_sandbox(name, workspaces):
    """Create the sandbox, or check that the existing one is ours and fits."""
    names = sbx("ls", "-q", capture_output=True, text=True).stdout.split()
    if name not in names:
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
    if in_sandbox(name, f"test -d {MARKER}", check=False).returncode != 0:
        raise Error(
            f"sandbox '{name}' exists but claude-sbx did not create it; "
            f"remove it (this deletes its sessions) with: sbx rm {name}"
        )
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


def merge_settings(sandbox, ours):
    """Ours wins, but sbx's own hooks, env and other keys (auth helper) stay."""
    merged = {**sandbox, **ours}
    merged["env"] = {**sandbox.get("env", {}), **ours.get("env", {})}
    hooks = {**sandbox.get("hooks", {})}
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
        usage="claude-sbx [--yolo] [DIR [EXTRA_DIR[:ro] ...]] [-- claude args]",
        description="Run Claude Code in a local Docker Sandbox for this repository.",
        allow_abbrev=False,
    )
    parser.add_argument("dirs", nargs="*", help="workspace (default: .), then extra ones")
    parser.add_argument("--yolo", action="store_true", help="skip all permission prompts")
    parser.add_argument("--build", action="store_true", help="(re)build the template and exit")
    args = parser.parse_args(argv)
    if args.yolo:
        claude_args.insert(0, "--dangerously-skip-permissions")
    return args, claude_args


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
    ensure_sandbox(name, workspaces)
    set_secrets(name)
    sync_config(name, Path(os.environ.get("CLAUDE_CONFIG_DIR") or HOME / ".claude"))
    sync_git_identity(name)

    tty = ["-t"] if sys.stdin.isatty() and sys.stdout.isatty() else []
    env = [a for key in ("TERM", "COLORTERM") if key in os.environ for a in ("-e", key)]
    command = ["exec", "-i", *tty, *env, "-w", str(directory), name, "claude", *claude_args]
    return sbx(*command, check=False).returncode


def main():
    try:
        return run(sys.argv[1:])
    except Error as e:
        print(f"claude-sbx: {e}", file=sys.stderr)
    except FileNotFoundError as e:
        print(f"claude-sbx: command not found: {e.filename}", file=sys.stderr)
    except subprocess.CalledProcessError as e:
        stderr = e.stderr.decode() if isinstance(e.stderr, bytes) else e.stderr
        print(f"claude-sbx: {' '.join(e.cmd[:3])} failed\n{stderr or ''}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
