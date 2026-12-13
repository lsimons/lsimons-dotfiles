"""Tests for the GNOME desktop layer and the power (sleep) topic.

Both write to the live session or /etc, so these cover the pure parts:
reading gsettings' GVariant text, merging favourites, picking theme and
font variants, and converging the sleep drop-in with power.sleep.
"""

import importlib.util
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


gnome = load_module("dotfiles_gnome", REPO_ROOT / "gnome" / "install.py")
power = load_module("dotfiles_power", REPO_ROOT / "power" / "install.py")
check = load_module("dotfiles_check_power", REPO_ROOT / "script" / "check.py")


class GnomeSettingsTests(unittest.TestCase):
    def test_string_lists_parse_including_the_empty_form(self):
        self.assertEqual(gnome.parse_string_list("['a.desktop', 'b.desktop']"), ["a.desktop", "b.desktop"])
        self.assertEqual(gnome.parse_string_list("@as []"), [])
        self.assertEqual(gnome.parse_string_list(None), [])

    def test_favourites_are_appended_once_and_only_when_installed(self):
        installed = {"ghostty.desktop", "zed.desktop"}
        merged = gnome.merged_favorites(
            ["firefox.desktop", "zed.desktop"],
            ["vivaldi.desktop", "ghostty.desktop", "zed.desktop"],
            exists=installed.__contains__,
        )
        self.assertEqual(merged, ["firefox.desktop", "zed.desktop", "ghostty.desktop"])
        # A second run changes nothing.
        self.assertEqual(
            gnome.merged_favorites(merged, ["ghostty.desktop"], exists=installed.__contains__),
            merged,
        )

    def test_dark_variant_of_yaru_only_when_installed(self):
        available = {"Yaru", "Yaru-dark", "Yaru-blue", "Yaru-blue-dark"}
        self.assertEqual(gnome.dark_variant("Yaru", available), "Yaru-dark")
        self.assertEqual(gnome.dark_variant("Yaru-blue", available), "Yaru-blue-dark")
        self.assertEqual(gnome.dark_variant("Yaru-dark", available), "Yaru-dark")
        self.assertEqual(gnome.dark_variant("Yaru-olive", available), "Yaru-olive")
        self.assertEqual(gnome.dark_variant("Adwaita", available), "Adwaita")

    def test_monospace_font_prefers_ghosttys_family_and_keeps_the_size(self):
        self.assertEqual(
            gnome.monospace_font("Ubuntu Sans Mono 13", {"JetBrains Mono", "Lilex Nerd Font Mono"}),
            "Lilex Nerd Font Mono 13",
        )
        self.assertEqual(gnome.monospace_font("Ubuntu Sans Mono 11", {"JetBrains Mono"}), "JetBrains Mono 11")
        self.assertEqual(gnome.monospace_font("Ubuntu Sans Mono 11", set()), "Ubuntu Sans Mono 11")

    def test_settings_are_not_written_when_already_set(self):
        with mock.patch.object(gnome, "gsettings_get", return_value="'prefer-dark'"), \
                mock.patch.object(gnome.subprocess, "run") as run:
            self.assertTrue(gnome.gsettings_set("s", "k", "'prefer-dark'", "Dark style"))
        run.assert_not_called()

    def test_no_gnome_means_nothing_happens(self):
        with mock.patch.object(gnome, "gnome_installed", return_value=False), \
                mock.patch.object(gnome, "link_file") as link, \
                mock.patch.object(sys, "argv", ["install.py"]):
            self.assertEqual(gnome.main(), 0)
        link.assert_not_called()


class PowerTopicTests(unittest.TestCase):
    def setUp(self):
        helpers.set_dry_run(False)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.drop_in = Path(self.tmp.name) / "10-lsimons-dotfiles.conf"
        patcher = mock.patch.object(power, "DROP_IN", self.drop_in)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_with(self, config):
        def write(path, content, mode="0644"):
            Path(path).write_text(content)
            return True

        def remove(cmd, check=False):
            Path(cmd[-1]).unlink(missing_ok=True)
            return mock.Mock(returncode=0)

        with mock.patch.object(power, "get_machine_config", return_value=(config, None)), \
                mock.patch.object(power, "sudo_write_file", side_effect=write), \
                mock.patch.object(power.subprocess, "run", side_effect=remove), \
                mock.patch.object(sys, "argv", ["install.py"]):
            return power.main()

    def test_sleep_false_writes_the_drop_in(self):
        self.assertEqual(self.run_with({"power": {"sleep": False}}), 0)
        content = self.drop_in.read_text()
        for key in ("AllowSuspend=no", "AllowHibernation=no",
                    "AllowSuspendThenHibernate=no", "AllowHybridSleep=no"):
            self.assertIn(key, content)

    def test_turning_the_flag_off_removes_the_drop_in(self):
        self.run_with({"power": {"sleep": False}})
        self.assertEqual(self.run_with({}), 0)
        self.assertFalse(self.drop_in.exists())
        self.run_with({"power": {"sleep": False}})
        self.assertEqual(self.run_with({"power": {"sleep": True}}), 0)
        self.assertFalse(self.drop_in.exists())

    def test_schema_accepts_a_boolean_and_rejects_anything_else(self):
        self.assertEqual(check.validate_machine_data({"power": {"sleep": False}}, "m.json"), [])
        self.assertIn(
            "m.json:$.power.sleep: must be a boolean",
            check.validate_machine_data({"power": {"sleep": "no"}}, "m.json"),
        )
        self.assertTrue(any(
            "suspend: unknown key" in e
            for e in check.validate_machine_data({"power": {"suspend": False}}, "m.json")
        ))


if __name__ == "__main__":
    unittest.main()
