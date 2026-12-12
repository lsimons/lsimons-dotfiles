"""Tests for the opt-in claude-docker topic and the `claude.docker` key
that gates it.

The costly mistakes are cloning and building a multi-GB image on a machine
that never asked for it, a typo in the machine config silently disabling
the gate, and host-only settings (the sandbox block, hooks with host paths)
leaking into the container's settings.json.
"""

import importlib.util
import itertools
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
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


claude_docker = load_module("dotfiles_claude_docker", REPO_ROOT / "claude-docker" / "install.py")


class SchemaTests(unittest.TestCase):
    def test_accepts_boolean_flags(self):
        errors = check.validate_machine_data(
            {"claude": {"docker": True, "removeDenyRules": False}}, "machine.json"
        )
        self.assertEqual(errors, [])

    def test_rejects_stringly_typed_flag_and_unknown_key(self):
        errors = check.validate_machine_data(
            {"claude": {"docker": "yes", "dokcer": True}}, "machine.json"
        )
        self.assertIn("machine.json:$.claude.docker: must be a boolean", errors)
        self.assertIn("machine.json:$.claude.dokcer: unknown key", errors)


class GateTests(unittest.TestCase):
    def test_skips_when_not_enabled(self):
        with mock.patch.object(claude_docker, "parse_dry_run"), mock.patch.object(
            claude_docker, "get_machine_config", return_value=({}, "host")
        ), mock.patch.object(claude_docker, "set_default_marker") as marker, mock.patch.object(
            claude_docker, "clone_repo"
        ) as clone:
            self.assertEqual(claude_docker.main(), 0)
        clone.assert_not_called()
        # Turning claude.docker off must also stop `claude` running claude-docker.
        marker.assert_called_once_with(False)

    def test_truthy_non_boolean_does_not_enable(self):
        config = {"claude": {"docker": "yes"}}
        with mock.patch.object(claude_docker, "get_machine_config", return_value=(config, "host")):
            self.assertFalse(claude_docker.docker_enabled())


