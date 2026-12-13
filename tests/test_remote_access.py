"""Tests for the opt-in remote-access topics (sshd, wayvnc, rex) and the
`remoteAccess` machine-config block that gates them.

The costly mistakes here are all lock-outs or surprise exposure: turning
off password login before a key is authorized, running the host topics
on a machine that never asked for them, a typo in the machine config
silently disabling the gate, wayvnc listening anywhere but the tailnet,
and wayvnc's login lockout going missing. So that is what these cover.
"""

import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "script"))

import check
import helpers


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sshd = load_module("dotfiles_sshd", REPO_ROOT / "sshd" / "install.py")
wayvnc = load_module("dotfiles_wayvnc", REPO_ROOT / "wayvnc" / "install.py")
rex = load_module("dotfiles_rex", REPO_ROOT / "rex" / "install.py")

KEY_A = "ssh-ed25519 AAAAexampleA a@example"
KEY_B = "ssh-ed25519 AAAAexampleB b@example"


class RemoteAccessSchemaTests(unittest.TestCase):
    def test_accepts_the_snow_shaped_block(self):
        errors = check.validate_machine_data(
            {
                "remoteAccess": {
                    "allowFrom": "192.168.2.0/24",
                    "rex": True,
                    "sshd": True,
                    "wayvnc": True,
                }
            },
            "machine.json",
        )
        self.assertEqual(errors, [])

    def test_rejects_stringly_typed_flags_and_unknown_keys(self):
        errors = check.validate_machine_data(
            {"remoteAccess": {"sshd": "yes", "sunshine": True}}, "machine.json"
        )
        self.assertIn("machine.json:$.remoteAccess.sshd: must be a bool", errors)
        self.assertIn("machine.json:$.remoteAccess.sunshine: unknown key", errors)


KEY_C = "ssh-ed25519 AAAAexampleC c@example"
OK = mock.Mock(returncode=0, stderr="", stdout="")


class GateTests(unittest.TestCase):
    def test_sshd_skips_when_not_enabled(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            sshd, "parse_dry_run"
        ), mock.patch.object(sshd, "get_remote_access_config", return_value={}), mock.patch.object(
            sshd, "config_public_keys", return_value=([], [])
        ), mock.patch.multiple(
            sshd,
            HARDENING_PATH=Path(tmp) / "missing.conf",
            AUTHORIZED_KEYS=Path(tmp) / "authorized_keys",
        ), mock.patch.object(sshd, "install_server") as install, mock.patch.object(
            sshd, "stop_server"
        ) as stop, mock.patch.object(sshd, "ufw_remove_stale") as remove:
            self.assertEqual(sshd.main(), 0)
        install.assert_not_called()
        stop.assert_not_called()
        remove.assert_not_called()

    def test_wayvnc_skips_when_not_enabled(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            wayvnc, "parse_dry_run"
        ), mock.patch.object(
            wayvnc, "get_remote_access_config", return_value={"sshd": True}
        ), mock.patch.object(wayvnc, "UNIT_PATH", Path(tmp) / "wayvnc.service"), mock.patch.object(
            wayvnc, "install_wayvnc"
        ) as install, mock.patch.object(wayvnc, "systemctl_disable") as disable:
            self.assertEqual(wayvnc.main(), 0)
        install.assert_not_called()
        disable.assert_not_called()


