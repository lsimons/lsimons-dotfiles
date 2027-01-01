"""Run the dependency-free JavaScript context-accounting tests in the CI gate."""

import json
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


class ContextBarTests(unittest.TestCase):
    def test_cli_replaces_the_builtin_context_metrics(self):
        config = json.loads((ROOT / "opencode/cli.json.symlink").read_text())
        self.assertEqual(config["plugins"], ["-opencode.prompt.footer", "./plugins/context-bar"])
        self.assertEqual(config["session"]["permissions"], "prompt")
        source = (ROOT / "opencode/plugins/context-bar/tui.tsx").read_text()
        self.assertIn('append: "prompt.footer.status"', source)
        self.assertIn('append: "prompt.footer"', source)
        self.assertNotIn('replace: "prompt.footer"', source)

    def test_installer_links_only_the_context_plugin(self):
        import importlib.util
        import tempfile

        spec = importlib.util.spec_from_file_location("context_bar_install", ROOT / "opencode/install.py")
        installer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(installer)
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            with (
                patch.object(installer.Path, "home", return_value=home),
                patch.dict("os.environ", {"XDG_CONFIG_HOME": str(home / ".config")}),
                patch.object(installer, "is_dry_run", return_value=True),
                patch.object(installer, "render_agents_md"),
                patch.object(installer, "link_or_merge_json"),
                patch.object(installer, "link_file"),
                patch.object(installer, "link_directory") as link,
            ):
                installer.configure_opencode()
            link.assert_any_call(
                home / ".dotfiles/opencode/plugins/context-bar",
                home / ".config/opencode/plugins/context-bar",
            )
            self.assertNotIn(home / ".config/opencode/plugins", [call.args[1] for call in link.call_args_list])

    def test_context_accounting_and_formatting(self):
        node = shutil.which("node")
        self.assertIsNotNone(node, "Node.js 22+ is required for the context-bar tests")
        result = subprocess.run(
            [node, "--test", str(ROOT / "tests/opencode-context-bar.test.mjs")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