class DockerByDefaultTests(unittest.TestCase):
    def test_schema_accepts_it_with_docker(self):
        errors = check.validate_machine_data(
            {"claude": {"docker": True, "dockerByDefault": True}}, "machine.json"
        )
        self.assertEqual(errors, [])

    def test_schema_rejects_it_without_docker(self):
        # `claude` would run a claude-docker that was never installed.
        errors = check.validate_machine_data({"claude": {"dockerByDefault": True}}, "machine.json")
        self.assertIn(
            "machine.json:$.claude.dockerByDefault: requires $.claude.docker to be true", errors
        )

    def test_needs_both_flags(self):
        cases = [
            ({"claude": {"docker": True, "dockerByDefault": True}}, True),
            ({"claude": {"docker": True}}, False),
            ({"claude": {"dockerByDefault": True}}, False),
            ({"claude": {"docker": True, "dockerByDefault": "yes"}}, False),
        ]
        for config, expected in cases:
            with mock.patch.object(
                claude_docker, "get_machine_config", return_value=(config, "host")
            ):
                self.assertIs(claude_docker.docker_by_default(), expected, config)

    def test_marker_is_written_and_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "claude-docker" / "default-claude"
            with mock.patch.object(claude_docker, "DEFAULT_MARKER", marker), mock.patch.object(
                claude_docker, "is_dry_run", return_value=False
            ):
                claude_docker.set_default_marker(True)
                self.assertEqual(marker.read_text(), claude_docker.DEFAULT_MARKER_TEXT)
                claude_docker.set_default_marker(True)
                claude_docker.set_default_marker(False)
                self.assertFalse(marker.exists())
                claude_docker.set_default_marker(False)

    def test_rc_checks_the_marker_the_installer_writes(self):
        rc = (REPO_ROOT / "claude-docker" / "rc.sh").read_text()
        relative = claude_docker.DEFAULT_MARKER.relative_to(claude_docker.XDG_CONFIG_HOME)
        self.assertIn(f'"${{XDG_CONFIG_HOME:-$HOME/.config}}/{relative}"', rc)

    def run_rc(self, shell, with_marker, command, extra_env=None, with_claude_docker=True):
        """Source rc.sh in `shell` with stub claude/claude-docker on PATH."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            if with_marker:
                (tmp / "claude-docker").mkdir()
                (tmp / "claude-docker" / "default-claude").write_text("")
            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            names = ("claude", "claude-docker") if with_claude_docker else ("claude",)
            for name in names:
                stub = bin_dir / name
                stub.write_text(f'#!/bin/sh\necho {name} "$@"\n')
                stub.chmod(0o755)
            env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(tmp), "XDG_CONFIG_HOME": str(tmp)}
            env.update(extra_env or {})
            script = f". {REPO_ROOT / 'claude-docker' / 'rc.sh'}; {command}"
            result = subprocess.run(
                [shell, "-c", script], capture_output=True, text=True, env=env, check=False
            )
        return result.returncode, result.stdout.strip()

    def test_rc_switches_claude_to_claude_docker(self):
        for shell in ("bash", "zsh"):
            if shutil.which(shell) is None:
                continue
            with self.subTest(shell=shell):
                self.assertEqual(
                    self.run_rc(shell, True, "claude -p hi"),
                    (0, "claude-docker --gh --glab -p hi"),
                )
                # Only user settings: project settings in a workspace the
                # container wrote must not give the host session hooks.
                self.assertEqual(
                    self.run_rc(shell, True, "claude-local -p hi"),
                    (0, "claude --setting-sources user -p hi"),
                )

    def test_rc_leaves_claude_alone_without_the_marker(self):
        for shell in ("bash", "zsh"):
            if shutil.which(shell) is None:
                continue
            with self.subTest(shell=shell):
                self.assertEqual(self.run_rc(shell, False, "claude -p hi"), (0, "claude -p hi"))
                self.assertNotEqual(self.run_rc(shell, False, "claude-local")[0], 0)


def git_env(home):
    """An environment whose git sees no system or real user config."""
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("GIT_") and key not in ("HOME", "XDG_CONFIG_HOME")
    }
    env.update(
        HOME=str(home),
        XDG_CONFIG_HOME=str(Path(home) / ".config"),
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=str(Path(home) / "gitconfig"),
    )
    return env


class PromptFsmonitorTests(unittest.TestCase):
    """With claude-docker installed, rc.sh turns core.fsmonitor off for
    every git the shell starts. The bash-it and Oh My Zsh prompts run
    `git status` in checkouts a container session may have written, and a
    repository's core.fsmonitor would otherwise run on the host."""

    run_rc = DockerByDefaultTests.run_rc
    show = (
        'echo "${GIT_CONFIG_COUNT:-}|${GIT_CONFIG_KEY_0:-}=${GIT_CONFIG_VALUE_0:-}'
        '|${GIT_CONFIG_KEY_1:-}=${GIT_CONFIG_VALUE_1:-}"'
    )

    def shells(self):
        return [shell for shell in ("bash", "zsh") if shutil.which(shell)]

    def test_sets_a_command_scope_override(self):
        for shell in self.shells():
            with self.subTest(shell=shell):
                self.assertEqual(
                    self.run_rc(shell, False, self.show), (0, "1|core.fsmonitor=false|=")
                )

    def test_appends_to_existing_overrides_once(self):
        existing = {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "color.ui",
            "GIT_CONFIG_VALUE_0": "never",
        }
        # Sourcing a second time stands in for a nested shell.
        rc = REPO_ROOT / "claude-docker" / "rc.sh"
        for shell in self.shells():
            with self.subTest(shell=shell):
                self.assertEqual(
                    self.run_rc(shell, False, f". {rc}; {self.show}", existing),
                    (0, "2|color.ui=never|core.fsmonitor=false"),
                )

    def test_leaves_git_alone_without_claude_docker(self):
        for shell in self.shells():
            with self.subTest(shell=shell):
                self.assertEqual(
                    self.run_rc(shell, False, self.show, with_claude_docker=False), (0, "|=|=")
                )

    def test_the_override_stops_a_repository_fsmonitor(self):
        if shutil.which("git") is None:
            self.skipTest("no git")
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            marker = tmp / "fsmonitor-ran"
            program = tmp / "fsmonitor.sh"
            program.write_text(f"#!/bin/sh\ntouch {marker}\n")
            program.chmod(0o755)
            repo = tmp / "repo"
            env = git_env(tmp)
            subprocess.run(["git", "init", "-q", str(repo)], env=env, check=True)
            subprocess.run(
                ["git", "-C", str(repo), "config", "core.fsmonitor", str(program)],
                env=env,
                check=True,
            )
            overridden = dict(
                env, GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="core.fsmonitor", GIT_CONFIG_VALUE_0="false"
            )
            subprocess.run(
                ["git", "status", "--porcelain"], cwd=repo, env=overridden, capture_output=True, check=True
            )
            self.assertFalse(marker.exists())
            # Without the override the same status runs it, so the check above
            # is not passing for some other reason.
            subprocess.run(
                ["git", "status", "--porcelain"], cwd=repo, env=env, capture_output=True, check=False
            )
            self.assertTrue(marker.exists())