class RenderAuthorizedKeysTests(unittest.TestCase):
    """The managed block is the machine config's; the rest is the user's."""

    def block(self, *keys):
        return [sshd.BLOCK_BEGIN, *keys, sshd.BLOCK_END]

    def test_adds_a_block_and_keeps_manual_lines(self):
        text = sshd.render_authorized_keys(f"# by hand\n{KEY_C}\n", [KEY_A], [KEY_A])
        self.assertEqual(text.splitlines(), ["# by hand", KEY_C, *self.block(KEY_A)])

    def test_is_stable_on_rerun(self):
        once = sshd.render_authorized_keys(f"{KEY_C}\n", [KEY_A], [KEY_A])
        self.assertEqual(sshd.render_authorized_keys(once, [KEY_A], [KEY_A]), once)

    def test_a_key_set_to_auth_false_is_removed(self):
        before = sshd.render_authorized_keys("", [KEY_A, KEY_B], [KEY_A, KEY_B])
        after = sshd.render_authorized_keys(before, [KEY_A], [KEY_A, KEY_B])
        self.assertEqual(after.splitlines(), self.block(KEY_A))

    def test_a_key_dropped_from_the_config_is_removed(self):
        before = sshd.render_authorized_keys(f"{KEY_C}\n", [KEY_A, KEY_B], [KEY_A, KEY_B])
        after = sshd.render_authorized_keys(before, [KEY_A], [KEY_A])
        self.assertEqual(after.splitlines(), [KEY_C, *self.block(KEY_A)])

    def test_config_keys_appended_before_the_block_existed_move_into_it(self):
        # The old installer appended keys bare; a revoked one must not
        # survive outside the block, with or without its comment.
        legacy = f"{KEY_C}\n{KEY_A}\nno-pty {KEY_B.rsplit(' ', 1)[0]} other-comment\n"
        text = sshd.render_authorized_keys(legacy, [KEY_A], [KEY_A, KEY_B])
        self.assertEqual(text.splitlines(), [KEY_C, *self.block(KEY_A)])

    def test_no_authorized_keys_means_no_block(self):
        before = sshd.render_authorized_keys(f"{KEY_C}\n", [KEY_A], [KEY_A])
        self.assertEqual(sshd.render_authorized_keys(before, [], [KEY_A]), f"{KEY_C}\n")

    def test_an_unterminated_block_is_refused(self):
        with self.assertRaises(ValueError):
            sshd.render_authorized_keys(f"{sshd.BLOCK_BEGIN}\n{KEY_A}\n", [KEY_A], [KEY_A])
        with self.assertRaises(ValueError):
            sshd.render_authorized_keys(f"{sshd.BLOCK_END}\n", [KEY_A], [KEY_A])


class AuthorizedKeysTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        ssh_dir = Path(self.tmp.name) / ".ssh"
        self.path = ssh_dir / "authorized_keys"
        patcher = mock.patch.multiple(
            sshd, SSH_CONFIG_DIR=ssh_dir, AUTHORIZED_KEYS=self.path
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        helpers.set_dry_run(False)

    def test_only_auth_keys_are_selected_and_all_are_known(self):
        with mock.patch.object(
            sshd,
            "get_machine_ssh_config",
            return_value={
                "keys": [
                    {"public_key": KEY_A, "auth": True},
                    {"public_key": KEY_B, "auth": False},
                    {"name": "no-public-key", "auth": True},
                ]
            },
        ):
            self.assertEqual(sshd.config_public_keys(), ([KEY_A], [KEY_A, KEY_B]))
            self.assertEqual(sshd.authorized_public_keys(), [KEY_A])

    def test_writes_0600_and_counts_every_key(self):
        self.path.parent.mkdir()
        self.path.write_text(f"# by hand\n{KEY_C}\n{KEY_B}\n")
        self.assertEqual(sshd.install_authorized_keys([KEY_A], [KEY_A, KEY_B]), 2)
        self.assertEqual(sshd.install_authorized_keys([KEY_A], [KEY_A, KEY_B]), 2)
        self.assertEqual(
            self.path.read_text().splitlines(),
            ["# by hand", KEY_C, sshd.BLOCK_BEGIN, KEY_A, sshd.BLOCK_END],
        )
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_bad_markers_fail_without_writing(self):
        self.path.parent.mkdir()
        self.path.write_text(f"{sshd.BLOCK_BEGIN}\n{KEY_A}\n")
        self.assertIsNone(sshd.install_authorized_keys([KEY_A], [KEY_A]))
        self.assertEqual(self.path.read_text(), f"{sshd.BLOCK_BEGIN}\n{KEY_A}\n")

    def test_dry_run_writes_nothing(self):
        helpers.set_dry_run(True)
        self.addCleanup(helpers.set_dry_run, False)
        self.assertEqual(sshd.install_authorized_keys([KEY_A], [KEY_A]), 1)
        self.assertFalse(self.path.exists())


class HardeningGapsTests(unittest.TestCase):
    def test_hardened_output_has_no_gaps(self):
        output = (
            "port 22\npasswordauthentication no\nkbdinteractiveauthentication no\n"
            "permitrootlogin no\n"
        )
        self.assertEqual(sshd.hardening_gaps(output), [])

    def test_a_config_without_the_include_shows_up(self):
        # What sshd -T prints when sshd_config never reads sshd_config.d.
        output = (
            "passwordauthentication yes\nkbdinteractiveauthentication no\n"
            "permitrootlogin prohibit-password\n"
        )
        self.assertEqual(
            sshd.hardening_gaps(output),
            ["passwordauthentication=yes", "permitrootlogin=prohibit-password"],
        )

    def test_a_missing_setting_is_a_gap(self):
        self.assertEqual(
            sshd.hardening_gaps("passwordauthentication no\npermitrootlogin no\n"),
            ["kbdinteractiveauthentication=unset"],
        )


class LinuxSshdTests(unittest.TestCase):
    """Order and failure handling of the Linux install: the snippet is in
    place before the server can start, and any doubt stops the server."""

    def setUp(self):
        helpers.set_dry_run(False)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.snippet = Path(tmp.name) / "10-lsimons-dotfiles.conf"
        patcher = mock.patch.multiple(sshd, IS_MACOS=False, HARDENING_PATH=self.snippet)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_linux(self, key_count=1, written=True, steps=None):
        steps = steps or {}
        calls = mock.Mock()

        def write(path, content):
            if written:
                self.snippet.write_text(content)
            return written

        calls.sudo_write_file.side_effect = write
        for name in ("install_server", "check_config", "systemctl_enable", "reload_server",
                     "verify_hardening", "ufw_allow", "ufw_remove_stale"):
            getattr(calls, name).return_value = steps.get(name, True)
        patches = [
            mock.patch.object(sshd, "install_authorized_keys", return_value=key_count),
            mock.patch.object(sshd, "stop_server", calls.stop_server),
        ] + [
            mock.patch.object(sshd, name, getattr(calls, name))
            for name in ("sudo_write_file", "install_server", "check_config", "systemctl_enable",
                         "reload_server", "verify_hardening", "ufw_allow", "ufw_remove_stale")
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        result = sshd.configure_linux({"sshd": True, "allowFrom": "192.0.2.0/24"}, [KEY_A], [KEY_A])
        return result, [call[0] for call in calls.mock_calls]

    def test_snippet_is_written_before_the_server_is_installed_or_started(self):
        result, order = self.run_linux()
        self.assertEqual(result, 0)
        self.assertEqual(
            order,
            ["sudo_write_file", "install_server", "systemctl_enable", "check_config",
             "reload_server", "verify_hardening", "ufw_allow", "ufw_remove_stale"],
        )

    def test_a_failed_snippet_write_stops_the_server_and_installs_nothing(self):
        result, order = self.run_linux(written=False)
        self.assertEqual(result, 1)
        self.assertEqual(order, ["sudo_write_file", "stop_server"])

    def test_an_invalid_config_stops_the_server(self):
        result, order = self.run_linux(steps={"check_config": False})
        self.assertEqual(result, 1)
        self.assertEqual(order[-1], "stop_server")
        self.assertNotIn("reload_server", order)

    def test_hardening_not_in_effect_stops_the_server_and_opens_no_port(self):
        result, order = self.run_linux(steps={"verify_hardening": False})
        self.assertEqual(result, 1)
        self.assertEqual(order[-1], "stop_server")
        self.assertNotIn("ufw_allow", order)

    def test_without_a_key_password_login_stays_on_and_nothing_is_verified(self):
        result, order = self.run_linux(key_count=0)
        self.assertEqual(result, 0)
        self.assertNotIn("sudo_write_file", order)
        self.assertNotIn("verify_hardening", order)

    def test_reload_only_when_the_snippet_changed(self):
        self.snippet.write_text(sshd.HARDENING)
        with mock.patch.object(sshd, "sudo_write_file", return_value=False):
            self.assertEqual(sshd.write_hardening(1), (True, False))

    def test_verify_reads_sshd_t(self):
        hardened = mock.Mock(
            returncode=0, stderr="",
            stdout="passwordauthentication no\nkbdinteractiveauthentication no\npermitrootlogin no\n",
        )
        with mock.patch.object(sshd, "run_cmd", return_value=hardened) as run:
            self.assertTrue(sshd.verify_hardening())
        self.assertEqual(run.call_args.args[0], ["sudo", "sshd", "-T"])
        not_included = mock.Mock(returncode=0, stderr="", stdout="passwordauthentication yes\n")
        with mock.patch.object(sshd, "run_cmd", return_value=not_included):
            self.assertFalse(sshd.verify_hardening())
        with mock.patch.object(sshd, "run_cmd", return_value=mock.Mock(returncode=255, stderr="x")):
            self.assertFalse(sshd.verify_hardening())

    def test_stop_server_disables_only_units_that_are_on(self):
        def systemctl(cmd, **kwargs):
            on = cmd[-1] == sshd.UNIT and cmd[1] == "is-active"
            return mock.Mock(returncode=0 if on else 3)

        with mock.patch.object(sshd, "IS_DEBIAN", True), mock.patch.object(
            sshd, "run_cmd", side_effect=systemctl
        ), mock.patch.object(sshd, "systemctl_disable", return_value=True) as disable:
            self.assertTrue(sshd.stop_server())
        disable.assert_called_once_with(sshd.UNIT)


class SshdTeardownTests(unittest.TestCase):
    """Turning remoteAccess.sshd off undoes what an enabled run did."""

    def setUp(self):
        helpers.set_dry_run(False)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.snippet = Path(tmp.name) / "10-lsimons-dotfiles.conf"
        self.keys = Path(tmp.name) / ".ssh" / "authorized_keys"
        patcher = mock.patch.multiple(
            sshd, IS_MACOS=False, HARDENING_PATH=self.snippet,
            AUTHORIZED_KEYS=self.keys, SSH_CONFIG_DIR=self.keys.parent,
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_main(self):
        with mock.patch.object(sshd, "parse_dry_run"), mock.patch.object(
            sshd, "get_remote_access_config", return_value={"rex": True}
        ), mock.patch.object(
            sshd, "config_public_keys", return_value=([KEY_A], [KEY_A])
        ), mock.patch.object(sshd, "stop_server", return_value=True) as stop, mock.patch.object(
            sshd, "ufw_remove_stale", return_value=True
        ) as remove:
            self.assertEqual(sshd.main(), 0)
        return stop, remove

    def test_stops_the_server_and_deletes_its_ufw_rules(self):
        self.snippet.write_text(sshd.HARDENING)
        stop, remove = self.run_main()
        stop.assert_called_once_with()
        remove.assert_called_once_with(22, "tcp", "ssh", wanted=False)

    def test_empties_the_managed_block_and_keeps_manual_keys(self):
        self.keys.parent.mkdir()
        self.keys.write_text(f"{KEY_C}\n{sshd.BLOCK_BEGIN}\n{KEY_A}\n{sshd.BLOCK_END}\n")
        self.run_main()
        self.assertEqual(self.keys.read_text(), f"{KEY_C}\n")

    def test_leaves_a_machine_it_never_set_up_alone(self):
        self.keys.parent.mkdir()
        self.keys.write_text(f"{KEY_A}\n")
        stop, remove = self.run_main()
        stop.assert_not_called()
        remove.assert_not_called()
        self.assertEqual(self.keys.read_text(), f"{KEY_A}\n")


class MacosTests(unittest.TestCase):
    """On macOS the topic authorizes keys and stops there: turning the
    server on, the system sshd_config and the firewall are the user's."""

    def run_main(self, remote_login):
        with mock.patch.object(sshd, "parse_dry_run"), mock.patch.object(
            sshd, "get_remote_access_config", return_value={"sshd": True}
        ), mock.patch.object(sshd, "IS_MACOS", True), mock.patch.object(
            sshd, "config_public_keys", return_value=([KEY_A], [KEY_A, KEY_B])
        ), mock.patch.object(
            sshd, "install_authorized_keys", return_value=1
        ) as keys, mock.patch.object(
            sshd, "run_cmd", return_value=mock.Mock(returncode=0 if remote_login else 113)
        ) as run, mock.patch.object(sshd, "install_server") as server, mock.patch.object(
            sshd, "systemctl_enable"
        ) as enable, mock.patch.object(
            sshd, "harden_macos", return_value=True
        ) as harden, mock.patch.object(sshd, "ufw_allow") as allow:
            self.assertEqual(sshd.main(), 0)
        keys.assert_called_once_with([KEY_A], [KEY_A, KEY_B])
        harden.assert_called_once_with(1)
        for untouched in (server, enable, allow):
            untouched.assert_not_called()
        return run

    def test_hardening_writes_the_snippet_and_reloads_nothing(self):
        helpers.set_dry_run(False)
        with tempfile.TemporaryDirectory() as tmp:
            snippet = Path(tmp) / "10-lsimons-dotfiles.conf"

            def write(path, content):
                snippet.write_text(content)
                return True

            with mock.patch.object(sshd, "IS_MACOS", True), mock.patch.object(
                sshd, "HARDENING_PATH", snippet
            ), mock.patch.object(sshd, "sudo_write_file", side_effect=write), mock.patch.object(
                sshd, "verify_hardening", return_value=True
            ) as verify, mock.patch.object(sshd, "reload_server") as reload:
                self.assertTrue(sshd.harden_macos(1))
            self.assertIn("PasswordAuthentication no", snippet.read_text())
        verify.assert_called_once_with()
        reload.assert_not_called()

    def test_hardening_fails_when_the_snippet_could_not_be_written(self):
        helpers.set_dry_run(False)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            sshd, "IS_MACOS", True
        ), mock.patch.object(sshd, "HARDENING_PATH", Path(tmp) / "missing.conf"), mock.patch.object(
            sshd, "sudo_write_file", return_value=False
        ):
            self.assertFalse(sshd.harden_macos(1))

    def test_sshd_t_unavailable_before_remote_login_is_only_a_warning(self):
        helpers.set_dry_run(False)
        with mock.patch.object(sshd, "IS_MACOS", True), mock.patch.object(
            sshd, "run_cmd", return_value=mock.Mock(returncode=1, stderr="no hostkeys")
        ):
            self.assertTrue(sshd.verify_hardening())

    def test_only_authorizes_keys_and_reads_remote_login(self):
        run = self.run_main(remote_login=True)
        self.assertEqual(
            [call.args[0] for call in run.call_args_list],
            [["launchctl", "print", "system/com.openssh.sshd"]],
        )

    def test_remote_login_off_is_reported_not_changed(self):
        run = self.run_main(remote_login=False)
        self.assertEqual(len(run.call_args_list), 1)
        self.assertEqual(run.call_args.args[0][:2], ["launchctl", "print"])


SHOW_ADDED = """\
Added user rules (see 'ufw status' for running firewall):
ufw allow 22/tcp comment 'ssh'
ufw allow from 192.0.2.0/24 to any port 22 proto tcp comment 'ssh'
ufw allow from 198.51.100.0/25 to any port 22 proto tcp comment 'ssh'
ufw allow from 203.0.113.7 to any port 22 proto tcp comment 'my own'
ufw allow from 100.64.0.0/10 to any port 5900 proto tcp comment 'wayvnc'
ufw allow in on tailscale0 from 100.64.0.0/10 to any port 5900 proto tcp comment 'wayvnc'
ufw allow 80/tcp
"""


class UfwRuleTests(unittest.TestCase):
    def test_rule_args_always_name_a_destination(self):
        self.assertEqual(
            helpers.ufw_rule_args(22, "tcp", "ssh"),
            ["allow", "to", "any", "port", "22", "proto", "tcp", "comment", "ssh"],
        )
        self.assertEqual(
            helpers.ufw_rule_args(5900, "tcp", "wayvnc", "100.64.0.0/10", "tailscale0"),
            ["allow", "in", "on", "tailscale0", "from", "100.64.0.0/10",
             "to", "any", "port", "5900", "proto", "tcp", "comment", "wayvnc"],
        )

    def test_parses_simple_and_full_forms(self):
        simple = helpers.parse_ufw_rule("ufw allow 22/tcp comment 'ssh'")
        self.assertEqual(
            (simple["port"], simple["proto"], simple["from"], simple["comment"], simple["args"]),
            ("22", "tcp", "any", "ssh", ["allow", "22/tcp"]),
        )
        full = helpers.parse_ufw_rule(
            "ufw allow in on tailscale0 from 100.64.0.0/10 to any port 5900 proto tcp comment 'wayvnc'"
        )
        self.assertEqual(
            (full["interface"], full["from"], full["port"], full["proto"], full["comment"]),
            ("tailscale0", "100.64.0.0/10", "5900", "tcp", "wayvnc"),
        )
        self.assertIsNone(helpers.parse_ufw_rule("Added user rules (see 'ufw status'):"))

    def test_a_source_port_is_not_the_service_port(self):
        rule = helpers.parse_ufw_rule("ufw allow from 192.0.2.1 port 22 to any port 80 proto tcp")
        self.assertEqual(rule["port"], "80")

    def stale(self, *args, **kwargs):
        return [" ".join(rule["args"]) for rule in helpers.stale_ufw_rules(SHOW_ADDED, *args, **kwargs)]

    def test_narrowing_allow_from_makes_the_wider_rules_stale(self):
        self.assertEqual(
            self.stale(22, "tcp", "ssh", from_cidr="192.0.2.0/24"),
            ["allow 22/tcp", "allow from 198.51.100.0/25 to any port 22 proto tcp"],
        )

    def test_rules_with_another_comment_are_never_touched(self):
        stale = self.stale(22, "tcp", "ssh", wanted=False)
        self.assertEqual(len(stale), 3)
        self.assertFalse(any("203.0.113.7" in rule for rule in stale))

    def test_wayvnc_rule_without_the_interface_is_stale(self):
        self.assertEqual(
            self.stale(5900, "tcp", "wayvnc", from_cidr="100.64.0.0/10", interface="tailscale0"),
            ["allow from 100.64.0.0/10 to any port 5900 proto tcp"],
        )

    def test_remove_stale_deletes_by_rule(self):
        helpers.set_dry_run(False)
        show = mock.Mock(returncode=0, stderr="", stdout=SHOW_ADDED)
        with mock.patch.object(helpers, "command_exists", return_value=True), mock.patch.object(
            helpers, "run_cmd", side_effect=[show, OK]
        ) as run:
            self.assertTrue(
                helpers.ufw_remove_stale(5900, "tcp", "wayvnc", "100.64.0.0/10", "tailscale0")
            )
        self.assertEqual(
            run.call_args.args[0],
            ["sudo", "ufw", "--force", "delete", "allow", "from", "100.64.0.0/10",
             "to", "any", "port", "5900", "proto", "tcp"],
        )

    def test_remove_stale_is_a_no_op_without_ufw(self):
        with mock.patch.object(helpers, "command_exists", return_value=False), mock.patch.object(
            helpers, "run_cmd"
        ) as run:
            self.assertTrue(helpers.ufw_remove_stale(22, "tcp", "ssh", wanted=False))
        run.assert_not_called()


class WayvncTests(unittest.TestCase):
    def test_unit_binds_to_the_tailscale_address_only(self):
        exec_start = next(
            line for line in wayvnc.UNIT.splitlines() if line.startswith("ExecStart=")
        )
        self.assertIn('"$$(tailscale ip -4)"', exec_start)
        self.assertIn(f'exec wayvnc "$$addr" {wayvnc.PORT}', exec_start)
        # systemd would expand a single $addr itself, to nothing.
        self.assertNotRegex(exec_start, r"(?<!\$)\$addr")
        self.assertIn("WantedBy=graphical-session.target", wayvnc.UNIT)

    def run_start_script(self, address):
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp)
            (bin_dir / "tailscale").write_text(f"#!/bin/sh\nprintf '%s' '{address}'\n")
            (bin_dir / "wayvnc").write_text('#!/bin/sh\necho "listening on [$1]:$2"\n')
            for tool in ("tailscale", "wayvnc"):
                (bin_dir / tool).chmod(0o755)
            return subprocess.run(
                ["/bin/sh", "-c", wayvnc.START_SCRIPT_SH],
                capture_output=True, text=True, check=False,
                env={"PATH": f"{bin_dir}:/usr/bin:/bin"},
            )

    def test_start_script_binds_the_tailnet_address(self):
        result = self.run_start_script("100.101.102.103")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.strip(), f"listening on [100.101.102.103]:{wayvnc.PORT}")

    def test_start_script_refuses_an_empty_address(self):
        result = self.run_start_script("")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertIn("no Tailscale IPv4 address", result.stderr)

    def test_firewall_rule_is_scoped_to_the_tailnet_interface(self):
        with mock.patch.object(wayvnc, "parse_dry_run"), mock.patch.object(
            wayvnc, "get_remote_access_config", return_value={"wayvnc": True}
        ), mock.patch.object(wayvnc, "IS_ARCH", True), mock.patch.object(
            wayvnc, "install_wayvnc", return_value=True
        ), mock.patch.object(wayvnc, "install_pam", return_value=True), mock.patch.object(
            wayvnc, "install_config", return_value=(True, False)
        ), mock.patch.object(wayvnc, "install_unit", return_value=True), mock.patch.object(
            wayvnc, "systemctl_enable", return_value=True
        ), mock.patch.object(wayvnc, "ufw_allow", return_value=True) as allow, mock.patch.object(
            wayvnc, "ufw_remove_stale", return_value=True
        ) as remove:
            self.assertEqual(wayvnc.main(), 0)
        expected = {"from_cidr": "100.64.0.0/10", "interface": "tailscale0"}
        allow.assert_called_once_with(5900, "tcp", "wayvnc", **expected)
        remove.assert_called_once_with(5900, "tcp", "wayvnc", **expected)

    def test_turning_it_off_stops_the_unit_and_closes_the_port(self):
        helpers.set_dry_run(False)
        with tempfile.TemporaryDirectory() as tmp:
            unit_path = Path(tmp) / "wayvnc.service"
            unit_path.write_text(wayvnc.UNIT)
            with mock.patch.object(wayvnc, "parse_dry_run"), mock.patch.object(
                wayvnc, "get_remote_access_config", return_value={}
            ), mock.patch.object(wayvnc, "UNIT_PATH", unit_path), mock.patch.object(
                wayvnc, "systemctl_disable", return_value=True
            ) as disable, mock.patch.object(wayvnc, "run_cmd", return_value=OK), mock.patch.object(
                wayvnc, "ufw_remove_stale", return_value=True
            ) as remove:
                self.assertEqual(wayvnc.main(), 0)
            self.assertFalse(unit_path.exists())
        disable.assert_called_once_with("wayvnc.service", user=True)
        remove.assert_called_once_with(5900, "tcp", "wayvnc", wanted=False)

    def test_unit_is_rewritten_only_when_it_differs(self):
        helpers.set_dry_run(False)
        with tempfile.TemporaryDirectory() as tmp:
            unit_path = Path(tmp) / "wayvnc.service"
            ok = mock.Mock(returncode=0, stderr="")
            with mock.patch.object(wayvnc, "UNIT_PATH", unit_path), mock.patch.object(
                wayvnc, "run_cmd", return_value=ok
            ) as run:
                self.assertTrue(wayvnc.install_unit())
                self.assertTrue(wayvnc.install_unit())
            self.assertEqual(unit_path.read_text(), wayvnc.UNIT)
        run.assert_called_once()

    def test_config_requires_a_pam_login(self):
        lines = wayvnc.CONFIG.splitlines()
        self.assertIn("enable_auth=true", lines)
        self.assertIn("enable_pam=true", lines)
        self.assertIn(f"rsa_private_key_file={wayvnc.RSA_KEY_PATH}", lines)
        self.assertNotIn("relax_encryption=true", lines)

    def test_pam_locks_out_after_three_failures_in_a_private_tally(self):
        faillock = [line for line in wayvnc.PAM.splitlines() if "pam_faillock.so" in line]
        self.assertEqual(
            [line.split()[3] for line in faillock], ["preauth", "authfail", "authsucc"]
        )
        for line in faillock:
            self.assertIn("deny=3", line)
            self.assertIn("unlock_time=600", line)
            self.assertIn(f"dir={wayvnc.FAILLOCK_DIR}", line)
        self.assertNotIn("/run/faillock", wayvnc.PAM)

    def test_pacman_hook_restores_the_pam_file_after_upgrades(self):
        hook = wayvnc.PACMAN_HOOK
        self.assertIn("Operation = Upgrade", hook)
        self.assertIn("Target = wayvnc", hook)
        self.assertIn(f"{wayvnc.PAM_MASTER_PATH} {wayvnc.PAM_PATH}", hook)
        self.assertFalse(str(wayvnc.PAM_MASTER_PATH).startswith("/etc/pam.d/"))

    def test_config_change_restarts_wayvnc_and_rerun_does_not(self):
        helpers.set_dry_run(False)
        with tempfile.TemporaryDirectory() as tmp:
            config_dir = Path(tmp) / "wayvnc"
            key = config_dir / "rsa_key.pem"

            def keygen(cmd, **kwargs):
                key.write_text("key")
                return mock.Mock(returncode=0, stderr="")

            with mock.patch.object(wayvnc, "CONFIG_DIR", config_dir), mock.patch.object(
                wayvnc, "CONFIG_PATH", config_dir / "config"
            ), mock.patch.object(wayvnc, "RSA_KEY_PATH", key), mock.patch.object(
                wayvnc, "run_cmd", side_effect=keygen
            ) as run:
                self.assertEqual(wayvnc.install_config(), (True, True))
                self.assertEqual(wayvnc.install_config(), (True, False))
            run.assert_called_once()
            self.assertEqual((config_dir / "config").read_text(), wayvnc.CONFIG)
            self.assertEqual(key.stat().st_mode & 0o777, 0o600)


