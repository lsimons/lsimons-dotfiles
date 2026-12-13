"""Tests for pinned downloads (README.md, "Pinned downloads").

The costly mistakes are trusting a key or file that does not match its
pin, a checkout that ends up somewhere other than the pinned commit, and
a pin that exists in two places drifting apart.
"""

import contextlib
import importlib.util
import os
import re
import shutil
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


claude = load_module("dotfiles_claude_pins", REPO_ROOT / "claude" / "install.py")
gh = load_module("dotfiles_gh_pins", REPO_ROOT / "gh" / "install.py")
memex = load_module("dotfiles_memex_pins", REPO_ROOT / "memex" / "install.py")
terraform = load_module("dotfiles_terraform_pins", REPO_ROOT / "terraform" / "install.py")

GPG_COLONS = (
    "pub:-:4096:1:8B81C9D17413A06D:1:::-:::scESC::::::23::0:\n"
    "fpr:::::::::24853EC9F655CE80B48E6C3A8B81C9D17413A06D:\n"
    "uid:-::::1::A::mise releases <release@mise.jdx.dev>::::::::::0:\n"
    "sub:-:4096:1:261143C501F46C5B:1::::::s::::::23:\n"
    "fpr:::::::::58BBFC6002B54E1829C284F5261143C501F46C5B:\n"
)


class Sha256Tests(unittest.TestCase):
    def test_matching_hash_passes_case_insensitively(self):
        digest = helpers.sha256_hex(b"data")
        self.assertEqual(
            digest, "3a6eb0790f39ac87c94f3856b2dd2c5d110e6811602261a9a923d3bb23adc8b7"
        )
        self.assertTrue(helpers.verify_sha256(b"data", digest.upper(), "data"))

    def test_mismatch_fails_and_says_what_it_got(self):
        with mock.patch.object(helpers, "error") as error:
            self.assertFalse(helpers.verify_sha256(b"tampered", "0" * 64, "thing"))
        self.assertIn(helpers.sha256_hex(b"tampered"), error.call_args.args[0])


class FingerprintTests(unittest.TestCase):
    def run_gpg(self, stdout, returncode=0):
        done = subprocess.CompletedProcess([], returncode, stdout=stdout.encode(), stderr=b"")
        return mock.patch.object(helpers.subprocess, "run", return_value=done)

    def test_lists_primary_keys_only(self):
        with self.run_gpg(GPG_COLONS) as run:
            self.assertEqual(
                helpers.openpgp_fingerprints(b"key"), ["24853EC9F655CE80B48E6C3A8B81C9D17413A06D"]
            )
        self.assertIn("--show-keys", run.call_args.args[0])
        self.assertEqual(run.call_args.kwargs["input"], b"key")

    def test_unparseable_data_has_no_fingerprints(self):
        with self.run_gpg("", returncode=2):
            self.assertEqual(helpers.openpgp_fingerprints(b"<html>"), [])

    def test_exact_match_required(self):
        with mock.patch.object(helpers, "openpgp_fingerprints", return_value=["A", "B"]):
            self.assertTrue(helpers.verify_fingerprints(b"k", ["B", "A"], "k"))
            self.assertFalse(helpers.verify_fingerprints(b"k", ["A"], "k"))
        with mock.patch.object(helpers, "openpgp_fingerprints", return_value=[]):
            self.assertFalse(helpers.verify_fingerprints(b"k", ["A"], "k"))

    @unittest.skipUnless(shutil.which("gpg"), "gpg not installed")
    def test_real_gpg_parses_a_generated_key(self):
        with tempfile.TemporaryDirectory() as home:
            gpg = ["gpg", "--batch", "--homedir", home]
            subprocess.run(
                [*gpg, "--pinentry-mode", "loopback", "--passphrase", "",
                 "--quick-gen-key", "test <t@example.invalid>",
                 "ed25519", "sign", "never"],
                check=True, capture_output=True,
            )
            listed = subprocess.run(
                [*gpg, "--with-colons", "--list-keys"], check=True, capture_output=True, text=True
            ).stdout
            fingerprint = re.search(r"^fpr:+([0-9A-F]{40}):", listed, re.MULTILINE).group(1)
            key = subprocess.run([*gpg, "--export", "--armor"], check=True, capture_output=True).stdout
        self.assertEqual(helpers.openpgp_fingerprints(key), [fingerprint])


