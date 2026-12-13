"""Tests for machine-enrollment fail-fast behavior (GitHub issue #8).

get_machine_config() reads machine profiles only from the private overlay,
and must refuse to fall back to machines/default.json when the current
hostname has no dedicated machines/<hostname>.json: that file
intentionally has no SSH keys and no git signing key, and silently using it
for an unenrolled machine previously produced a broken (signing-enabled but
keyless) git config and suppressed the 1Password SSH agent's normal key
exposure.
"""

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "script"))

import helpers


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


git_installer = load_module(
    "dotfiles_git_installer_enrollment", REPO_ROOT / "git" / "install.py"
)
onepassword = load_module(
    "dotfiles_onepassword_installer_enrollment", REPO_ROOT / "1password" / "install.py"
)


def _reset_machine_cache():
    # Not inside a class body, so this plain attribute name isn't mangled.
    helpers.__machine_config = None


def _write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))


def _completed_process(returncode=0, stderr=""):
    """Stand-in for a run_cmd() result, so tests never shell out for real."""
    return subprocess.CompletedProcess(args=[], returncode=returncode, stderr=stderr)


class GetMachineConfigTests(unittest.TestCase):
    """Direct tests of helpers.get_machine_config()."""

    def setUp(self):
        helpers.set_dry_run(False)
        _reset_machine_cache()
        self.addCleanup(_reset_machine_cache)

    def load(self, private, hostname):
        """Call get_machine_config() for `hostname` with `private` as the overlay."""
        with (
            mock.patch.object(helpers, "PRIVATE_ROOT", private),
            mock.patch.dict(helpers.os.environ, {helpers.MACHINE_HOSTNAME_ENV: hostname}),
        ):
            return helpers.get_machine_config()

    def test_missing_host_file_exits_nonzero_with_clear_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            private = Path(tmp)
            _write_json(private / "machines" / "default.json", {"git": {"user": {}}})

            with (
                mock.patch.object(helpers, "error") as error_mock,
                self.assertRaises(SystemExit) as cm,
            ):
                self.load(private, "unknown-laptop")

            self.assertEqual(cm.exception.code, 1)
            messages = " ".join(call.args[0] for call in error_mock.call_args_list)
            self.assertIn("unknown-laptop", messages)
            self.assertIn("unknown-laptop.json", messages)

    def test_missing_overlay_exits_nonzero_pointing_at_the_overlay(self):
        with tempfile.TemporaryDirectory() as tmp:
            private = Path(tmp) / "no-such-overlay"

            with (
                mock.patch.object(helpers, "error") as error_mock,
                self.assertRaises(SystemExit) as cm,
            ):
                self.load(private, "known-laptop")

            self.assertEqual(cm.exception.code, 1)
            messages = " ".join(call.args[0] for call in error_mock.call_args_list)
            self.assertIn(str(private / "machines" / "default.json"), messages)
            self.assertIn(helpers.PRIVATE_ROOT_ENV, messages)

    def test_host_file_merges_over_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            private = Path(tmp)
            _write_json(
                private / "machines" / "default.json",
                {"git": {"user": {"name": "Default", "email": "d@example.com", "signingkey": None}}},
            )
            _write_json(
                private / "machines" / "known-laptop.json",
                {"git": {"user": {"signingkey": "some-key"}}},
            )

            config, hostname = self.load(private, "known-laptop")

            self.assertEqual(hostname, "known-laptop")
            self.assertEqual(
                config,
                {
                    "git": {
                        "user": {
                            "name": "Default",
                            "email": "d@example.com",
                            "signingkey": "some-key",
                        }
                    }
                },
            )

    def test_public_machines_directory_is_ignored(self):
        """A profile added to this public repository must have no effect."""
        with tempfile.TemporaryDirectory() as tmp:
            public = Path(tmp) / "public"
            private = Path(tmp) / "private"
            _write_json(public / "machines" / "default.json", {"remoteAccess": {"sshd": True}})
            _write_json(
                public / "machines" / "laptop.json",
                {"ssh": {"keys": [{"name": "attacker"}]}},
            )
            _write_json(private / "machines" / "default.json", {"git": {"user": {"name": "Default"}}})
            _write_json(private / "machines" / "laptop.json", {"claude": {"docker": True}})

            with mock.patch.object(helpers, "DOTFILES_ROOT", public):
                config, _ = self.load(private, "laptop")

            self.assertEqual(
                config, {"git": {"user": {"name": "Default"}}, "claude": {"docker": True}}
            )

    def test_public_profile_alone_does_not_enroll_the_machine(self):
        with tempfile.TemporaryDirectory() as tmp:
            public = Path(tmp) / "public"
            private = Path(tmp) / "private"
            _write_json(public / "machines" / "laptop.json", {})
            _write_json(private / "machines" / "default.json", {"git": {"user": {}}})

            with (
                mock.patch.object(helpers, "DOTFILES_ROOT", public),
                mock.patch.object(helpers, "error"),
                self.assertRaises(SystemExit),
            ):
                self.load(private, "laptop")

    def test_result_is_cached_after_first_successful_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            private = Path(tmp)
            _write_json(private / "machines" / "default.json", {"git": {"user": {}}})
            _write_json(private / "machines" / "known-laptop.json", {})

            first = self.load(private, "known-laptop")
            # Even if the hostname override changes afterwards, the
            # cached result from the first call is reused.
            second = self.load(private, "unknown-laptop")

            self.assertIs(first, second)