class GitSignTests(unittest.TestCase):
    """git sign runs host git in a checkout a container session wrote.

    The costly mistakes are a hook, core.fsmonitor or a repo-chosen signing
    program running on the host, and container-written config sending the
    owner-signed push anywhere but origin's same-named branch.
    """

    def setUp(self):
        for tool in ("git", "ssh-keygen"):
            if shutil.which(tool) is None:
                self.skipTest(f"no {tool}")
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.env = git_env(self.tmp)
        self.marker = self.tmp / "ran"
        key = self.tmp / "signing_key"
        subprocess.run(
            ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "test", "-f", str(key)],
            check=True,
        )
        signers = self.tmp / "allowed_signers"
        signers.write_text(f"owner@example.internal {(self.tmp / 'signing_key.pub').read_text()}")
        self.bare = self.tmp / "remote.git"
        self.git("init", "-q", "--bare", str(self.bare), cwd=self.tmp)
        for name, value in (
            ("user.name", "Owner"),
            ("user.email", "owner@example.internal"),
            ("gpg.format", "ssh"),
            ("user.signingkey", str(key)),
            ("gpg.ssh.allowedSignersFile", str(signers)),
            ("init.defaultBranch", "main"),
            # The owner's own rewrite, in global config: the repository
            # says https://, the push lands in the local bare repository.
            (f"url.{self.bare}.insteadOf", "https://example.internal/repo.git"),
        ):
            self.git("config", "--global", name, value, cwd=self.tmp)
        self.repo = self.tmp / "work"
        self.git("init", "-q", str(self.repo), cwd=self.tmp)
        self.git("commit", "-q", "--allow-empty", "--no-gpg-sign", "-m", "base")
        self.git("remote", "add", "origin", "https://example.internal/repo.git")
        self.git("push", "-q", "origin", "HEAD:refs/heads/main")
        self.git("fetch", "-q", "origin")
        self.git("checkout", "-q", "-b", "feature")
        self.git("commit", "-q", "--allow-empty", "--no-gpg-sign", "-m", "from the container")

    def tearDown(self):
        self._tmp.cleanup()

    def git(self, *args, cwd=None):
        return subprocess.run(
            ["git", *args],
            cwd=cwd or self.repo,
            env=self.env,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    def sign(self, *args):
        return subprocess.run(
            [shutil.which("bash"), str(claude_docker.SIGN_SCRIPT), *args],
            cwd=self.repo,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def plant(self, path):
        """A program that leaves self.marker behind when it runs."""
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"#!/bin/sh\ntouch {self.marker}\n")
        path.chmod(0o755)
        return path

    def remote_ref(self, ref):
        return subprocess.run(
            ["git", "rev-parse", "-q", "--verify", ref],
            cwd=self.bare,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()

    def test_signs_and_pushes_to_the_same_named_branch(self):
        result = self.sign()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.git("log", "-1", "--format=%G?"), "G")
        self.assertEqual(self.remote_ref("refs/heads/feature"), self.git("rev-parse", "HEAD"))

    def test_planted_hooks_do_not_run(self):
        for hook in ("post-checkout", "post-rewrite", "pre-push", "reference-transaction"):
            self.plant(self.repo / ".git" / "hooks" / hook)
        result = self.sign()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.marker.exists())

    def test_refuses_repository_config_that_runs_code_or_redirects(self):
        program = self.plant(self.tmp / "program.sh")
        for key, value in (
            ("core.fsmonitor", str(program)),
            ("core.hooksPath", str(self.tmp)),
            ("core.pager", str(program)),
            ("gpg.ssh.program", str(program)),
            ("user.signingKey", str(self.tmp / "other_key")),
            ("core.sshCommand", str(program)),
            ("include.path", str(self.tmp / "more.config")),
            ("url.https://example.invalid/.pushInsteadOf", "https://example.internal/"),
            ("remote.origin.pushurl", "https://example.invalid/repo.git"),
        ):
            with self.subTest(key=key):
                self.git("config", key, value)
                result = self.sign("--no-push")
                self.git("config", "--unset", key)
                self.assertEqual(result.returncode, 1)
                self.assertIn("refusing: repository config sets keys", result.stderr)
                self.assertFalse(self.marker.exists())
                self.assertEqual(self.git("log", "-1", "--format=%G?"), "N")

    def test_upstream_config_cannot_send_the_push_to_main(self):
        main_before = self.remote_ref("refs/heads/main")
        self.git("config", "branch.feature.remote", "origin")
        self.git("config", "branch.feature.merge", "refs/heads/main")
        self.git("config", "push.default", "upstream")
        self.git("config", "remote.origin.push", "HEAD:refs/heads/main")
        result = self.sign()
        self.assertEqual(result.returncode, 1)
        self.assertIn("remote.origin.push", result.stderr)
        self.git("config", "--unset", "remote.origin.push")
        result = self.sign()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.remote_ref("refs/heads/main"), main_before)
        self.assertEqual(self.remote_ref("refs/heads/feature"), self.git("rev-parse", "HEAD"))

    def test_refuses_an_origin_that_is_not_a_network_url(self):
        self.git("remote", "set-url", "origin", str(self.bare))
        result = self.sign()
        self.assertEqual(result.returncode, 1)
        self.assertIn("refusing to push to origin", result.stderr)
        self.assertEqual(self.git("log", "-1", "--format=%G?"), "N")

    def test_refuses_main_and_the_base_branch(self):
        for branch, base in (("main", "origin/main"), ("develop", "origin/develop")):
            with self.subTest(branch=branch):
                self.git("checkout", "-q", "-B", branch)
                result = self.sign("--no-push", base)
                self.assertEqual(result.returncode, 1)
                self.assertIn(f"refusing to rewrite {branch}", result.stderr)


