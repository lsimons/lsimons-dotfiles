"""What claude-sbx and opencode-sbx share: a coding agent in a local Docker Sandbox.

Each topic's bin/ script subclasses Agent and calls main(). This module
creates the sandbox and brings in the git identity, the signing key and the
host's logins; the Agent copies the agent's own config and starts it.

Local sandboxes only: nothing here ever passes sbx's --cloud.
"""

import argparse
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
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "script"))
from helpers import HOME, get_machine_config, op_read_command

# For messages: the name this was started as, such as claude-sbx.
PROG = Path(sys.argv[0]).stem
IMAGE_DIR = REPO_ROOT / "sbx" / "image"
# Shared with claude-docker's image: claude_env.sh and session_start.sh.
BUILD_CONTEXT = REPO_ROOT / "claude-docker" / "image"
# Where sbx mounts the host repository, in clone mode only.
CLONE_SOURCE = "/run/sandbox/source"
GLAB_CONFIG = "/home/agent/.config/glab-cli/config.yml"
ALLOWED_SIGNERS = "/etc/sbx-allowed-signers"
STRIP_PREFIXES = ("lsimons-", "labs-")
# Branch names that are safe to print in a command to paste.
BRANCH_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._/-]*")


class Error(Exception):
    pass


class Agent:
    """What differs between the coding agents."""

    # sbx's name for the agent, also the build stage in sbx/image/Dockerfile.
    kind = ""
    # Sets this agent's sandboxes apart from another agent's for the same
    # repository: sbx fixes the agent when it creates a sandbox.
    suffix = ""
    sync_help = "only list unpushed work"

    @property
    def template(self):
        return f"{self.kind}-sbx:local"

    @property
    def marker(self):
        """A directory in the image, which tells our sandboxes from others."""
        return f"/usr/local/share/{self.kind}-sbx"

    def configure(self, name):
        """Copy the config in and set up logins; return `sbx exec` options."""
        raise NotImplementedError

    def command(self, args):
        """The command that starts the agent without permission prompts."""
        raise NotImplementedError

    def while_running(self, name, stop):
        """Runs in a thread beside the agent, until stop is set."""

    def copy_back(self, name):
        """Copy session data to the host, and return a description of it or None."""


def sandbox_name(directory, suffix=""):
    """Derive a valid sbx sandbox name from a directory name."""
    name = Path(directory).name
    for prefix in STRIP_PREFIXES:
        if name.startswith(prefix) and len(name) > len(prefix):
            name = name[len(prefix) :]
            break
    name = re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-")[: 63 - len(suffix)].rstrip("-")
    if len(name) < 2 or name == "default":
        name = f"sbx-{name}".rstrip("-")
    return name + suffix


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


def check_ours(agent, name):
    if in_sandbox(name, f"test -d {agent.marker}", check=False).returncode != 0:
        raise Error(
            f"sandbox '{name}' exists but {PROG} did not create it; "
            f"remove it (this deletes its sessions) with: sbx rm {name}"
        )


def is_clone(name):
    return in_sandbox(name, f"test -d {CLONE_SOURCE}", check=False).returncode == 0


def ensure_sandbox(agent, name, workspaces, direct):
    """Create the sandbox, or check that the existing one is ours and fits."""
    if not sandbox_exists(name):
        sbx(
            "create", agent.kind,
            "--name", name,
            "--template", agent.template,
            "--pull", "never",
            # The shared skills store would mount over the skills that Agent.configure copies.
            "--skills", "off",
            *([] if direct else ["--clone"]),
            *workspaces,
        )  # fmt: skip
        return
    check_ours(agent, name)
    if is_clone(name) == direct:
        have, hint = ("direct", "add --direct") if not direct else ("clone", "leave out --direct")
        raise Error(
            f"sandbox '{name}' was created in {have} mode, which can't be changed; {hint} to use it, "
            f"or remove it (this deletes its sessions and unpushed work) with: sbx rm {name}"
        )
    for workspace in workspaces:
        path = workspace.removesuffix(":ro")
        if sbx("exec", name, "test", "-d", path, check=False).returncode != 0:
            raise Error(
                f"sandbox '{name}' does not mount {path} (another directory with the same name, "
                f"or a workspace added later); remove it with: sbx rm {name}"
            )


