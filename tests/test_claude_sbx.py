"""Tests for the claude-sbx wrapper and its opt-in installer.

The costly mistakes are reusing a sandbox that belongs to another directory,
dropping sbx's own settings (its auth helper and hooks), copying nothing
because the host config is symlinked, and ever reaching Docker's cloud.
"""

import importlib.util
import io
import subprocess
import sys
import tarfile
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
        sandbox = {
            "apiKeyHelper": "echo proxy-managed",
            "permissions": {"defaultMode": "bypassPermissions"},
            "hooks": {"Stop": ["sbx"], "SessionStart": ["sbx"]},
        }
        ours = {"permissions": {"defaultMode": "auto"}, "hooks": {"SessionStart": ["ours"]}}
        merged = wrapper.merge_settings(sandbox, ours)
        self.assertEqual(merged["apiKeyHelper"], "echo proxy-managed")
        self.assertEqual(merged["permissions"], {"defaultMode": "auto"})
        self.assertEqual(merged["hooks"], {"Stop": ["sbx"], "SessionStart": ["sbx", "ours"]})


class ArgsTests(unittest.TestCase):
    def test_passes_claude_args_through(self):
        args, claude_args = wrapper.parse_args(["--yolo", "dir", "--", "--continue"])
        self.assertEqual(args.dirs, ["dir"])
        self.assertEqual(claude_args, ["--dangerously-skip-permissions", "--continue"])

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