def _git(cwd, *args):
    return subprocess.run(
        ["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


@unittest.skipUnless(shutil.which("git"), "git not installed")
class PinnedCheckoutTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.env = mock.patch.dict(
            os.environ,
            {
                "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_CONFIG_SYSTEM": os.devnull,
                "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
                "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
            },
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        self.upstream = self.tmp / "upstream"
        subprocess.run(["git", "init", "--quiet", "-b", "main", str(self.upstream)], check=True)
        # GitHub serves any commit by SHA; a local repo needs telling.
        _git(self.upstream, "config", "uploadpack.allowAnySHA1InWant", "true")
        self.commits = []
        for n in range(2):
            (self.upstream / "file").write_text(f"{n}\n")
            _git(self.upstream, "add", "file")
            _git(self.upstream, "commit", "--quiet", "-m", f"c{n}")
            self.commits.append(_git(self.upstream, "rev-parse", "HEAD"))
        self.url = self.upstream.as_uri()
        self.dest = self.tmp / "dest"
        quiet = contextlib.ExitStack()
        for name in ("info", "success", "warn", "error"):
            quiet.enter_context(mock.patch.object(helpers, name))
        quiet.__enter__()
        self.addCleanup(quiet.close)

    def checkout(self, commit, **kwargs):
        return helpers.ensure_pinned_checkout(self.url, self.dest, commit, "test", **kwargs)

    def test_fresh_checkout_lands_on_the_pin_not_the_branch_head(self):
        self.assertTrue(self.checkout(self.commits[0]))
        self.assertEqual(_git(self.dest, "rev-parse", "HEAD"), self.commits[0])
        self.assertEqual((self.dest / "file").read_text(), "0\n")

    def test_a_new_pin_moves_an_existing_checkout(self):
        self.assertTrue(self.checkout(self.commits[0]))
        self.assertTrue(self.checkout(self.commits[1]))
        self.assertEqual(_git(self.dest, "rev-parse", "HEAD"), self.commits[1])

    def test_an_unknown_commit_fails_and_leaves_nothing_behind(self):
        self.assertFalse(self.checkout("0" * 40))
        self.assertFalse(self.dest.exists())

    def test_local_changes_are_not_overwritten(self):
        self.assertTrue(self.checkout(self.commits[0]))
        (self.dest / "file").write_text("mine\n")
        self.assertTrue(self.checkout(self.commits[1]))
        self.assertEqual(_git(self.dest, "rev-parse", "HEAD"), self.commits[0])
        self.assertEqual((self.dest / "file").read_text(), "mine\n")

    def test_branches_can_be_left_alone(self):
        subprocess.run(["git", "clone", "--quiet", self.url, str(self.dest)], check=True)
        self.assertTrue(self.checkout(self.commits[0], leave_branches=True))
        self.assertEqual(_git(self.dest, "rev-parse", "HEAD"), self.commits[1])
        # Without leave_branches, a clean branch checkout (an install.sh
        # clone of Oh My Zsh, say) is moved to the pin.
        self.assertTrue(self.checkout(self.commits[0]))
        self.assertEqual(_git(self.dest, "rev-parse", "HEAD"), self.commits[0])

    def test_a_directory_that_is_not_a_checkout_is_refused(self):
        self.dest.mkdir()
        self.assertFalse(self.checkout(self.commits[0]))


class PacmanRepoPinTests(unittest.TestCase):
    """A package pinned to a signed repo never falls back to the AUR."""

    def test_refuses_when_the_package_resolves_elsewhere(self):
        with mock.patch.object(helpers, "pacman_repo_of", return_value=None), mock.patch.object(
            helpers, "aur_install"
        ) as aur, mock.patch.object(helpers, "pacman_install") as pacman, mock.patch.object(
            helpers, "error"
        ):
            self.assertFalse(helpers._linux_install(pacman="rex", pacman_repo="rex"))
        aur.assert_not_called()
        pacman.assert_not_called()

    def test_installs_from_the_pinned_repo(self):
        with mock.patch.object(helpers, "pacman_repo_of", return_value="rex"), mock.patch.object(
            helpers, "pacman_install", return_value=True
        ) as pacman:
            self.assertTrue(helpers._linux_install(pacman="rex", pacman_repo="rex"))
        pacman.assert_called_once_with("rex/rex")

    def test_rex_installer_pins_its_repo(self):
        source = (REPO_ROOT / "rex" / "install.py").read_text()
        self.assertIn('pacman_repo="rex"', source)


class ClaudeCodeTests(unittest.TestCase):
    def gpg(self, verify_stdout, verify_rc=0):
        def run(cmd, **kwargs):
            if "--verify" in cmd:
                return subprocess.CompletedProcess(cmd, verify_rc, stdout=verify_stdout.encode(), stderr=b"")
            return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")
        return mock.patch.object(claude.subprocess, "run", side_effect=run)

    def test_a_good_signature_by_the_pinned_key_passes(self):
        status = (
            "[GNUPG:] GOODSIG BAA929FF1A7ECACE Anthropic\n"
            f"[GNUPG:] VALIDSIG {'1' * 40} 2026-12-01 0 0 4 0 22 8 00 {claude.CLAUDE_KEY_FINGERPRINT}\n"
        )
        with mock.patch.object(claude, "verify_fingerprints", return_value=True), self.gpg(status):
            self.assertTrue(claude.manifest_signature_is_valid(b"{}", b"sig", b"key"))

    def test_a_signature_by_another_key_fails(self):
        status = f"[GNUPG:] VALIDSIG {'1' * 40} 2026-12-01 0 0 4 0 22 8 00 {'2' * 40}\n"
        with mock.patch.object(claude, "verify_fingerprints", return_value=True), self.gpg(
            status
        ), mock.patch.object(claude, "error"):
            self.assertFalse(claude.manifest_signature_is_valid(b"{}", b"sig", b"key"))

    def test_a_bad_signature_fails(self):
        with mock.patch.object(claude, "verify_fingerprints", return_value=True), self.gpg(
            "[GNUPG:] BADSIG BAA929FF1A7ECACE Anthropic\n", verify_rc=1
        ), mock.patch.object(claude, "error"):
            self.assertFalse(claude.manifest_signature_is_valid(b"{}", b"sig", b"key"))

    def test_a_key_with_the_wrong_fingerprint_is_never_imported(self):
        with mock.patch.object(claude, "verify_fingerprints", return_value=False), mock.patch.object(
            claude.subprocess, "run"
        ) as run:
            self.assertFalse(claude.manifest_signature_is_valid(b"{}", b"sig", b"key"))
        run.assert_not_called()

    def test_install_no_longer_pipes_a_script_into_bash(self):
        source = (REPO_ROOT / "claude" / "install.py").read_text()
        self.assertNotIn("claude.ai/install.sh | bash", source)


class PinConsistencyTests(unittest.TestCase):
    def test_commit_pins_are_full_shas(self):
        oh_my_zsh = load_module("dotfiles_omz_pins", REPO_ROOT / "oh-my-zsh" / "install.py")
        bash_it = load_module("dotfiles_bash_it_pins", REPO_ROOT / "bash-it" / "install.py")
        installer = load_module("dotfiles_install_pins", REPO_ROOT / "script" / "install.py")
        for pin in (
            oh_my_zsh.OMZ_COMMIT,
            oh_my_zsh.P10K_COMMIT,
            bash_it.BASH_IT_COMMIT,
            memex.HERDR_PLUGIN_COMMIT,
            installer.HOMEBREW_INSTALL_COMMIT,
        ):
            self.assertRegex(pin, r"^[0-9a-f]{40}$")
        self.assertIn(installer.HOMEBREW_INSTALL_COMMIT, installer.HOMEBREW_INSTALL_URL)
        self.assertRegex(installer.HOMEBREW_INSTALL_SHA256, r"^[0-9a-f]{64}$")

    def test_windows_bootstrap_pins_the_scoop_installer(self):
        phase1 = (REPO_ROOT / "windows" / "bootstrap-phase1.ps1").read_text()
        code = [line for line in phase1.splitlines() if not line.lstrip().startswith("#")]
        for line in code:
            self.assertNotRegex(line, r"\|\s*(Invoke-Expression|iex)\b")
            self.assertNotIn("Invoke-RestMethod", line)
        self.assertRegex(phase1, r"(?m)^\$ScoopInstallerCommit = '[0-9a-f]{40}'$")
        self.assertRegex(phase1, r"(?m)^\$ScoopInstallerSha256 = '[0-9a-f]{64}'$")

    def test_windows_mise_tools_get_the_release_age_gate_first(self):
        phase3 = (REPO_ROOT / "windows" / "bootstrap-phase3.ps1").read_text()
        gate = phase3.index("mise settings set minimum_release_age 7d")
        self.assertLess(gate, phase3.index("mise use --global"))


class GhExtensionTests(unittest.TestCase):
    def test_installs_with_pin_and_replaces_an_unpinned_copy(self):
        listed = subprocess.CompletedProcess([], 0, stdout="gh stack\tgithub/gh-stack\tv0.0.1\n")
        calls = []

        def run(cmd, **kwargs):
            calls.append(cmd)
            return listed if cmd[:3] == ["gh", "extension", "list"] else subprocess.CompletedProcess(cmd, 0)

        with mock.patch.object(gh, "run_cmd", side_effect=run), mock.patch.object(
            gh, "is_dry_run", return_value=False
        ), mock.patch.object(gh, "info"), mock.patch.object(gh, "success"):
            self.assertTrue(gh.install_extensions())
        self.assertIn(["gh", "extension", "remove", "stack"], calls)
        self.assertIn(
            ["gh", "extension", "install", "github/gh-stack", "--pin", gh.GH_STACK_VERSION], calls
        )

    def test_an_extension_at_the_pin_is_left_alone(self):
        listed = subprocess.CompletedProcess(
            [], 0, stdout=f"gh stack\tgithub/gh-stack\t{gh.GH_STACK_VERSION}\n"
        )
        with mock.patch.object(gh, "run_cmd", return_value=listed) as run, mock.patch.object(
            gh, "is_dry_run", return_value=False
        ), mock.patch.object(gh, "success"):
            self.assertTrue(gh.install_extensions())
        run.assert_called_once()


class MemexTests(unittest.TestCase):
    def listing(self, commit):
        stdout = (
            "1 plugin installed:\n"
            f"- nicosuave.memex (memex) enabled [github:nicosuave/memex@{commit}]\n"
            "  config: /home/someone/.config/herdr/plugins/config/nicosuave.memex\n"
        )
        return subprocess.CompletedProcess([], 0, stdout=stdout)

    def test_reads_the_installed_commit(self):
        with mock.patch.object(memex, "run_cmd", return_value=self.listing("a" * 40)):
            self.assertEqual(memex.herdr_plugin_commit(), "a" * 40)

    def test_an_unpinned_plugin_is_reinstalled_at_the_pin(self):
        with mock.patch.object(memex, "command_exists", return_value=True), mock.patch.object(
            memex, "is_dry_run", return_value=False
        ), mock.patch.object(
            memex, "run_cmd", side_effect=[self.listing("a" * 40), subprocess.CompletedProcess([], 0)]
        ) as run, mock.patch.object(memex, "info"), mock.patch.object(memex, "success"):
            memex.install_herdr_plugin()
        self.assertEqual(
            run.call_args.args[0],
            ["herdr", "plugin", "install", "nicosuave/memex", "--ref", memex.HERDR_PLUGIN_COMMIT, "--yes"],
        )

    def test_arch_does_not_build_the_aur_package_of_the_same_name(self):
        self.assertFalse(hasattr(memex, "AUR_PACKAGE"))

    def tap_cleanup(self, formula_installed, tapped, listed):
        calls = []

        def run(cmd, **kwargs):
            calls.append(cmd)
            if cmd == ["brew", "tap"]:
                return subprocess.CompletedProcess(cmd, 0, stdout="homebrew/core\n" + ("nicosuave/tap\n" if tapped else ""))
            if cmd == ["brew", "list", "--full-name"]:
                return subprocess.CompletedProcess(cmd, 0, stdout=listed)
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        with mock.patch.object(memex, "IS_MACOS", True), mock.patch.object(
            memex, "command_exists", return_value=True
        ), mock.patch.object(memex, "is_dry_run", return_value=False), mock.patch.object(
            memex, "brew_is_installed", return_value=formula_installed
        ), mock.patch.object(memex, "brew_uninstall", return_value=True) as uninstall, mock.patch.object(
            memex, "run_cmd", side_effect=run
        ), mock.patch.object(memex, "info"), mock.patch.object(memex, "success"), mock.patch.object(
            memex, "warn"
        ):
            self.assertTrue(memex.remove_homebrew_tap())
        return calls, uninstall

    def test_macos_drops_the_tap_formula_and_untaps(self):
        calls, uninstall = self.tap_cleanup(True, True, "git\njq\n")
        uninstall.assert_called_once_with("nicosuave/tap/memex")
        self.assertIn(["brew", "untap", "nicosuave/tap"], calls)

    def test_a_tap_still_in_use_is_kept(self):
        calls, _ = self.tap_cleanup(False, True, "nicosuave/tap/other\n")
        self.assertNotIn(["brew", "untap", "nicosuave/tap"], calls)

    def test_nothing_to_do_once_the_tap_is_gone(self):
        calls, uninstall = self.tap_cleanup(False, False, "")
        uninstall.assert_not_called()
        self.assertEqual(calls, [["brew", "tap"]])


class TerraformSignatureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        (self.tmp / "share").mkdir()
        (self.tmp / "share" / "hashicorp-keys.pgp").write_bytes(b"key")

    def enable(self, fingerprints):
        with mock.patch.object(terraform, "tfenv_root", return_value=self.tmp), mock.patch.object(
            terraform, "IS_ARCH", False
        ), mock.patch.object(terraform, "is_dry_run", return_value=False), mock.patch.object(
            helpers, "openpgp_fingerprints", return_value=fingerprints
        ), mock.patch.object(terraform, "success"), mock.patch.object(helpers, "error"):
            return terraform.enable_signature_check()

    def test_writes_use_gpgv_for_hashicorps_key(self):
        self.assertTrue(self.enable([terraform.HASHICORP_KEY_FINGERPRINT]))
        self.assertIn("trust-tfenv: yes", (self.tmp / "use-gpgv").read_text())

    def test_refuses_a_bundled_key_that_is_not_hashicorps(self):
        self.assertFalse(self.enable(["0" * 40]))
        self.assertFalse((self.tmp / "use-gpgv").exists())

    def enable_without_bundled_key(self, fingerprints):
        (self.tmp / "share" / "hashicorp-keys.pgp").unlink()
        dearmored = mock.Mock(returncode=0, stdout=b"binary key", stderr=b"")
        with mock.patch.object(terraform, "fetch_hashicorp_key", return_value=b"armored"), \
                mock.patch.object(terraform.subprocess, "run", return_value=dearmored), \
                mock.patch.object(terraform, "info"):
            return self.enable(fingerprints)

    def test_fetches_hashicorps_key_when_tfenv_ships_none(self):
        self.assertTrue(self.enable_without_bundled_key([terraform.HASHICORP_KEY_FINGERPRINT]))
        keyring = self.tmp / terraform.FETCHED_KEYRING_NAME
        self.assertEqual(keyring.read_bytes(), b"binary key")
        marker = (self.tmp / "use-gpgv").read_text()
        self.assertIn(f"binary: gpgv --keyring {keyring}\n", marker)
        self.assertNotIn("trust-tfenv", marker)

    def test_refuses_a_fetched_key_that_is_not_hashicorps(self):
        self.assertFalse(self.enable_without_bundled_key(["0" * 40]))
        self.assertFalse((self.tmp / terraform.FETCHED_KEYRING_NAME).exists())
        self.assertFalse((self.tmp / "use-gpgv").exists())

    def test_terraform_version_is_pinned(self):
        self.assertRegex(terraform.TERRAFORM_VERSION, r"^\d+\.\d+\.\d+$")


if __name__ == "__main__":
    unittest.main()