def host_command(command, needed_by):
    """command with an absolute path, as sbx runs it from a temporary directory."""
    tool, _, arguments = command.partition(" ")
    path = shutil.which(tool)
    if not path:
        raise Error(f"{needed_by} needs {tool}, which is not on PATH")
    return f"{shlex.quote(path)} {arguments}"


def allow_host(name, host):
    """Let this sandbox connect to host."""
    sbx("policy", "allow", "network", "--sandbox", name, host, capture_output=True)


def set_secrets(name):
    """Point this sandbox's sbx secrets at their host source (claude.sbxSecrets).

    sbx runs the command on the host when its proxy needs the value, so no
    token is on a command line, in this process or inside the sandbox.
    """
    secrets = get_machine_config()[0].get("claude", {}).get("sbxSecrets", {})
    if not secrets:
        return
    for service, source in secrets.items():
        if service == "gitlab":
            set_gitlab_login(name)
            continue
        if source == "gh":
            command = "gh auth token --hostname github.com"
        else:
            command = op_read_command(source)
        command = host_command(command, f"claude.sbxSecrets.{service}")
        sbx("secret", "set", service, "--sandbox", name, "--command", command, "--force")


def set_gitlab_login(name):
    """Let the sandbox use the host's glab login for each of git.gitlabHosts.

    Inside, glab and git get a placeholder for a token. sbx's proxy replaces
    it, in requests to that host only, with what glab on the host prints.
    """
    glab = shutil.which("glab")
    if not glab:
        raise Error("claude.sbxSecrets.gitlab needs glab, which is not on PATH")
    placeholders = {}
    for host in get_machine_config()[0].get("git", {}).get("gitlabHosts", []):
        request = f"protocol=https\nhost={host}\n\n"
        # Away from the repository: glab reads a config file from its .git.
        login = subprocess.run(
            [glab, "auth", "git-credential", "get"],
            input=request.encode(),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            cwd="/",
            check=False,
        )
        if login.returncode != 0:
            print(
                f"{PROG}: no GitLab login for {host}: glab on this machine has none that works "
                f"(glab auth login --hostname {host})",
                file=sys.stderr,
            )
            continue
        placeholder = "sbx-glab-" + re.sub(r"[^A-Za-z0-9]", "-", host)
        # git-credential, as it also renews an expired OAuth token.
        command = (
            f"printf %s {shlex.quote(request)} | {shlex.quote(glab)} auth git-credential get"
            " | sed -n 's/^password=//p'"
        )
        allow_host(name, host)
        sbx(
            "secret", "set-custom", "--sandbox", name, "--host", host,
            "--placeholder", placeholder, "--header", "Authorization", "--command", command,
            capture_output=True,
        )  # fmt: skip
        placeholders[host] = placeholder
    if not placeholders:
        return
    # As an OAuth login glab sends the token as a Bearer one, which GitLab
    # takes for OAuth and personal access tokens alike. JSON is valid YAML.
    config = {
        "host": next(iter(placeholders)),
        "hosts": {
            host: {"token": placeholder, "is_oauth2": "true", "git_protocol": "https"}
            for host, placeholder in placeholders.items()
        },
    }
    script = f"umask 077 && mkdir -p {os.path.dirname(GLAB_CONFIG)} && cat > {GLAB_CONFIG}"
    in_sandbox(name, script, stdin=json.dumps(config).encode())
    helpers = [
        f"git config --system {shlex.quote(f'credential.https://{host}.helper')} "
        + shlex.quote(f"!f() {{ echo username=oauth2; echo password={placeholder}; }}; f")
        for host, placeholder in placeholders.items()
    ]
    in_sandbox(name, " && ".join(helpers), user="root")


def config_tar(config_dir, items):
    """A tar of items with symlinks followed, as they can't leave the host."""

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

        for item in items:
            add(config_dir / item, item)
    return buffer.getvalue()