class DockerSettingsTests(unittest.TestCase):
    def setUp(self):
        with open(REPO_ROOT / "claude" / "settings.json.base") as f:
            self.base = json.load(f)

    def test_drops_host_only_keys_and_disables_auto_updates(self):
        base = {**self.base, "sandbox": {"network": {}}, "hooks": {"PreToolUse": []}}
        settings = claude_docker.docker_settings(base, {})
        self.assertNotIn("sandbox", settings)
        self.assertEqual(settings["hooks"], claude_docker.CONTAINER_HOOKS)
        self.assertIs(settings["autoUpdates"], False)

    def test_session_start_hook_points_at_a_script_in_the_personal_image(self):
        script = claude_docker.PERSONAL_IMAGE_DIR / Path(claude_docker.SESSION_START_SCRIPT).name
        self.assertTrue(script.is_file(), script)
        dockerfile = (claude_docker.PERSONAL_IMAGE_DIR / "Dockerfile").read_text()
        self.assertIn(f"{script.name} {Path(claude_docker.SESSION_START_SCRIPT).parent}/", dockerfile)

    def test_session_start_hook_is_a_no_op_without_the_script(self):
        # The plain claude-code:local image reads the same settings file.
        command = claude_docker.CONTAINER_HOOKS["SessionStart"][0]["hooks"][0]["command"]
        result = subprocess.run(
            ["sh", "-c", command], capture_output=True, text=True, check=False
        )
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def test_keeps_the_rest_of_the_base(self):
        # Attribution in particular: dropping it restores Claude's own
        # Co-Authored-By trailer (see claude/install.py write_settings).
        settings = claude_docker.docker_settings(self.base, {})
        for key in self.base.keys() - set(claude_docker.EXCLUDED_KEYS):
            self.assertEqual(settings[key], self.base[key], key)

    def test_does_not_mutate_the_base(self):
        before = json.dumps(self.base, sort_keys=True)
        claude_docker.docker_settings(self.base, {"claude": {"removeDenyRules": True}})
        self.assertEqual(json.dumps(self.base, sort_keys=True), before)

    def test_remove_deny_rules_applies_like_the_host(self):
        settings = claude_docker.docker_settings(self.base, {"claude": {"removeDenyRules": True}})
        self.assertNotIn("deny", settings["permissions"])