class RexTests(unittest.TestCase):
    """Rex on the tailnet is remote shell access: it must follow the
    machine's opt-in, and the installer must never restart the server
    (that ends every session, maybe the one running the install)."""

    def setUp(self):
        helpers.set_dry_run(False)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.drop_in = Path(self.tmp.name) / "rex.service.d" / "tailscale.conf"
        self.ok = mock.Mock(returncode=0, stderr="", stdout="")

    def run_main(self, remote):
        with mock.patch.object(rex, "parse_dry_run"), mock.patch.object(
            rex, "is_omarchy", return_value=True
        ), mock.patch.object(rex, "trust_signing_key", return_value=True), mock.patch.object(
            rex, "configure_repo", return_value=True
        ), mock.patch.object(rex, "ensure_package", return_value=True), mock.patch.object(
            rex, "enable_linger", return_value=True
        ), mock.patch.object(rex, "systemctl_enable", return_value=True) as enable, mock.patch.object(
            rex, "get_remote_access_config", return_value=remote
        ), mock.patch.object(rex, "get_short_hostname", return_value="host"), mock.patch.object(
            rex, "DROP_IN_PATH", self.drop_in
        ), mock.patch.object(rex, "run_cmd", return_value=self.ok) as run:
            self.assertEqual(rex.main(), 0)
        return enable, run

    def test_drop_in_serves_on_the_tailnet_when_enabled(self):
        self.run_main({"rex": True})
        exec_starts = [
            line for line in self.drop_in.read_text().splitlines() if line.startswith("ExecStart=")
        ]
        self.assertEqual(exec_starts[0], "ExecStart=")
        self.assertIn("--tailscale --tailscale-hostname host-rex", exec_starts[1])
        self.assertNotIn("--listen", exec_starts[1])

    def test_drop_in_is_removed_when_not_enabled(self):
        self.drop_in.parent.mkdir(parents=True)
        self.drop_in.write_text("stale")
        self.run_main({"sshd": True})
        self.assertFalse(self.drop_in.exists())

    def test_enables_both_units_and_never_restarts(self):
        enable, run = self.run_main({"rex": True})
        self.assertEqual([c.args[0] for c in enable.call_args_list], ["rex.socket", "rex.service"])
        for call in run.call_args_list:
            self.assertNotIn("restart", call.args[0])

    def test_skips_where_neither_omarchy_nor_debian(self):
        with mock.patch.object(rex, "parse_dry_run"), mock.patch.object(
            rex, "is_omarchy", return_value=False
        ), mock.patch.object(rex, "IS_DEBIAN", False), mock.patch.object(
            rex, "trust_signing_key"
        ) as trust, mock.patch.object(rex, "configure_apt_repo") as apt:
            self.assertEqual(rex.main(), 0)
        trust.assert_not_called()
        apt.assert_not_called()

    def test_debian_uses_the_apt_repo(self):
        with mock.patch.object(rex, "parse_dry_run"), mock.patch.object(
            rex, "is_omarchy", return_value=False
        ), mock.patch.object(rex, "IS_DEBIAN", True), mock.patch.object(
            rex, "configure_apt_repo", return_value=True
        ) as apt, mock.patch.object(rex, "trust_signing_key") as trust, mock.patch.object(
            rex, "ensure_package", return_value=True
        ) as pkg, mock.patch.object(rex, "enable_linger", return_value=True), mock.patch.object(
            rex, "systemctl_enable", return_value=True
        ), mock.patch.object(rex, "get_remote_access_config", return_value={}), mock.patch.object(
            rex, "DROP_IN_PATH", self.drop_in
        ):
            self.assertEqual(rex.main(), 0)
        apt.assert_called_once()
        trust.assert_not_called()
        self.assertEqual(pkg.call_args.kwargs["apt"], "rex")

    def test_apt_pin_prefers_superlogical_and_blocks_other_rex(self):
        content = rex.APT_PREFERENCES_CONTENT
        self.assertLess(content.index("origin pkgs.superlogical.com"), content.index("release *"))
        self.assertIn("Pin-Priority: 1001", content)
        self.assertIn("Pin-Priority: -1", content)

    def test_refuses_a_key_with_the_wrong_fingerprint(self):
        with mock.patch.object(rex, "key_is_trusted", return_value=False), mock.patch.object(
            rex, "run_cmd", return_value=self.ok
        ) as run, mock.patch.object(rex, "fingerprints_of", return_value=["0" * 40]):
            self.assertFalse(rex.trust_signing_key())
        self.assertFalse(any(c.args[0][:2] == ["sudo", "pacman-key"] for c in run.call_args_list))


if __name__ == "__main__":
    unittest.main()
