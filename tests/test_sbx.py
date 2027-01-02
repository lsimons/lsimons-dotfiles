"""Tests for what claude-sbx and opencode-sbx share, and their opt-in installer.

The costly mistakes are reusing a sandbox that belongs to another directory or
agent, copying nothing because the host config is symlinked, mounting the
repository writable unasked, giving the sandbox the owner's own SSH keys, and
ever reaching Docker's cloud.
"""

import importlib.util
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(REPO_ROOT / "script"), str(REPO_ROOT / "sbx")]

import check
import installer
import sandbox

_spec = importlib.util.spec_from_file_location("dotfiles_sbx", REPO_ROOT / "sbx" / "install.py")
topic = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(topic)


class Claude(sandbox.Agent):
    kind = "claude"


CLAUDE = Claude()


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
            self.assertEqual(sandbox.sandbox_name(path), expected, path)

    def test_suffix_keeps_agents_apart_and_fits_the_limit(self):
        self.assertEqual(sandbox.sandbox_name("/src/lsimons-x1", "-opencode"), "x1-opencode")
        name = sandbox.sandbox_name("/src/" + "a" * 80, "-opencode")
        self.assertEqual(len(name), 63)
        self.assertTrue(name.endswith("a-opencode"))


class EnsureSandboxTests(unittest.TestCase):
    def test_creates_a_local_sandbox_from_the_template(self):
        with mock.patch.object(sandbox, "sbx", return_value=completed(stdout="")) as sbx:
            sandbox.ensure_sandbox(CLAUDE, "x", ["/src/x"], direct=True)
            self.assertNotIn("--clone", sbx.call_args_list[-1].args)
            sandbox.ensure_sandbox(CLAUDE, "x", ["/src/x"], direct=False)
        create = sbx.call_args_list[-1].args
        self.assertIn("--clone", create)
        self.assertEqual(create[:2], ("create", "claude"))
        self.assertIn("claude-sbx:local", create)
        self.assertNotIn("--cloud", create)

    def test_refuses_a_sandbox_it_did_not_create(self):
        results = [completed(stdout="x\n"), completed(1)]
        with mock.patch.object(sandbox, "sbx", side_effect=results), self.assertRaisesRegex(
            sandbox.Error, "did not create"
        ):
            sandbox.ensure_sandbox(CLAUDE, "x", ["/src/x"], direct=False)

    def test_refuses_a_sandbox_in_the_other_mode(self):
        for clone, direct, message in ((0, True, "in clone mode"), (1, False, "in direct mode")):
            results = [completed(stdout="x\n"), completed(), completed(clone)]
            with mock.patch.object(sandbox, "sbx", side_effect=results), self.assertRaisesRegex(
                sandbox.Error, message
            ):
                sandbox.ensure_sandbox(CLAUDE, "x", ["/src/x"], direct)

    def test_clone_mode_needs_a_main_checkout(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            sandbox, "limit_ssh_agent"
        ), mock.patch.object(sandbox, "ai_signing_key"), mock.patch.object(sandbox, "sbx") as sbx:
            with self.assertRaisesRegex(sandbox.Error, "use --direct"):
                sandbox.run(CLAUDE, [tmp])
            (Path(tmp) / ".git").write_text("gitdir: /elsewhere")  # a linked worktree
            with self.assertRaisesRegex(sandbox.Error, "use --direct"):
                sandbox.run(CLAUDE, [tmp])
        sbx.assert_not_called()

    def test_refuses_a_sandbox_of_another_directory(self):
        results = [completed(stdout="x\n"), completed(), completed(0), completed(1)]
        with mock.patch.object(sandbox, "sbx", side_effect=results), self.assertRaisesRegex(
            sandbox.Error, "does not mount /src/x"
        ):
            sandbox.ensure_sandbox(CLAUDE, "x", ["/src/x"], direct=False)


