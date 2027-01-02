"""Tests for the claude-sbx wrapper and its opt-in installer.

The costly mistakes are reusing a sandbox that belongs to another directory,
dropping sbx's own settings (its auth helper and hooks), copying nothing
because the host config is symlinked, sandbox-written files reaching the
host's own Claude projects, mounting the repository writable unasked, giving
the sandbox the owner's own SSH keys, and ever reaching Docker's cloud.
"""

import importlib.util
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "script"))

import check


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


wrapper = load_module("dotfiles_claude_sbx", REPO_ROOT / "claude-sbx" / "bin" / "claude-sbx.py")
installer = load_module("dotfiles_claude_sbx_install", REPO_ROOT / "claude-sbx" / "install.py")


def completed(returncode=0, stdout=""):
    return subprocess.CompletedProcess([], returncode, stdout=stdout)


class NameTests(unittest.TestCase):
    def test_strips_known_prefixes_and_sanitises(self):
        cases = {
            "/src/lsimons-dotfiles": "dotfiles",
            "/src/labs-thing_v2.x": "thing-v2-x",
            "/src/other": "other",
            "/src/lsimons-": "lsimons",
            "/src/a": "sbx-a",
            "/src/default": "sbx-default",
        }
        for path, expected in cases.items():
            self.assertEqual(wrapper.sandbox_name(path), expected, path)


class EnsureSandboxTests(unittest.TestCase):
    def test_creates_a_local_sandbox_from_the_template(self):
        with mock.patch.object(wrapper, "sbx", return_value=completed(stdout="")) as sbx:
            wrapper.ensure_sandbox("x", ["/src/x"], direct=True)
            self.assertNotIn("--clone", sbx.call_args_list[-1].args)
            wrapper.ensure_sandbox("x", ["/src/x"], direct=False)
        create = sbx.call_args_list[-1].args
        self.assertIn("--clone", create)
        self.assertEqual(create[:2], ("create", "claude"))
        self.assertIn(wrapper.TEMPLATE, create)
        self.assertNotIn("--cloud", create)

    def test_refuses_a_sandbox_it_did_not_create(self):
        results = [completed(stdout="x\n"), completed(1)]
        with mock.patch.object(wrapper, "sbx", side_effect=results), self.assertRaisesRegex(
            wrapper.Error, "did not create"
        ):
            wrapper.ensure_sandbox("x", ["/src/x"], direct=False)

    def test_refuses_a_sandbox_in_the_other_mode(self):
        for clone, direct, message in ((0, True, "in clone mode"), (1, False, "in direct mode")):
            results = [completed(stdout="x\n"), completed(), completed(clone)]
            with mock.patch.object(wrapper, "sbx", side_effect=results), self.assertRaisesRegex(
                wrapper.Error, message
            ):
                wrapper.ensure_sandbox("x", ["/src/x"], direct)

    def test_clone_mode_needs_a_main_checkout(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            wrapper, "limit_ssh_agent"
        ), mock.patch.object(wrapper, "ai_signing_key"), mock.patch.object(wrapper, "sbx") as sbx:
            with self.assertRaisesRegex(wrapper.Error, "use --direct"):
                wrapper.run([tmp])
            (Path(tmp) / ".git").write_text("gitdir: /elsewhere")  # a linked worktree
            with self.assertRaisesRegex(wrapper.Error, "use --direct"):
                wrapper.run([tmp])
        sbx.assert_not_called()

    def test_refuses_a_sandbox_of_another_directory(self):
        results = [completed(stdout="x\n"), completed(), completed(0), completed(1)]
        with mock.patch.object(wrapper, "sbx", side_effect=results), self.assertRaisesRegex(
            wrapper.Error, "does not mount /src/x"
        ):
            wrapper.ensure_sandbox("x", ["/src/x"], direct=False)