def copy_config(name, host_dir, sandbox_dir, items):
    """Replace the sandbox's items with the host's."""
    in_sandbox(
        name,
        f"mkdir -p {sandbox_dir} && cd {sandbox_dir} && rm -rf {' '.join(items)} && tar -xf -",
        stdin=config_tar(host_dir, items),
    )


def copy_instructions(name, host_dir, sandbox_dir, filename):
    """Write the user's own instructions, then sbx's, which explain the sandbox."""
    guide = stash_and_read(name, sandbox_dir, filename, "")
    own = host_dir / filename
    own_text = own.read_text() if own.is_file() else ""
    write_file(name, sandbox_dir, filename, "\n\n".join(t for t in (own_text, guide) if t))


def stash_and_read(name, sandbox_dir, filename, empty):
    """Read sbx's own version of a file, saved before the first overwrite."""
    script = (
        f"cd {sandbox_dir} && "
        f"{{ [ -e {filename}.sbx ] || cp {filename} {filename}.sbx 2>/dev/null "
        f"|| printf '%s' '{empty}' > {filename}.sbx; }} && cat {filename}.sbx"
    )
    return in_sandbox(name, script).stdout.decode()


def write_file(name, sandbox_dir, filename, text):
    in_sandbox(name, f"cat > {sandbox_dir}/{filename}", stdin=text.encode())


def public_keys(ssh_add):
    """The keys in the output of a finished `ssh-add -L`, without comments."""
    if ssh_add.returncode != 0:  # no agent, or one without keys
        return set()
    text = ssh_add.stdout
    lines = (text.decode() if isinstance(text, bytes) else text).splitlines()
    return {" ".join(line.split()[:2]) for line in lines if line.strip()}


def ai_signing_key():
    """The public half of this machine's ssh.aiKey, or None to not sign."""
    config = get_machine_config()[0]
    ssh = config.get("ssh", {})
    if config.get("git", {}).get("sign") is False:
        return None
    for key in ssh.get("keys", []):
        if key["name"] == ssh.get("aiKey") and key.get("public_key"):
            return " ".join(key["public_key"].split()[:2])
    return None


def limit_ssh_agent(ai_key):
    """Keep sbx from forwarding an SSH agent that offers more than the AI key.

    sbx forwards the agent its client's SSH_AUTH_SOCK names. The agent
    runs without prompts there, so it must not reach the owner's own keys.
    """
    result = subprocess.run(["ssh-add", "-L"], capture_output=True, text=True, check=False)
    if public_keys(result) - {ai_key}:
        os.environ.pop("SSH_AUTH_SOCK", None)
        print(
            f"{PROG}: not forwarding your SSH agent: it offers more than the AI signing key",
            file=sys.stderr,
        )


def signing_key(name, ai_key):
    """The key to sign with, after checking which keys the sandbox really reaches.

    limit_ssh_agent can't see sbx's ssh.agentSocketPath setting, or an agent
    forwarded by whatever started the sandbox.
    """
    reachable = public_keys(in_sandbox(name, "ssh-add -L", check=False))
    if reachable - {ai_key}:
        raise Error(
            f"sandbox '{name}' can use SSH keys other than the AI signing key. Check "
            f"`sbx settings get ssh.agentSocketPath`, then run `sbx stop {name}` and try again"
        )
    if ai_key and not reachable:
        print(
            f"{PROG}: warning: commits will be unsigned: the SSH agent doesn't offer the AI "
            "signing key (ssh.aiKey); load it with ssh-add and restart",
            file=sys.stderr,
        )
    return ai_key if reachable else None