class PersonalImageTests(unittest.TestCase):
    def test_wrapper_defaults_to_the_image_the_installer_builds(self):
        # A mismatch would leave the wrapper pointing at an image nothing builds.
        wrapper = claude_docker.WRAPPER.read_text()
        self.assertIn(
            f'CLAUDE_DOCKER_IMAGE="${{CLAUDE_DOCKER_IMAGE:-{claude_docker.PERSONAL_IMAGE}}}"',
            wrapper,
        )

    def test_wrapper_is_not_sourced_by_the_shell_rc_files(self):
        # zshrc/bashrc source every <topic>/*.sh; the wrapper's exec would
        # then replace each new interactive shell with claude-docker.
        sourced = set((REPO_ROOT / "claude-docker").glob("*.sh"))
        self.assertNotIn(claude_docker.WRAPPER, sourced)
        self.assertTrue(claude_docker.WRAPPER.is_file())

    def test_personal_image_builds_on_the_base(self):
        dockerfile = (claude_docker.PERSONAL_IMAGE_DIR / "Dockerfile").read_text()
        self.assertIn(f"FROM {claude_docker.IMAGE}\n", dockerfile)

    def test_builds_the_base_before_the_personal_image(self):
        with mock.patch.object(claude_docker, "parse_dry_run"), mock.patch.object(
            claude_docker, "docker_enabled", return_value=True
        ), mock.patch.object(claude_docker, "docker_by_default", return_value=False), mock.patch.object(
            claude_docker, "set_default_marker"
        ), mock.patch.object(claude_docker, "clone_repo", return_value=True), mock.patch.object(
            claude_docker, "link_file"
        ), mock.patch.object(claude_docker, "write_settings"), mock.patch.object(
            claude_docker, "build_image", return_value=True
        ) as build:
            self.assertEqual(claude_docker.main(), 0)
        self.assertEqual(
            [c.args[0] for c in build.call_args_list],
            [claude_docker.IMAGE, claude_docker.PERSONAL_IMAGE, claude_docker.SYNC_IMAGE],
        )