class SigningTests(unittest.TestCase):
    AI = "ssh-ed25519 AAAAai"
    OWN = "ssh-ed25519 AAAAown"

    def limited(self, returncode, stdout):
        """Whether limit_ssh_agent keeps the agent from sbx."""
        with mock.patch.dict(os.environ, {"SSH_AUTH_SOCK": "/agent"}), mock.patch.object(
            wrapper.subprocess, "run", return_value=completed(returncode, stdout)
        ), mock.patch("sys.stderr"):
            wrapper.limit_ssh_agent(self.AI)
            return "SSH_AUTH_SOCK" not in os.environ

    def test_forwards_only_an_agent_with_just_the_ai_key(self):
        self.assertFalse(self.limited(0, f"{self.AI} comment\n"))
        self.assertFalse(self.limited(1, "The agent has no identities.\n"))
        self.assertTrue(self.limited(0, f"{self.AI} comment\n{self.OWN} me\n"))
        self.assertTrue(self.limited(0, f"{self.OWN} me\n"))

    def test_checks_what_the_sandbox_reaches(self):
        def key(ai_key, returncode, text):
            result = completed(returncode, text.encode())
            with mock.patch.object(wrapper, "in_sandbox", return_value=result), mock.patch(
                "sys.stderr"
            ):
                return wrapper.signing_key("x", ai_key)

        self.assertEqual(key(self.AI, 0, f"{self.AI} c\n"), self.AI)
        self.assertIsNone(key(self.AI, 2, ""))
        self.assertIsNone(key(None, 1, "The agent has no identities.\n"))
        with self.assertRaisesRegex(wrapper.Error, "other than the AI signing key"):
            key(self.AI, 0, f"{self.AI} c\n{self.OWN} me\n")
        with self.assertRaisesRegex(wrapper.Error, "other than the AI signing key"):
            key(None, 0, f"{self.OWN} me\n")

    def test_finds_the_machines_ai_key(self):
        keys = [
            {"name": "me", "public_key": self.OWN},
            {"name": "ai", "public_key": f"{self.AI} comment"},
        ]
        config = {"ssh": {"aiKey": "ai", "keys": keys}}
        for extra, expected in (({}, self.AI), ({"git": {"sign": False}}, None)):
            with mock.patch.object(
                wrapper, "get_machine_config", return_value=({**config, **extra}, "host")
            ):
                self.assertEqual(wrapper.ai_signing_key(), expected)

    def test_git_config_turns_signing_on_and_off(self):
        for key, expected in ((self.AI, "true"), (None, "false")):
            with mock.patch.object(wrapper, "in_sandbox") as in_sandbox:
                wrapper.sync_git_config("x", key)
            script = in_sandbox.call_args.args[1]
            self.assertIn(f"commit.gpgsign {expected}", script)
            self.assertEqual(f"user.signingkey 'key::{self.AI}'" in script, key is not None)


def git(directory, *args):
    identity = ["-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    result = subprocess.run(
        ["git", "-C", str(directory), *identity, *args], capture_output=True, text=True, check=True
    )
    return result.stdout.strip()


class UnpushedWorkTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.host, self.clone = Path(tmp.name) / "host", Path(tmp.name) / "clone"
        git(tmp.name, "init", "-q", "-b", "main", str(self.host))
        git(self.host, "commit", "-q", "--allow-empty", "-m", "one")
        git(tmp.name, "clone", "-q", str(self.host), str(self.clone))

    def remind(self):
        def in_sandbox(_name, script, **_kwargs):
            # In the sandbox the clone is at the host repository's path.
            script = script.replace(str(self.host), str(self.clone))
            return subprocess.run(["sh", "-c", script], capture_output=True, check=True)

        with mock.patch.object(wrapper, "in_sandbox", side_effect=in_sandbox), mock.patch(
            "sys.stdout", new_callable=io.StringIO
        ) as stdout:
            wrapper.remind_of_work("x", self.host)
        return stdout.getvalue()

    def test_reminds_until_the_commits_are_fetched(self):
        self.assertEqual(self.remind(), "")
        git(self.clone, "checkout", "-q", "-b", "feat/y")
        git(self.clone, "commit", "-q", "--allow-empty", "-m", "two")
        output = self.remind()
        self.assertIn("  feat/y (1)\n", output)
        self.assertNotIn("main", output)
        git(self.host, "fetch", "-q", str(self.clone), "feat/y")
        self.assertEqual(self.remind(), "")

    def commands(self):
        return [line.strip() for line in self.remind().splitlines() if "git fetch" in line]

    def commit(self, branch, *switch):
        git(self.clone, "checkout", "-q", *switch, branch)
        git(self.clone, "commit", "-q", "--allow-empty", "-m", branch)

    def test_the_command_fits_the_hosts_branch_and_works(self):
        git(self.host, "remote", "add", "sandbox-x", str(self.clone))
        git(self.host, "checkout", "-q", "-b", "feat/y")
        cd = f"cd {self.host} && "
        self.commit("feat/y", "-b")
        merge = "git merge --ff-only sandbox-x/feat/y && git sign"
        self.assertEqual(self.commands(), [f"{cd}git fetch sandbox-x && {merge}"])
        with mock.patch.object(wrapper.Path, "cwd", return_value=self.host):
            self.assertEqual(self.commands(), [f"git fetch sandbox-x && {merge}"])
        git(self.host, "checkout", "-q", "main")
        switch = f"{cd}git fetch sandbox-x && git switch feat/y && {merge}"
        self.assertEqual(self.commands(), [switch])
        self.run_without_sign(switch)
        self.assertEqual(self.commands(), [])
        # On feat/y now. Two branches: each command says where it belongs.
        self.commit("feat/y")
        self.commit("new", "-b")
        create = f"{cd}git fetch sandbox-x && git switch --no-track -c new sandbox-x/new && git sign"
        self.assertEqual(self.commands(), [switch, create])
        self.run_without_sign(create)
        self.assertEqual(git(self.host, "rev-parse", "new"), git(self.clone, "rev-parse", "new"))

    def run_without_sign(self, command):
        command = command.removesuffix(" && git sign")
        subprocess.run(["sh", "-c", command], capture_output=True, check=True)

    def test_main_is_not_signed(self):
        self.commit("main")
        (command,) = self.commands()
        self.assertTrue(command.endswith("git merge --ff-only sandbox-x/main"), command)

    def test_no_command_for_a_branch_name_the_shell_would_run(self):
        self.commit("x;touch${IFS}y", "-b")
        self.assertEqual(self.commands(), [])
        self.assertIn("by hand", self.remind())
        self.assertIsNone(wrapper.fetch_command("x", self.host, "--upload-pack=y", False))

    def test_mentions_uncommitted_files(self):
        (self.clone / "new").write_text("x")
        output = self.remind()
        self.assertIn("1 uncommitted file(s)", output)
        self.assertNotIn("fetch sandbox-x", output)

    def test_a_failed_check_only_warns(self):
        error = subprocess.CalledProcessError(1, ["sbx"])
        with mock.patch.object(wrapper, "in_sandbox", side_effect=error), mock.patch(
            "sys.stderr", new_callable=io.StringIO
        ) as stderr:
            wrapper.remind_of_work("x", self.host)
        self.assertIn("could not check", stderr.getvalue())


