"""Tests for the claude-sbx wrapper and its opt-in installer.

The costly mistakes are reusing a sandbox that belongs to another directory,
dropping sbx's own settings (its auth helper and hooks), copying nothing
because the host config is symlinked, sandbox-written files reaching the
host's own Claude projects, and ever reaching Docker's cloud.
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
            wrapper.ensure_sandbox("x", ["/src/x"])
        create = sbx.call_args_list[-1].args
        self.assertEqual(create[:2], ("create", "claude"))
        self.assertIn(wrapper.TEMPLATE, create)
        self.assertNotIn("--cloud", create)

    def test_refuses_a_sandbox_it_did_not_create(self):
        results = [completed(stdout="x\n"), completed(1)]
        with mock.patch.object(wrapper, "sbx", side_effect=results), self.assertRaisesRegex(
            wrapper.Error, "did not create"
        ):
            wrapper.ensure_sandbox("x", ["/src/x"])

    def test_refuses_a_sandbox_of_another_directory(self):
        results = [completed(stdout="x\n"), completed(), completed(1)]
        with mock.patch.object(wrapper, "sbx", side_effect=results), self.assertRaisesRegex(
            wrapper.Error, "does not mount /src/x"
        ):
            wrapper.ensure_sandbox("x", ["/src/x"])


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

    def test_schema_rejects_a_literal_value(self):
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
            sync_git_identity=mock.DEFAULT,
            share_monthly_cost=mock.DEFAULT,
            sbx=mock.Mock(return_value=completed(3)),
            sync_transcripts=mock.Mock(side_effect=tarfile.ReadError("empty file")),
        ), mock.patch("sys.stderr", new_callable=io.StringIO) as stderr:
            self.assertEqual(wrapper.run([str(self.sandbox), "--", "--continue"]), 3)
            args = wrapper.sbx.call_args.args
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
