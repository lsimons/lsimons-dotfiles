"""Tests for `claude-litellm` (claude/rc.sh) and the settings file it uses.

The costly mistakes are running against the normal login while believing the
proxy is in use, and changing what plain `claude` does.
"""

import importlib.util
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

spec = importlib.util.spec_from_file_location("claude_install", REPO_ROOT / "claude/install.py")
claude_install = importlib.util.module_from_spec(spec)
spec.loader.exec_module(claude_install)

CREDENTIAL = "print(\"PROVIDER_CREDENTIAL_OP_ACCOUNT='work'\\nPROVIDER_CREDENTIAL_OP_REF='op://Work/x/token'\")\n"


class RcTests(unittest.TestCase):
    def run_rc(self, shell, command, settings=True, credential=CREDENTIAL, op="echo key-$OP_ACCOUNT"):
        """Source rc.sh in `shell` with stub claude, op and provider_credential.py."""
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / ".claude").mkdir()
            if settings:
                (home / ".claude/settings.litellm.json").write_text("{}")
            (home / ".dotfiles/script").mkdir(parents=True)
            (home / ".dotfiles/script/provider_credential.py").write_text(credential)
            (home / "bin").mkdir()
            stubs = {
                "claude": 'echo "token=${ANTHROPIC_AUTH_TOKEN:-none}" "$@"',
                "op": op,
                "python3": f'exec "{sys.executable}" "$@"',
            }
            for name, body in stubs.items():
                stub = home / "bin" / name
                stub.write_text(f"#!/bin/sh\n{body}\n")
                stub.chmod(0o755)
            result = subprocess.run(
                # A `claude` function, as claude-docker/rc.sh defines, must not be used.
                [shell, "-c", f"claude() {{ echo docker; }}; . {REPO_ROOT / 'claude/rc.sh'}; {command}"],
                capture_output=True,
                text=True,
                env={"PATH": f"{home / 'bin'}:/usr/bin:/bin", "HOME": tmp},
                check=False,
            )
            return result.returncode, result.stdout.strip().replace(tmp, "~")

    def each_shell(self):
        for shell in ("bash", "zsh"):
            if shutil.which(shell):
                with self.subTest(shell=shell):
                    yield shell

    def test_runs_host_claude_with_the_proxy_settings_and_key(self):
        for shell in self.each_shell():
            self.assertEqual(
                self.run_rc(shell, "claude-litellm -p 'hi there'"),
                (0, "token=key-work --settings ~/.claude/settings.litellm.json -p hi there"),
            )

    def test_key_does_not_stay_in_the_shell(self):
        for shell in self.each_shell():
            _, out = self.run_rc(shell, "claude-litellm >/dev/null; command claude")
            self.assertEqual(out, "token=none")

    def test_fails_closed(self):
        cases = {
            "no settings": {"settings": False},
            "no credential config": {"credential": "raise SystemExit(1)\n"},
            "op fails": {"op": "exit 1"},
            "empty key": {"op": "true"},
        }
        for shell in self.each_shell():
            for name, kwargs in cases.items():
                with self.subTest(case=name):
                    code, out = self.run_rc(shell, "claude-litellm", **kwargs)
                    self.assertNotEqual(code, 0)
                    self.assertEqual(out, "")


class LinkSettingsTests(unittest.TestCase):
    def test_links_the_overlay_file_only_when_there_is_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            overlay = Path(tmp) / "overlay.json"
            overlay.write_text("{}")
            target = Path(tmp) / "settings.litellm.json"
            for source, expected in ((None, False), (overlay, True)):
                with mock.patch.object(claude_install, "private_overlay", return_value=source):
                    claude_install.link_litellm_settings(Path(tmp))
                self.assertIs(target.is_symlink(), expected)
            self.assertTrue(os.path.samefile(target, overlay))


if __name__ == "__main__":
    unittest.main()
