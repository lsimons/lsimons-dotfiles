"""Tests for where and how claude/permission_report.py writes its report.

The report quotes blocked commands verbatim, so it must not land in a
shared temp directory or be readable by other local users.
"""

import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


report = load_module("dotfiles_permission_report", REPO_ROOT / "claude" / "permission_report.py")


class DefaultOutPathTests(unittest.TestCase):
    def test_defaults_to_xdg_cache_home(self):
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": "/x/cache"}):
            self.assertEqual(report.default_out_path(), "/x/cache/claude/permission-report.html")

    def test_falls_back_to_home_cache(self):
        env = {k: v for k, v in os.environ.items() if k != "XDG_CACHE_HOME"}
        with mock.patch.dict(os.environ, env, clear=True):
            expected = os.path.join(os.path.expanduser("~"), ".cache", "claude", "permission-report.html")
            self.assertEqual(report.default_out_path(), expected)

    def test_default_is_not_in_the_shared_temp_dir(self):
        self.assertFalse(report.default_out_path().startswith(tempfile.gettempdir()))


class WritePrivateTests(unittest.TestCase):
    def test_new_file_and_parent_are_owner_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "claude" / "report.html"
            report.write_private(str(out), "<html></html>")
            self.assertEqual(out.read_text(), "<html></html>")
            self.assertEqual(out.stat().st_mode & 0o777, 0o600)
            self.assertEqual(out.parent.stat().st_mode & 0o777, 0o700)

    def test_existing_readable_file_is_tightened_and_truncated(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "report.html"
            out.write_text("an older and much longer report")
            out.chmod(0o644)
            report.write_private(str(out), "new")
            self.assertEqual(out.read_text(), "new")
            self.assertEqual(out.stat().st_mode & 0o777, 0o600)

    def test_symlink_at_the_target_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            victim = Path(tmp) / "victim"
            victim.write_text("keep")
            link = Path(tmp) / "report.html"
            link.symlink_to(victim)
            with self.assertRaises(OSError):
                report.write_private(str(link), "new")
            self.assertEqual(victim.read_text(), "keep")


if __name__ == "__main__":
    unittest.main()