class SigningTests(unittest.TestCase):
    AI = "ssh-ed25519 AAAAai"
    OWN = "ssh-ed25519 AAAAown"

    def limited(self, returncode, stdout):
        """Whether limit_ssh_agent keeps the agent from sbx."""
        with mock.patch.dict(os.environ, {"SSH_AUTH_SOCK": "/agent"}), mock.patch.object(
            sandbox.subprocess, "run", return_value=completed(returncode, stdout)
        ), mock.patch("sys.stderr"):
            sandbox.limit_ssh_agent(self.AI)
            return "SSH_AUTH_SOCK" not in os.environ

    def test_forwards_only_an_agent_with_just_the_ai_key(self):
        self.assertFalse(self.limited(0, f"{self.AI} comment\n"))
        self.assertFalse(self.limited(1, "The agent has no identities.\n"))
        self.assertTrue(self.limited(0, f"{self.AI} comment\n{self.OWN} me\n"))
        self.assertTrue(self.limited(0, f"{self.OWN} me\n"))

    def test_checks_what_the_sandbox_reaches(self):
        def key(ai_key, returncode, text):
            result = completed(returncode, text.encode())
            with mock.patch.object(sandbox, "in_sandbox", return_value=result), mock.patch(
                "sys.stderr"
            ):
                return sandbox.signing_key("x", ai_key)

        self.assertEqual(key(self.AI, 0, f"{self.AI} c\n"), self.AI)
        self.assertIsNone(key(self.AI, 2, ""))
        self.assertIsNone(key(None, 1, "The agent has no identities.\n"))
        with self.assertRaisesRegex(sandbox.Error, "other than the AI signing key"):
            key(self.AI, 0, f"{self.AI} c\n{self.OWN} me\n")
        with self.assertRaisesRegex(sandbox.Error, "other than the AI signing key"):
            key(None, 0, f"{self.OWN} me\n")

    def test_finds_the_machines_ai_key(self):
        keys = [
            {"name": "me", "public_key": self.OWN},
            {"name": "ai", "public_key": f"{self.AI} comment"},
        ]
        config = {"ssh": {"aiKey": "ai", "keys": keys}}
        for extra, expected in (({}, self.AI), ({"git": {"sign": False}}, None)):
            with mock.patch.object(
                sandbox, "get_machine_config", return_value=({**config, **extra}, "host")
            ):
                self.assertEqual(sandbox.ai_signing_key(), expected)

    def test_git_config_turns_signing_on_and_off(self):
        for key, expected in ((self.AI, "true"), (None, "false")):
            with mock.patch.object(sandbox, "in_sandbox") as in_sandbox:
                sandbox.sync_git_config("x", key)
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

        with mock.patch.object(sandbox, "in_sandbox", side_effect=in_sandbox), mock.patch(
            "sys.stdout", new_callable=io.StringIO
        ) as stdout:
            sandbox.remind_of_work("x", self.host)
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
        with mock.patch.object(sandbox.Path, "cwd", return_value=self.host):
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
        self.assertIsNone(sandbox.fetch_command("x", self.host, "--upload-pack=y", False))

    def test_mentions_uncommitted_files(self):
        (self.clone / "new").write_text("x")
        output = self.remind()
        self.assertIn("1 uncommitted file(s)", output)
        self.assertNotIn("fetch sandbox-x", output)

    def test_a_failed_check_only_warns(self):
        error = subprocess.CalledProcessError(1, ["sbx"])
        with mock.patch.object(sandbox, "in_sandbox", side_effect=error), mock.patch(
            "sys.stderr", new_callable=io.StringIO
        ) as stderr:
            sandbox.remind_of_work("x", self.host)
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
            sandbox, "get_machine_config", return_value=(config, "host")
        ), mock.patch.object(sandbox.shutil, "which", return_value="/bin/op"), mock.patch.object(
            sandbox, "sbx"
        ) as sbx:
            sandbox.set_secrets("x")
        sbx.assert_called_once_with(
            "secret", "set", "github", "--sandbox", "x",
            "--command", "/bin/op read --account work op://V/i/f", "--force",
        )  # fmt: skip

    def test_gh_uses_the_host_login(self):
        config = {"claude": {"sbxSecrets": {"github": "gh"}}}
        with mock.patch.object(
            sandbox, "get_machine_config", return_value=(config, "host")
        ), mock.patch.object(sandbox.shutil, "which", return_value="/bin/gh"), mock.patch.object(
            sandbox, "sbx"
        ) as sbx:
            sandbox.set_secrets("x")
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
            sandbox, "get_machine_config", return_value=(config, "host")
        ), mock.patch.object(sandbox.shutil, "which", return_value=self.glab), mock.patch.object(
            sandbox, "sbx"
        ) as sbx, mock.patch.object(sandbox, "in_sandbox") as inside, mock.patch.object(
            sandbox.sys, "stderr", new_callable=io.StringIO
        ) as self.stderr:
            sandbox.set_secrets("x")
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
            data = sandbox.config_tar(root / "claude", ("agents", "skills"))
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            self.assertEqual(
                tar.getnames(), ["skills", "skills/linked", "skills/linked/SKILL.md"]
            )
            self.assertFalse(any(m.issym() for m in tar.getmembers()))


class ArgsTests(unittest.TestCase):
    def test_passes_agent_args_through(self):
        args, agent_args = sandbox.parse_args(CLAUDE, ["dir", "--", "--continue"])
        self.assertEqual(args.dirs, ["dir"])
        self.assertEqual(agent_args, ["--continue"])

    def test_rejects_cloud(self):
        with mock.patch("sys.stderr"), self.assertRaises(SystemExit):
            sandbox.parse_args(CLAUDE, ["--cloud"])