def sync_git_config(name, key):
    """Set the git identity, and sign commits with key unless it is None."""
    settings = {"commit.gpgsign": "true" if key else "false"}
    if key:
        settings["gpg.format"] = "ssh"
        settings["user.signingkey"] = f"key::{key}"
    for option in ("user.name", "user.email"):
        result = subprocess.run(
            ["git", "config", "--global", "--get", option],
            capture_output=True,
            text=True,
            check=False,
        )
        value = result.stdout.strip()
        if value:
            settings[option] = value
    config_home = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config")
    signers = config_home / "git" / "allowed-signers"  # written by git/install.py
    text = signers.read_bytes() if signers.is_file() else b""
    if text:
        settings["gpg.ssh.allowedSignersFile"] = ALLOWED_SIGNERS
    script = f"cat > {ALLOWED_SIGNERS}"
    for option, value in settings.items():
        script += f" && git config --system {option} {shlex.quote(value)}"
    in_sandbox(name, script, user="root", stdin=text)


def host_git(root, *args):
    return subprocess.run(
        ["git", "-C", str(root), "-c", "core.fsmonitor=false", *args],
        capture_output=True,
        text=True,
        check=False,
    )


def sandbox_only_work(name, root):
    """What the sandbox's clone holds that the host repository and its remotes lack.

    Returns the number of uncommitted files and {branch: number of commits}.
    """
    script = (
        f"cd {shlex.quote(str(root))} && git status --porcelain | wc -l && "
        "git for-each-ref --format='%(objectname) %(refname:lstrip=2)' refs/heads | "
        'while read -r tip branch; do echo "$(git rev-list --count "$tip" --not --remotes) '
        '$tip $branch"; done'
    )
    uncommitted, *lines = in_sandbox(name, script).stdout.decode(errors="replace").splitlines()
    branches = {}
    for line in lines:
        count, tip, branch = line.split(" ", 2)
        # The sandbox wrote this, so check what goes into a host command.
        if int(count) == 0 or not re.fullmatch(r"[0-9a-f]{40,64}", tip):
            continue
        if host_git(root, "cat-file", "-e", tip).returncode != 0:
            branches[branch] = int(count)
    return int(uncommitted), branches


def fetch_command(name, root, branch, switch):
    """The command that brings a sandbox branch to the host, signs and pushes it.

    With switch, it also works when another branch is checked out. None for a
    branch name that isn't plain: the sandbox chose it, and the owner pastes this.
    """
    if not BRANCH_NAME.fullmatch(branch):
        return None
    remote = f"sandbox-{name}"
    steps = [f"git fetch {remote}"]
    if not Path.cwd().is_relative_to(root):
        steps.insert(0, f"cd {shlex.quote(str(root))}")
    if host_git(root, "show-ref", "--verify", f"refs/heads/{branch}").returncode != 0:
        # No upstream yet; git sign's push sets it to origin.
        steps.append(f"git switch --no-track -c {branch} {remote}/{branch}")
    else:
        if switch or host_git(root, "symbolic-ref", "--short", "HEAD").stdout.strip() != branch:
            steps.append(f"git switch {branch}")
        steps.append(f"git merge --ff-only {remote}/{branch}")
    if branch not in ("main", "master"):  # git sign refuses to rewrite these
        steps.append("git sign")
    return " && ".join(steps)


def remind_of_work(name, root):
    """Say which work would be lost with the sandbox, and how to bring it over."""
    try:
        uncommitted, branches = sandbox_only_work(name, root)
    except (OSError, ValueError, subprocess.CalledProcessError) as e:
        print(f"{PROG}: warning: could not check for unpushed work: {e}", file=sys.stderr)
        return
    if branches:
        print(f"{PROG}: unpushed commits in sandbox '{name}':")
        for branch, count in branches.items():
            print(f"  {re.sub(r'[^!-~]', '?', branch)} ({count})")
        commands = [fetch_command(name, root, b, len(branches) > 1) for b in branches]
        if any(commands):
            print("Fetch, merge, sign and push with:")
            for command in filter(None, commands):
                print(f"  {command}")
        if None in commands:
            print("Not shown for branches with unusual names; fetch and check those by hand.")
    if uncommitted:
        print(
            f"{PROG}: {uncommitted} uncommitted file(s) in sandbox '{name}'; "
            "a fetch does not get those"
        )


