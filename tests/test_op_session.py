"""Tests for the `op` function (1password/rc.sh) and rex/session_is_local.py.

The costly mistake is sending an approval dialog to a screen nobody is
looking at, which leaves a remote `op read` hanging.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

REX = {"REX_BLOCK": "block:1"}
SSH = {"SSH_CONNECTION": "192.0.2.10 51000 192.0.2.20 22"}


def app(client_id, transport):
    return {
        "client_id": client_id,
        "info": {"kind": "app"},
        "principal": {"transport": transport},
        "connection_state": "connected",
        "session_ids": ["session:1"],
    }


class OpSessionTests(unittest.TestCase):
    def run_op(self, shell, env, owner_transport="unix", rex_fails=False):
        """Source rc.sh in `shell` with stub op and rex, and run `op read ref`."""
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / ".dotfiles").symlink_to(REPO_ROOT)
            (home / "bin").mkdir()
            # The rex stub prints <first argument>.json for `client ls` and `block inspect`.
            (home / "client.json").write_text(json.dumps({"clients": [app("owner", owner_transport)]}))
            (home / "block.json").write_text(json.dumps({"session_id": "session:1", "block": {"owner": "owner"}}))
            stubs = {
                "1password": "true",
                "op": 'echo "${OP_BIOMETRIC_UNLOCK_ENABLED:-token} $OP_ACCOUNT $*"',
                "python3": f'exec "{sys.executable}" "$@"',
                "rex": "exit 1" if rex_fails else 'cat "$HOME/$1.json"',
            }
            for name, body in stubs.items():
                stub = home / "bin" / name
                stub.write_text(f"#!/bin/sh\n{body}\n")
                stub.chmod(0o755)
            result = subprocess.run(
                [
                    shell,
                    "-c",
                    (
                        f". {REPO_ROOT / '1password/rc.sh'}; out=$(OP_ACCOUNT=work op read ref); "
                        'echo "$out ${OP_BIOMETRIC_UNLOCK_ENABLED:-unset}"'
                    ),
                ],
                capture_output=True,
                text=True,
                env={"PATH": f"{home / 'bin'}{os.pathsep}/usr/bin:/bin", "HOME": tmp, **env},
                check=True,
            )
            return result.stdout.strip(), result.stderr

    def each_shell(self):
        for shell in ("bash", "zsh"):
            if shutil.which(shell):
                with self.subTest(shell=shell):
                    yield shell

    def test_used_from_this_machine_asks_the_desktop_app(self):
        # A local Rex app wins over an inherited SSH_CONNECTION, as for `zed`.
        for env in ({}, REX, {**REX, **SSH}):
            for shell in self.each_shell():
                with self.subTest(env=env):
                    self.assertEqual(self.run_op(shell, env)[0], "true work read ref unset")

    def test_used_from_another_machine_keeps_session_tokens(self):
        for env in (SSH, REX):
            for shell in self.each_shell():
                with self.subTest(env=env):
                    out, _ = self.run_op(shell, env, owner_transport="tailscale")
                    self.assertEqual(out, "token work read ref unset")

    def test_says_so_when_rex_cannot_tell(self):
        for shell in self.each_shell():
            out, err = self.run_op(shell, REX, rex_fails=True)
            self.assertEqual(out, "token work read ref unset")
            self.assertIn("assuming a remote session", err)

    def test_an_explicit_setting_wins(self):
        for shell in self.each_shell():
            out, _ = self.run_op(shell, {"OP_BIOMETRIC_UNLOCK_ENABLED": "false"})
            self.assertEqual(out, "false work read ref false")


if __name__ == "__main__":
    unittest.main()
