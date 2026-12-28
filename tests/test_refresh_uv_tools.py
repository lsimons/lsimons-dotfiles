"""Tests for topgrade/refresh_uv_tools.py."""

import importlib.util
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


refresh = load_module("dotfiles_refresh_uv_tools", REPO_ROOT / "topgrade/refresh_uv_tools.py")

WITH_TASK = '[tasks."install:cli"]\nrun = "true"\n'


class RefreshUvToolsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.tools = self.root / "tools"

    def add_tool(self, name, source="editable", mise=None):
        checkout = self.root / name
        checkout.mkdir()
        if mise is not None:
            (checkout / ".mise.toml").write_text(mise)
        (self.tools / name).mkdir(parents=True)
        (self.tools / name / "uv-receipt.toml").write_text(
            f"[tool]\nrequirements = [{{ name = '{name}', {source} = '{checkout}' }}]\n"
        )
        return checkout

    def test_finds_only_local_checkouts_with_the_task(self):
        editable = self.add_tool("a", mise=WITH_TASK)
        directory = self.add_tool("b", source="directory", mise=WITH_TASK)
        self.add_tool("c", source="git", mise=WITH_TASK)
        self.add_tool("d", mise="[tasks.test]\nrun = 'true'\n")
        self.add_tool("e")
        self.assertEqual(refresh.find_checkouts(self.tools), [editable, directory])

    def test_broken_receipt_does_not_hide_other_tools(self):
        (self.tools / "a").mkdir(parents=True)
        (self.tools / "a" / "uv-receipt.toml").write_text("not toml")
        good = self.add_tool("b", mise=WITH_TASK)
        with mock.patch.object(refresh, "warn") as warn:
            self.assertEqual(refresh.find_checkouts(self.tools), [good])
        warn.assert_called_once()

    def test_failed_reinstall_warns_and_exits_zero(self):
        checkout = self.add_tool("a", mise=WITH_TASK)
        failed = subprocess.CompletedProcess([], 1)
        with (
            mock.patch.object(refresh, "uv_tool_dir", return_value=self.tools),
            mock.patch.object(refresh.subprocess, "run", return_value=failed) as run,
            mock.patch.object(refresh, "warn") as warn,
        ):
            self.assertEqual(refresh.main(), 0)
        run.assert_called_once_with(["mise", "run", "install:cli"], cwd=checkout, check=False)
        warn.assert_called_once()

    def test_missing_uv_warns_and_exits_zero(self):
        with (
            mock.patch.object(refresh, "uv_tool_dir", side_effect=FileNotFoundError("uv")),
            mock.patch.object(refresh, "warn") as warn,
        ):
            self.assertEqual(refresh.main(), 0)
        warn.assert_called_once()

    def test_topgrade_runs_it_before_the_uv_step(self):
        config = tomllib.loads((REPO_ROOT / "topgrade/topgrade.toml.symlink").read_text())
        self.assertIn(
            "python3 ~/.dotfiles/topgrade/refresh_uv_tools.py", config["pre_commands"].values()
        )


if __name__ == "__main__":
    unittest.main()