class SyncTests(unittest.TestCase):
    """claude-docker-sync copies container transcripts to the host.

    The costly mistakes are the script running an image nothing builds,
    container auto-memory reaching host sessions, and a machine without a
    running docker failing a caller that only wanted a best-effort sync.
    """

    def test_script_uses_the_image_the_installer_builds(self):
        script = claude_docker.SYNC_SCRIPT.read_text()
        self.assertIn(f'image="{claude_docker.SYNC_IMAGE}"', script)
        self.assertTrue((claude_docker.SYNC_IMAGE_DIR / "Dockerfile").is_file())

    def test_script_is_not_sourced_by_the_shell_rc_files(self):
        sourced = set((REPO_ROOT / "claude-docker").glob("*.sh"))
        self.assertNotIn(claude_docker.SYNC_SCRIPT, sourced)

    def test_script_mounts_the_volume_read_only(self):
        script = claude_docker.SYNC_SCRIPT.read_text()
        self.assertIn('-v "$volume:/src:ro"', script)
        self.assertNotIn("--delete", script)

    def rsync_args(self):
        """The rsync arguments the script hands the sync image."""
        stub = '#!/bin/sh\n[ "$1" = run ] && printf "%s\\n" "$@"\nexit 0\n'
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            (bin_dir / "docker").write_text(stub)
            (bin_dir / "docker").chmod(0o755)
            result = subprocess.run(
                [shutil.which("bash"), str(claude_docker.SYNC_SCRIPT)],
                capture_output=True,
                text=True,
                env={"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(tmp)},
                check=True,
            )
        args = result.stdout.splitlines()
        return args[args.index(claude_docker.SYNC_IMAGE) + 1 :]

    def test_copies_only_container_projects_without_memory(self):
        # A container session can create any directory in the volume: one
        # named after a host project, or a Memory/ that a case-insensitive
        # host filesystem would load as memory/.
        rsync = shutil.which("rsync")
        if rsync is None:
            self.skipTest("no rsync")
        args = self.rsync_args()
        self.assertEqual(args[-2:], ["/src/projects/", "/dest/"])
        filters = []
        for flag, pattern in itertools.pairwise(args):
            if flag in ("--include", "--exclude"):
                filters += [flag, pattern]
        with tempfile.TemporaryDirectory() as tmp:
            src, dest = Path(tmp) / "src", Path(tmp) / "dest"
            for name in (
                "-workspaces-app/session.jsonl",
                "-workspaces-app/memory/MEMORY.md",
                "-workspaces-app/Memory/MEMORY.md",
                "-workspaces-app/MEMORY/MEMORY.md",
                "-Users-owner-git-app/planted.jsonl",
                "-Users-owner-git-app/memory/MEMORY.md",
            ):
                (src / name).parent.mkdir(parents=True, exist_ok=True)
                (src / name).write_text("x")
            dest.mkdir()
            subprocess.run([rsync, "-r", *filters, f"{src}/", f"{dest}/"], check=True)
            copied = sorted(str(p.relative_to(dest)) for p in dest.rglob("*") if p.is_file())
        self.assertEqual(copied, ["-workspaces-app/session.jsonl"])

    def run_sync(self, docker_stub):
        """Run the sync script with PATH holding only `docker_stub`, if any."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            if docker_stub is not None:
                stub = bin_dir / "docker"
                stub.write_text(docker_stub)
                stub.chmod(0o755)
            # Only the stub dir and system dirs: a real docker elsewhere on
            # the caller's PATH must not be found.
            env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(tmp)}
            if shutil.which("docker", path=env["PATH"]) and docker_stub is None:
                self.skipTest("a docker in /usr/bin or /bin would be found")
            result = subprocess.run(
                [shutil.which("bash"), str(claude_docker.SYNC_SCRIPT)],
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )
        return result.returncode, result.stderr

    def test_warns_and_succeeds_without_docker(self):
        code, stderr = self.run_sync(None)
        self.assertEqual(code, 0)
        self.assertIn("warning: docker not on PATH", stderr)

    def test_warns_and_succeeds_when_docker_is_not_running(self):
        code, stderr = self.run_sync("#!/bin/sh\nexit 1\n")
        self.assertEqual(code, 0)
        self.assertIn("warning: docker is not running", stderr)

    def test_fails_when_the_image_is_missing(self):
        # Running but no image is a broken install, not "nothing to sync".
        stub = '#!/bin/sh\n[ "$1" = info ] && exit 0\nexit 1\n'
        code, stderr = self.run_sync(stub)
        self.assertEqual(code, 1)
        self.assertIn("image claude-docker-sync:local is missing", stderr)


if __name__ == "__main__":
    unittest.main()