def build(agent):
    """Build the template with the host's docker and load it into sbx."""
    command = ["docker", "build", "-t", agent.template, "-f", str(IMAGE_DIR / "Dockerfile")]
    command += ["--target", agent.kind, "--build-arg", f"AGENT={agent.kind}"]
    command += ["--build-context", f"sbx={IMAGE_DIR}", str(BUILD_CONTEXT)]
    subprocess.run(command, check=True)
    with tempfile.TemporaryDirectory() as tmp:
        archive = str(Path(tmp) / "template.tar")
        subprocess.run(["docker", "image", "save", "-o", archive, agent.template], check=True)
        sbx("template", "load", archive)


def parse_args(agent, argv):
    agent_args = []
    if "--" in argv:
        split = argv.index("--")
        argv, agent_args = argv[:split], argv[split + 1 :]
    parser = argparse.ArgumentParser(
        prog=PROG,
        usage=f"{PROG} [--direct] [DIR [EXTRA_DIR[:ro] ...]] [-- {agent.kind} args]",
        description=f"Run {agent.kind} in a local Docker Sandbox for this repository.",
        allow_abbrev=False,
    )
    parser.add_argument("dirs", nargs="*", help="workspace (default: .), then extra ones")
    parser.add_argument(
        "--direct",
        action="store_true",
        help="mount the directory read-write instead of working on a clone",
    )
    parser.add_argument("--build", action="store_true", help="(re)build the template and exit")
    parser.add_argument("--sync", action="store_true", help=agent.sync_help)
    return parser.parse_args(argv), agent_args


def run(agent, argv):
    args, agent_args = parse_args(agent, argv)
    if args.build:
        build(agent)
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

    name = sandbox_name(root, agent.suffix)
    ai_key = ai_signing_key()
    limit_ssh_agent(ai_key)  # before any sbx command, as each may forward it
    if args.sync:
        if not sandbox_exists(name):
            raise Error(f"no sandbox named '{name}'")
        check_ours(agent, name)
        copied = agent.copy_back(name)
        if copied:
            print(f"{PROG}: copied {copied}")
        if is_clone(name):
            remind_of_work(name, root)
        return 0
    if not args.direct and not (root / ".git").is_dir():
        raise Error(
            f"{root} is not a Git repository's main checkout, so it can't be cloned; "
            "use --direct to mount it read-write"
        )
    ensure_sandbox(agent, name, workspaces, args.direct)
    key = signing_key(name, ai_key)
    set_secrets(name)
    options = agent.configure(name)
    sync_git_config(name, key)
    # A clone's branch can lack a directory the host has.
    if in_sandbox(name, f"test -d {shlex.quote(str(directory))}", check=False).returncode != 0:
        print(f"{PROG}: no {directory} in the sandbox; starting in {root}")
        directory = root

    tty = ["-t"] if sys.stdin.isatty() and sys.stdout.isatty() else []
    env = [a for key in ("TERM", "COLORTERM") if key in os.environ for a in ("-e", key)]
    command = ["exec", "-i", *tty, *env, *options, "-w", str(directory), name]
    command += agent.command(agent_args)
    stop = threading.Event()
    # A daemon, so that it never holds up the exit.
    threading.Thread(target=agent.while_running, args=(name, stop), daemon=True).start()
    returncode = sbx(*command, check=False).returncode
    stop.set()
    try:
        agent.copy_back(name)
    except (Error, OSError, tarfile.TarError) as e:
        print(f"{PROG}: warning: transcripts not copied to the host: {e}", file=sys.stderr)
    if not args.direct:
        remind_of_work(name, root)
    return returncode


def main(agent):
    try:
        return run(agent, sys.argv[1:])
    except Error as e:
        print(f"{PROG}: {e}", file=sys.stderr)
    except tarfile.TarError as e:
        print(f"{PROG}: unreadable transcript archive: {e}", file=sys.stderr)
    except FileNotFoundError as e:
        print(f"{PROG}: command not found: {e.filename}", file=sys.stderr)
    except subprocess.CalledProcessError as e:
        stderr = e.stderr.decode() if isinstance(e.stderr, bytes) else e.stderr
        print(f"{PROG}: {' '.join(e.cmd[:3])} failed\n{stderr or ''}", file=sys.stderr)
    return 1
