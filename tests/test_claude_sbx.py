"""Tests for what claude-sbx does for Claude Code; test_sbx.py has the rest.

The costly mistakes are dropping sbx's own settings (its auth helper and
hooks) and sandbox-written files reaching the host's own Claude projects.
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
sys.path[:0] = [str(REPO_ROOT / "script"), str(REPO_ROOT / "sbx")]

import sandbox


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


wrapper = load_module("dotfiles_claude_sbx", REPO_ROOT / "claude-sbx" / "bin" / "claude-sbx.py")


def completed(returncode=0, stdout=""):
    return subprocess.CompletedProcess([], returncode, stdout=stdout)


class ConfigTests(unittest.TestCase):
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
            sandbox,
            ensure_sandbox=mock.DEFAULT,
            set_secrets=mock.DEFAULT,
            sync_git_config=mock.DEFAULT,
            ai_signing_key=mock.DEFAULT,
            limit_ssh_agent=mock.DEFAULT,
            signing_key=mock.DEFAULT,
            remind_of_work=mock.DEFAULT,
            sbx=mock.Mock(return_value=completed(3)),
        ), mock.patch.multiple(
            wrapper,
            sync_config=mock.DEFAULT,
            share_monthly_cost=mock.DEFAULT,
            sync_transcripts=mock.Mock(side_effect=tarfile.ReadError("empty file")),
        ), mock.patch("sys.stderr", new_callable=io.StringIO) as stderr:
            argv = ["--direct", str(self.sandbox), "--", "--continue"]
            self.assertEqual(sandbox.run(wrapper.Claude(), argv), 3)
            args = sandbox.sbx.call_args.args
            sandbox.remind_of_work.assert_not_called()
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


if __name__ == "__main__":
    unittest.main()