class GitSignTests(unittest.TestCase):
    """git sign accepts the remote sbx adds for a clone, and nothing like it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name) / "repo"
        git(tmp.name, "init", "-q", "-b", "main", str(self.repo))
        self.sbx = Path(tmp.name) / "bin" / "sbx"
        self.sbx.parent.mkdir()
        self.sbx.write_text("#!/bin/sh\n")
        self.sbx.chmod(0o755)
        self.good = (
            "env -u DOCKER_SANDBOXES_APP_NAME DOCKER_SANDBOXES_API='/Users/me/Library/"
            f"Application Support/sandboxd.sock' '{self.sbx}' upload-pack 'app'"
        )

    def sign(self, value, remote="sandbox-app"):
        git(self.repo, "config", f"remote.{remote}.uploadpack", value)
        path = f"{self.sbx.parent}{os.pathsep}{os.environ['PATH']}"
        result = subprocess.run(
            ["bash", str(REPO_ROOT / "claude-docker" / "bin" / "git-sign.sh")],
            cwd=self.repo,
            env={**os.environ, "PATH": path},
            capture_output=True,
            text=True,
            check=False,
        )
        git(self.repo, "config", "--unset-all", f"remote.{remote}.uploadpack")
        self.assertEqual(result.returncode, 1)
        return result.stderr

    def test_accepts_sbx_remote(self):
        # Past the config check, it stops at the branch name.
        self.assertIn("refusing to rewrite main", self.sign(self.good))

    def test_refuses_anything_else(self):
        bad = {
            "other command": "touch /tmp/x",
            "other program": self.good.replace(str(self.sbx), "/tmp/sbx"),
            "other sandbox": self.good.replace("'app'", "'other'"),
            "extra command": self.good + "; touch /tmp/x",
            "extra line": self.good + "\ntouch /tmp/x",
            "quote in socket": self.good.replace("Library", "'; touch /tmp/x; '"),
        }
        for label, value in bad.items():
            self.assertIn("sets keys that could run code", self.sign(value), label)
        self.assertIn("sets keys that could run code", self.sign(self.good, "origin"))


class SecretTests(unittest.TestCase):
    def test_passes_the_reference_not_the_value(self):
        config = {"claude": {"sbxSecrets": {"github": {"ref": "op://V/i/f", "account": "work"}}}}
        with mock.patch.object(
            wrapper, "get_machine_config", return_value=(config, "host")
        ), mock.patch.object(wrapper.shutil, "which", return_value="/bin/op"), mock.patch.object(
            wrapper, "sbx"
        ) as sbx:
            wrapper.set_secrets("x")
        sbx.assert_called_once_with(
            "secret", "set", "github", "--sandbox", "x",
            "--command", "/bin/op read --account work op://V/i/f", "--force",
        )  # fmt: skip

    def test_gh_uses_the_host_login(self):
        config = {"claude": {"sbxSecrets": {"github": "gh"}}}
        with mock.patch.object(
            wrapper, "get_machine_config", return_value=(config, "host")
        ), mock.patch.object(wrapper.shutil, "which", return_value="/bin/gh"), mock.patch.object(
            wrapper, "sbx"
        ) as sbx:
            wrapper.set_secrets("x")
        sbx.assert_called_once_with(
            "secret", "set", "github", "--sandbox", "x",
            "--command", "/bin/gh auth token --hostname github.com", "--force",
        )  # fmt: skip
        self.assertEqual(check.validate_machine_data(config, "m"), [])
        self.assertIn(
            "m:$.claude.sbxSecrets.openai: must be an op:// reference",
            check.validate_machine_data({"claude": {"sbxSecrets": {"openai": "gh"}}}, "m"),
        )

    def gitlab(self):
        """Set up a GitLab login; return the sbx and in_sandbox calls."""
        config = {
            "git": {"gitlabHosts": ["gitlab.example.internal"]},
            "claude": {"sbxSecrets": {"gitlab": "glab"}},
        }
        self.assertEqual(check.validate_machine_data(config, "m"), [])
        with mock.patch.object(
            wrapper, "get_machine_config", return_value=(config, "host")
        ), mock.patch.object(wrapper.shutil, "which", return_value=self.glab), mock.patch.object(
            wrapper, "sbx"
        ) as sbx, mock.patch.object(wrapper, "in_sandbox") as inside, mock.patch.object(
            wrapper.sys, "stderr", new_callable=io.StringIO
        ) as self.stderr:
            wrapper.set_secrets("x")
        return sbx.call_args_list, inside.call_args_list

    def fake_glab(self, script):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.glab = f"{tmp.name}/glab"
        Path(self.glab).write_text(f"#!/bin/sh\n{script}\n")
        os.chmod(self.glab, 0o755)

    def test_gitlab_uses_the_host_login_through_a_placeholder(self):
        self.fake_glab(
            "grep -qx host=gitlab.example.internal || exit 1; "
            "for key in username password; do echo $key=host-$key; done"
        )
        calls, inside = self.gitlab()
        allow, secret = [call.args for call in calls]
        self.assertEqual(
            allow, ("policy", "allow", "network", "--sandbox", "x", "gitlab.example.internal")
        )
        options = dict(zip(secret[2::2], secret[3::2], strict=True))
        self.assertEqual(options["--sandbox"], "x")
        self.assertEqual(options["--host"], "gitlab.example.internal")
        # sbx runs the command in the host's shell and sends what it prints.
        printed = subprocess.run(
            options["--command"], shell=True, capture_output=True, text=True, check=True
        )
        self.assertEqual(printed.stdout, "host-password\n")
        self.assertNotIn("host-password", str(calls) + str(inside))

        placeholder = options["--placeholder"]
        written, helpers = inside
        login = json.loads(written.kwargs["stdin"])["hosts"]["gitlab.example.internal"]
        self.assertEqual(login["token"], placeholder)
        # Run the real git against the credential helper this configures.
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "GIT_CONFIG_SYSTEM": f"{tmp}/config", "GIT_CONFIG_GLOBAL": "/dev/null"}
            subprocess.run(["sh", "-c", helpers.args[1]], env=env, check=True)
            filled = subprocess.run(
                ["git", "credential", "fill"],
                input="protocol=https\nhost=gitlab.example.internal\n\n",
                cwd=tmp,
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
        self.assertIn(f"password={placeholder}\n", filled.stdout)

    def test_gitlab_host_without_a_login_is_skipped(self):
        self.fake_glab("exit 1")
        self.assertEqual(self.gitlab(), ([], []))
        self.assertIn("no GitLab login for gitlab.example.internal", self.stderr.getvalue())

    def test_schema_rejects_a_literal_value(self):
        errors = check.validate_machine_data({"claude": {"sbxSecrets": {"gitlab": "glpat-x"}}}, "m")
        self.assertIn('m:$.claude.sbxSecrets.gitlab: must be "glab"', errors)
        errors = check.validate_machine_data(
            {"claude": {"sbxSecrets": {"github": "ghp_literal"}}}, "m"
        )
        self.assertIn("m:$.claude.sbxSecrets.github: must be an op:// reference", errors)


class ConfigTests(unittest.TestCase):
    def test_tar_follows_symlinks_and_skips_dangling_ones(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "shared" / "skill").mkdir(parents=True)
            (root / "shared" / "skill" / "SKILL.md").write_text("hi")
            (root / "claude" / "skills").mkdir(parents=True)
            (root / "claude" / "skills" / "linked").symlink_to(root / "shared" / "skill")
            (root / "claude" / "skills" / "gone").symlink_to(root / "nowhere")
            (root / "claude" / "history.jsonl").write_text("private")
            data = wrapper.config_tar(root / "claude")
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            self.assertEqual(
                tar.getnames(), ["skills", "skills/linked", "skills/linked/SKILL.md"]
            )
            self.assertFalse(any(m.issym() for m in tar.getmembers()))

    def test_merge_keeps_sbx_auth_and_hooks(self):
        sbx_hook = {"matcher": "m", "hooks": [{"command": "/no/such/hook claude", "timeout": 1}]}
        sandbox = {
            "apiKeyHelper": "echo proxy-managed",
            "permissions": {"defaultMode": "bypassPermissions"},
            "hooks": {"Stop": [sbx_hook], "SessionStart": [sbx_hook]},
        }
        ours = {"permissions": {"defaultMode": "auto"}, "hooks": {"SessionStart": ["ours"]}}
        merged = wrapper.merge_settings(sandbox, ours)
        self.assertEqual(merged["apiKeyHelper"], "echo proxy-managed")
        self.assertEqual(merged["permissions"], {"defaultMode": "auto"})
        command = "if [ -x /no/such/hook ]; then /no/such/hook claude; fi"
        guarded = {"matcher": "m", "hooks": [{"command": command, "timeout": 1}]}
        self.assertEqual(merged["hooks"], {"Stop": [guarded], "SessionStart": [guarded, "ours"]})
        self.assertEqual(subprocess.run(["sh", "-c", command], check=False).returncode, 0)


class TranscriptTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.sandbox, self.host = Path(tmp.name) / "sandbox", Path(tmp.name) / "host"
        self.sandbox.mkdir()
        # An sbx that runs the command here, so the real tar pipeline is tested.
        stub = Path(tmp.name) / "bin" / "sbx"
        stub.parent.mkdir()
        stub.write_text('#!/bin/sh\nwhile [ "$1" != sh ]; do shift; done\nexec "$@"\n')
        stub.chmod(0o755)
        path = f"{stub.parent}{os.pathsep}{os.environ['PATH']}"
        for patch in (
            mock.patch.dict(os.environ, {"PATH": path}),
            mock.patch.object(wrapper, "SANDBOX_CLAUDE_DIR", str(self.sandbox)),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def write(self, name, text="x", mtime=1000):
        path = self.sandbox / "projects" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        os.utime(path, (mtime, mtime))

    def sync(self):
        return wrapper.sync_transcripts("app", self.host)

    def test_copies_transcripts_apart_from_host_projects(self):
        self.write("-src-app/s.jsonl")
        self.write("-src-app/s/tool-results/t.txt")
        self.write("-src-app/memory/MEMORY.md")
        self.write("-src-app/Memory2/../MEMORY/x.md")
        self.write("-src-app/mem\u00f6ry/x.md")
        (self.sandbox / "projects" / "-src-app" / "link.jsonl").symlink_to("/etc/passwd")
        self.assertEqual(self.sync(), 2)
        found = sorted(
            str(p.relative_to(self.host / "projects")) for p in self.host.rglob("*") if p.is_file()
        )
        prefix = "-sandboxes-app--src-app"
        self.assertEqual(found, [f"{prefix}/s.jsonl", f"{prefix}/s/tool-results/t.txt"])

    def test_replaces_only_with_a_newer_version_and_never_deletes(self):
        target = self.host / "projects" / "-sandboxes-app--src-app" / "s.jsonl"
        self.write("-src-app/s.jsonl", "one")
        self.assertEqual(self.sync(), 1)
        self.assertEqual(self.sync(), 0)
        self.write("-src-app/s.jsonl", "older!", mtime=900)
        self.assertEqual(self.sync(), 0)
        self.write("-src-app/s.jsonl", "one two")
        self.assertEqual(self.sync(), 1)
        self.assertEqual(target.read_text(), "one two")
        (self.sandbox / "projects" / "-src-app" / "s.jsonl").unlink()
        self.assertEqual(self.sync(), 0)
        self.assertTrue(target.exists())

    def test_rejects_paths_that_leave_the_directory(self):
        for name in ("projects/../../x", "/projects/a/b", "projects/a/../b", "x/a/b"):
            self.assertIsNone(wrapper.transcript_target("app", tarfile.TarInfo(name)), name)

    def test_failed_copy_keeps_claudes_exit_code(self):
        with mock.patch.multiple(
            wrapper,
            ensure_sandbox=mock.DEFAULT,
            set_secrets=mock.DEFAULT,
            sync_config=mock.DEFAULT,
            sync_git_config=mock.DEFAULT,
            ai_signing_key=mock.DEFAULT,
            limit_ssh_agent=mock.DEFAULT,
            signing_key=mock.DEFAULT,
            remind_of_work=mock.DEFAULT,
            share_monthly_cost=mock.DEFAULT,
            sbx=mock.Mock(return_value=completed(3)),
            sync_transcripts=mock.Mock(side_effect=tarfile.ReadError("empty file")),
        ), mock.patch("sys.stderr", new_callable=io.StringIO) as stderr:
            self.assertEqual(wrapper.run(["--direct", str(self.sandbox), "--", "--continue"]), 3)
            args = wrapper.sbx.call_args.args
            wrapper.remind_of_work.assert_not_called()
        self.assertIn("transcripts not copied", stderr.getvalue())
        # On the command line, where project settings can't override it.
        start = args.index("claude")
        # The mode is a flag: --continue restores the saved mode over a setting.
        self.assertEqual(args[start + 1 : start + 3], ("--permission-mode", "bypassPermissions"))
        self.assertEqual(args[start + 3], "--settings")
        self.assertEqual(json.loads(args[start + 4]), {"sandbox": {"enabled": False}})
        self.assertEqual(args[start + 5 :], ("--continue",))


class MonthlyCostTests(unittest.TestCase):
    MONTH = datetime.now().astimezone().strftime("%Y-%m")

    def test_shares_only_this_months_total(self):
        rows = [
            {"period": "2001-01", "totalCost": 9},
            {"period": self.MONTH, "totalCost": 1234.5, "modelBreakdowns": ["private"]},
        ]
        result = completed(stdout=json.dumps({"monthly": rows}))
        with mock.patch.object(wrapper.subprocess, "run", return_value=result):
            cost = wrapper.monthly_cost()
        self.assertEqual(cost, {"monthly": [{"period": self.MONTH, "totalCost": 1234.5}]})

    def test_missing_ccusage_is_not_an_error(self):
        stop = mock.Mock(spec=threading.Event)
        stop.is_set.side_effect = [False, True]
        with mock.patch.object(
            wrapper, "monthly_cost", side_effect=FileNotFoundError
        ), mock.patch.object(wrapper, "in_sandbox") as in_sandbox:
            wrapper.share_monthly_cost("x", stop)
        in_sandbox.assert_not_called()

    def test_status_line_shows_the_figure_without_ccusage(self):
        script = REPO_ROOT / "claude" / "statusline-command.sh.symlink"
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "claude" / "ccusage-monthly.json"
            cache.parent.mkdir()
            cost = {"monthly": [{"period": self.MONTH, "totalCost": 1234.5}]}
            cache.write_text(json.dumps(cost))
            # Keep the real PATH for jq, minus any directory with a ccusage.
            dirs = os.environ["PATH"].split(os.pathsep)
            path = os.pathsep.join(d for d in dirs if not (Path(d) / "ccusage").exists())
            if not wrapper.shutil.which("jq", path=path):
                self.skipTest("no jq apart from ccusage")
            result = subprocess.run(
                ["bash", str(script)],
                input="{}",
                env={**os.environ, "PATH": path, "XDG_CACHE_HOME": tmp},
                capture_output=True,
                text=True,
                check=True,
            )
        self.assertRegex(result.stdout, r"\$123[45]")


class ArgsTests(unittest.TestCase):
    def test_passes_claude_args_through(self):
        args, claude_args = wrapper.parse_args(["dir", "--", "--continue"])
        self.assertEqual(args.dirs, ["dir"])
        self.assertEqual(claude_args, ["--continue"])

    def test_rejects_cloud(self):
        with mock.patch("sys.stderr"), self.assertRaises(SystemExit):
            wrapper.parse_args(["--cloud"])


class InstallerTests(unittest.TestCase):
    def test_skips_when_not_enabled(self):
        with mock.patch.object(installer, "parse_dry_run"), mock.patch.object(
            installer, "get_machine_config", return_value=({}, "host")
        ), mock.patch.object(installer, "link_file") as link:
            self.assertEqual(installer.main(), 0)
        link.assert_not_called()

    def test_finds_a_loaded_template(self):
        # Mocks below run_cmd, so a wrong argument to run_cmd itself fails here.
        result = completed(stdout="docker.io/library/claude-sbx  local\n")
        with mock.patch.object(installer, "command_exists", return_value=True), mock.patch(
            "helpers.subprocess.run", return_value=result
        ) as run:
            self.assertTrue(installer.build_template())
        self.assertEqual(run.call_args_list[-1].args[0], ["sbx", "template", "ls"])

    def test_schema_accepts_only_a_boolean(self):
        self.assertEqual(check.validate_machine_data({"claude": {"sbx": True}}, "m"), [])
        self.assertIn(
            "m:$.claude.sbx: must be a boolean",
            check.validate_machine_data({"claude": {"sbx": "yes"}}, "m"),
        )


if __name__ == "__main__":
    unittest.main()
