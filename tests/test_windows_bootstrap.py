"""The Windows bootstrap installs the same tools as the topics it mirrors."""

import importlib.util
import json
import re
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "script"))


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class WindowsBootstrapParityTests(unittest.TestCase):
    """windows/ installs the toolbelt, glab and quarto topics' tools too.

    The topic installers do not run on Windows; phase 3 (mise) and the
    Scoop manifest carry the same tools, so a tool added to a topic must
    be added there as well.
    """

    def setUp(self):
        phase3 = (REPO_ROOT / "windows" / "bootstrap-phase3.ps1").read_text()
        tools_block = re.search(r"(?ms)^\$tools = @\((.*?)^\)", phase3).group(1)
        code = "\n".join(
            line
            for line in tools_block.splitlines()
            if not line.lstrip().startswith("#")
        )
        self.mise_tools = {
            re.sub(r"(\[[^\]]*\])?@[^@]*$", "", spec)
            for spec in re.findall(r"'([^']+)'", code)
        }
        scoopfile = json.loads((REPO_ROOT / "windows" / "scoopfile.json").read_text())
        self.scoop_apps = {app["Name"] for app in scoopfile["apps"]}

    def test_every_toolbelt_tool_is_installed_on_windows(self):
        toolbelt = load_module(
            "dotfiles_toolbelt_windows", REPO_ROOT / "toolbelt" / "install.py"
        )
        for _command, spec in toolbelt.MISE_TOOLS:
            with self.subTest(tool=spec):
                self.assertTrue(
                    spec in self.mise_tools or spec in self.scoop_apps,
                    f"{spec} is in neither phase 3's $tools nor scoopfile.json",
                )
        # The toolbelt's platform packages: tokei comes from Scoop, and
        # socat has no Windows build.
        self.assertIn("tokei", self.scoop_apps)

    def test_pandoc_does_not_come_from_mise(self):
        """mise's pandoc on Windows ARM64 is only pandoc.wasm, and mise reports success."""
        self.assertNotIn("pandoc", self.mise_tools)
        self.assertIn("pandoc", self.scoop_apps)

    def test_glab_and_quarto_use_the_debian_mise_specs(self):
        self.assertIn("glab", self.mise_tools)
        self.assertIn("github:quarto-dev/quarto-cli", self.mise_tools)


if __name__ == "__main__":
    unittest.main()