class BuildTests(unittest.TestCase):
    def test_builds_the_agents_own_stage(self):
        dockerfile = (REPO_ROOT / "sbx" / "image" / "Dockerfile").read_text()
        for kind in ("claude", "opencode"):
            agent = sandbox.Agent()
            agent.kind = kind
            with mock.patch.object(sandbox.subprocess, "run") as run, mock.patch.object(sandbox, "sbx"):
                sandbox.build(agent)
            command = run.call_args_list[0].args[0]
            self.assertEqual(command[command.index("-t") + 1], f"{kind}-sbx:local")
            self.assertEqual(command[command.index("--target") + 1], kind)
            self.assertIn(f"AGENT={kind}", command)
            for stage in (f" AS {kind}-base\n", f"FROM tools AS {kind}\n"):
                self.assertIn(stage, dockerfile)


class InstallerTests(unittest.TestCase):
    def test_links_only_what_is_enabled(self):
        config = {"claude": {"sbx": True}}
        with mock.patch.object(installer, "parse_dry_run"), mock.patch.object(
            installer, "get_machine_config", return_value=(config, "host")
        ), mock.patch.object(
            installer, "build_template", return_value=True
        ), mock.patch.object(installer, "link_file") as link:
            self.assertEqual(installer.install("opencode"), 0)
            link.assert_not_called()
            self.assertEqual(installer.install("claude"), 0)
        sources = [call.args[0] for call in link.call_args_list]
        self.assertEqual(sources[0], REPO_ROOT / "claude-sbx" / "bin" / "claude-sbx.py")
        self.assertTrue(all(source.is_file() for source in sources))

    def run_with(self, module, function, *results, installed=True):
        """The commands that function runs, when they give these results."""
        # Mocks below run_cmd, so a wrong argument to run_cmd itself fails here.
        with mock.patch.object(module, "command_exists", return_value=installed), mock.patch(
            "helpers.subprocess.run", side_effect=results
        ) as run:
            function()
        return [call.args[0] for call in run.call_args_list]

    def test_finds_a_loaded_template(self):
        def build():
            self.assertTrue(installer.build_template("claude-sbx", "wrapper"))

        loaded = completed(stdout="docker.io/library/claude-sbx  local\n")
        commands = self.run_with(installer, build, completed(), loaded)
        self.assertEqual(commands[-1], ["sbx", "template", "ls"])

    def test_trusts_only_the_cask_and_only_when_missing(self):
        with mock.patch.object(topic, "ensure_package", return_value=True) as ensure:
            self.assertEqual(self.run_with(topic, topic.install_sbx), [])
            ensure.assert_not_called()
            commands = self.run_with(
                topic, topic.install_sbx, completed(), completed(), installed=False
            )
        self.assertEqual(
            commands,
            [["brew", "tap", "docker/tap"], ["brew", "trust", "--cask", "docker/tap/sbx"]],
        )
        ensure.assert_called_once_with("sbx", brew="docker/tap/sbx", cask=True)

    def test_sbx_is_installed_for_either_agent(self):
        for config, expected in (({}, 0), ({"claude": {"sbx": True}}, 1), ({"opencode": {"sbx": True}}, 1)):
            with mock.patch.object(topic, "parse_dry_run"), mock.patch.object(
                topic, "get_machine_config", return_value=(config, "host")
            ), mock.patch.object(topic, "configure_sbx"), mock.patch.object(
                topic, "install_sbx", return_value=True
            ) as install:
                self.assertEqual(topic.main(), 0)
            self.assertEqual(install.call_count, expected)

    def test_changes_only_settings_that_differ_and_never_restarts_the_daemon(self):
        telemetry, disk = ("telemetry.disabled", "true"), ("sandbox.disk.dockerVolume", "20g")

        def get(setting):
            return ["sbx", "settings", "get", setting[0]]

        def change(setting):
            return ["sbx", "settings", "set", *setting]

        configure = topic.configure_sbx
        old = completed(stdout="false\n"), completed(), completed(stdout="10g\n"), completed()
        self.assertEqual(
            self.run_with(topic, configure, *old),
            [get(telemetry), change(telemetry), get(disk), change(disk)],
        )
        done = completed(stdout="true\n"), completed(stdout="20g\n")
        self.assertEqual(self.run_with(topic, configure, *done), [get(telemetry), get(disk)])

    def test_schema_accepts_only_a_boolean(self):
        for agent in ("claude", "opencode"):
            self.assertEqual(check.validate_machine_data({agent: {"sbx": True}}, "m"), [])
            self.assertIn(
                f"m:$.{agent}.sbx: must be a boolean",
                check.validate_machine_data({agent: {"sbx": "yes"}}, "m"),
            )


if __name__ == "__main__":
    unittest.main()