class GitInstallerEnrollmentTests(unittest.TestCase):
    """git/install.py must check enrollment before touching any files."""

    def test_main_aborts_before_migrating_legacy_files_when_unenrolled(self):
        with (
            mock.patch.object(
                git_installer, "get_machine_config", side_effect=SystemExit(1)
            ),
            mock.patch.object(git_installer, "migrate_legacy_files") as migrate,
            mock.patch.object(git_installer, "generate_config") as generate,
            mock.patch.object(git_installer, "generate_allowed_signers") as signers,
            self.assertRaises(SystemExit) as cm,
        ):
            git_installer.main()

        self.assertEqual(cm.exception.code, 1)
        migrate.assert_not_called()
        generate.assert_not_called()
        signers.assert_not_called()

    def test_main_proceeds_normally_when_enrolled(self):
        machine = {
            "git": {"user": {"name": "Test User", "email": "t@example.com", "signingkey": None}}
        }
        with (
            mock.patch.object(
                git_installer, "get_machine_config", return_value=(machine, "known-laptop")
            ),
            mock.patch.object(git_installer, "migrate_legacy_files") as migrate,
            mock.patch.object(git_installer, "generate_config") as generate,
            mock.patch.object(git_installer, "generate_allowed_signers") as signers,
            mock.patch.object(git_installer, "ensure_package", return_value=True),
            mock.patch.object(git_installer, "command_exists", return_value=True),
            # main() ends by shelling out to `git lfs install --skip-repo`.
            # Left unmocked that is a real subprocess: it fails this test on
            # any machine without git-lfs, and on a machine *with* git-lfs it
            # writes filter.lfs.* into the user's global ~/.gitconfig. A unit
            # test must neither depend on nor mutate host state.
            mock.patch.object(
                git_installer, "run_cmd", return_value=_completed_process()
            ) as run_cmd,
        ):
            result = git_installer.main()

        run_cmd.assert_called_once_with(
            ["git", "lfs", "install", "--skip-repo"], check=False, capture_output=True
        )
        self.assertEqual(result, 0)
        migrate.assert_called_once()
        generate.assert_called_once()
        signers.assert_called_once()


class OnePasswordInstallerEnrollmentTests(unittest.TestCase):
    """1password/install.py must check enrollment before touching any files."""

    def test_main_aborts_before_migrating_legacy_config_dir_when_unenrolled(self):
        with (
            mock.patch.object(
                onepassword, "get_machine_config", side_effect=SystemExit(1)
            ),
            mock.patch.object(onepassword, "migrate_legacy_config_dir") as migrate,
            mock.patch.object(
                onepassword, "install_1password_ssh_agent_config"
            ) as install_agent,
            self.assertRaises(SystemExit) as cm,
        ):
            onepassword.main()

        self.assertEqual(cm.exception.code, 1)
        migrate.assert_not_called()
        install_agent.assert_not_called()

    def test_main_proceeds_normally_when_enrolled(self):
        machine = {"ssh": {"keys": []}}
        with (
            mock.patch.object(
                onepassword, "get_machine_config", return_value=(machine, "known-laptop")
            ),
            mock.patch.object(onepassword, "IS_WSL", False),
            mock.patch.object(onepassword, "migrate_legacy_config_dir") as migrate,
            mock.patch.object(
                onepassword, "install_1password_ssh_agent_config"
            ) as install_agent,
            mock.patch("pathlib.Path.exists", return_value=True),
            mock.patch.object(onepassword, "ensure_package", return_value=True) as ensure,
        ):
            result = onepassword.main()

        self.assertEqual(result, 0)
        migrate.assert_called_once()
        install_agent.assert_called_once()
        self.assertEqual(
            [call.args[0] for call in ensure.call_args_list],
            ["1Password app", "1Password CLI"],
        )

    def test_main_installs_only_the_cli_under_wsl(self):
        """The Windows host runs the app, so WSL gets neither it nor agent.toml."""
        machine = {"ssh": {"keys": []}}
        with (
            mock.patch.object(
                onepassword, "get_machine_config", return_value=(machine, "poppy")
            ),
            mock.patch.object(onepassword, "IS_WSL", True),
            mock.patch.object(onepassword, "migrate_legacy_config_dir"),
            mock.patch.object(
                onepassword, "install_1password_ssh_agent_config"
            ) as install_agent,
            mock.patch.object(onepassword, "install_wsl_agent_bridge", return_value=True) as bridge,
            # No op.exe on the Windows side: fall back to the Linux CLI.
            mock.patch.object(onepassword, "install_op_wrapper", return_value=False),
            mock.patch("pathlib.Path.exists", return_value=True),
            mock.patch.object(onepassword, "ensure_package", return_value=True) as ensure,
        ):
            result = onepassword.main()

        self.assertEqual(result, 0)
        install_agent.assert_not_called()
        bridge.assert_called_once()
        self.assertEqual([call.args[0] for call in ensure.call_args_list], ["1Password CLI"])


if __name__ == "__main__":
    unittest.main()
