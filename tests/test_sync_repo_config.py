import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "agents/sync-repo-config.py"

sys.path.insert(0, str(REPO_ROOT / "script"))
import helpers


def load_sync_module():
    spec = importlib.util.spec_from_file_location("sync_repo_config_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class MiseTaskTomlParsingTests(unittest.TestCase):
    def test_parse_tasks_supports_valid_toml_forms(self):
        module = load_sync_module()
        content = """
[tasks]
inline = "echo inline"
"quoted:name" = { run = "echo quoted" }

[tasks.multiline]
description = "A table declared across lines"
run = "echo multiline"
"""
        with tempfile.TemporaryDirectory() as tmpdir:
            mise_toml = Path(tmpdir) / ".mise.toml"
            mise_toml.write_text(content)
            self.assertEqual(
                module.parse_tasks(mise_toml),
                ["inline", "quoted:name", "multiline"],
            )

    def test_parse_tasks_ignores_non_task_tables(self):
        module = load_sync_module()
        with tempfile.TemporaryDirectory() as tmpdir:
            mise_toml = Path(tmpdir) / ".mise.toml"
            mise_toml.write_text('[tools]\npython = "3.14"\n')
            self.assertEqual(module.parse_tasks(mise_toml), [])


class WriteGeneratedBackupTests(unittest.TestCase):
    """Cover the "regenerate always, never destroy without a backup" contract.

    Backups go through `helpers.backup_file`, so these tests patch
    `helpers.HOME`/`helpers.NOW` the same way `tests/test_installer_core.py`
    does for that helper, and reset dry-run state between tests.
    """

    def setUp(self):
        helpers.set_dry_run(False)
        self.addCleanup(helpers.set_dry_run, False)

    def test_overwrites_hand_written_file_after_backing_it_up(self):
        module = load_sync_module()
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve() / "home"
            target = home / "repo" / ".claude" / "settings.json"
            target.parent.mkdir(parents=True)
            target.write_text("hand-written content")

            with (
                mock.patch.object(helpers, "HOME", home),
                mock.patch.object(helpers, "NOW", "timestamp"),
            ):
                module.write_generated(home / "repo", target, "generated content")

            self.assertEqual(target.read_text(), "generated content")
            backup = (
                home
                / ".dotfiles-backup"
                / "timestamp"
                / "repo"
                / ".claude"
                / "settings.json"
            )
            self.assertEqual(backup.read_text(), "hand-written content")

    def test_replaces_symlink_with_a_real_file_never_writing_through_it(self):
        module = load_sync_module()
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve() / "home"
            elsewhere = Path(tmp).resolve() / "elsewhere" / "config"
            elsewhere.parent.mkdir(parents=True)
            elsewhere.write_text("outside the repo")
            target = home / "repo" / ".codex" / "rules" / "mise.rules"
            target.parent.mkdir(parents=True)
            target.symlink_to(elsewhere)

            with (
                mock.patch.object(helpers, "HOME", home),
                mock.patch.object(helpers, "NOW", "timestamp"),
            ):
                module.write_generated(home / "repo", target, "generated rules")

            # The write landed on a plain file at `target`, not through the
            # symlink to `elsewhere`.
            self.assertFalse(target.is_symlink())
            self.assertEqual(target.read_text(), "generated rules")
            self.assertEqual(elsewhere.read_text(), "outside the repo")

            backup = (
                home
                / ".dotfiles-backup"
                / "timestamp"
                / "repo"
                / ".codex"
                / "rules"
                / "mise.rules"
            )
            self.assertTrue(backup.is_symlink())
            self.assertEqual(backup.readlink(), elsewhere)

    def test_removes_existing_file_after_backup_when_nothing_to_generate(self):
        module = load_sync_module()
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve() / "home"
            target = home / "repo" / ".opencode" / "opencode.json"
            target.parent.mkdir(parents=True)
            target.write_text("stale content")

            with (
                mock.patch.object(helpers, "HOME", home),
                mock.patch.object(helpers, "NOW", "timestamp"),
            ):
                module.write_generated(home / "repo", target, "")

            self.assertFalse(target.exists())
            backup = (
                home
                / ".dotfiles-backup"
                / "timestamp"
                / "repo"
                / ".opencode"
                / "opencode.json"
            )
            self.assertEqual(backup.read_text(), "stale content")

    def test_repeated_runs_do_not_collide_on_the_same_backup(self):
        module = load_sync_module()
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve() / "home"
            target = home / "repo" / ".claude" / "settings.json"
            target.parent.mkdir(parents=True)
            target.write_text("version one")

            with (
                mock.patch.object(helpers, "HOME", home),
                mock.patch.object(helpers, "NOW", "timestamp"),
            ):
                module.write_generated(home / "repo", target, "version two")
                target.write_text("version three (hand-edited again)")
                module.write_generated(home / "repo", target, "version four")

            self.assertEqual(target.read_text(), "version four")
            backup_dir = home / ".dotfiles-backup" / "timestamp" / "repo" / ".claude"
            self.assertEqual((backup_dir / "settings.json").read_text(), "version one")
            self.assertEqual(
                (backup_dir / "settings.json.1").read_text(),
                "version three (hand-edited again)",
            )

    def test_dry_run_reports_without_changing_anything(self):
        module = load_sync_module()
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve() / "home"
            target = home / "repo" / ".claude" / "settings.json"
            target.parent.mkdir(parents=True)
            target.write_text("hand-written content")

            with (
                mock.patch.object(helpers, "HOME", home),
                mock.patch.object(helpers, "NOW", "timestamp"),
            ):
                helpers.set_dry_run(True)
                module.write_generated(home / "repo", target, "generated content")

            self.assertEqual(target.read_text(), "hand-written content")
            self.assertFalse((home / ".dotfiles-backup").exists())

    def test_dry_run_reports_removal_without_changing_anything(self):
        module = load_sync_module()
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve() / "home"
            target = home / "repo" / ".opencode" / "opencode.json"
            target.parent.mkdir(parents=True)
            target.write_text("stale content")

            with (
                mock.patch.object(helpers, "HOME", home),
                mock.patch.object(helpers, "NOW", "timestamp"),
            ):
                helpers.set_dry_run(True)
                module.write_generated(home / "repo", target, "")

            self.assertTrue(target.exists())
            self.assertEqual(target.read_text(), "stale content")
            self.assertFalse((home / ".dotfiles-backup").exists())

    def test_unchanged_content_is_left_alone_without_a_backup(self):
        module = load_sync_module()
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve() / "home"
            target = home / "repo" / ".claude" / "settings.json"
            target.parent.mkdir(parents=True)
            target.write_text("same content")

            with (
                mock.patch.object(helpers, "HOME", home),
                mock.patch.object(helpers, "NOW", "timestamp"),
            ):
                module.write_generated(home / "repo", target, "same content")

            self.assertEqual(target.read_text(), "same content")
            self.assertFalse((home / ".dotfiles-backup").exists())


class TaskNameValidationTests(unittest.TestCase):
    """A task name must not widen the generated permission patterns."""

    def parse(self, content):
        module = load_sync_module()
        with tempfile.TemporaryDirectory() as tmpdir:
            mise_toml = Path(tmpdir) / ".mise.toml"
            mise_toml.write_text(content)
            with mock.patch("builtins.print"):
                return module.parse_tasks(mise_toml)

    def test_skips_wildcard_and_whitespace_task_names(self):
        content = """
[tasks]
check = "true"
"*" = "true"
"a *" = "true"
"build all" = "true"
"x;y" = "true"
"-C" = "true"
"ns:build_1.2-x" = "true"
"""
        self.assertEqual(self.parse(content), ["check", "ns:build_1.2-x"])

    def test_tasks_that_is_not_a_table_yields_nothing(self):
        self.assertEqual(self.parse('tasks = "*"\n'), [])

    def test_unsafe_task_name_never_reaches_generated_rules(self):
        module = load_sync_module()
        tasks = self.parse('[tasks]\n"*" = "true"\nok = "true"\n')
        claude = module.build_claude_settings(tasks, None)
        self.assertEqual(
            claude["permissions"]["allow"],
            ["Bash(mise run ok)", "Bash(mise run ok *)"],
        )
        opencode = module.build_opencode_config(tasks)
        self.assertEqual(
            opencode["permissions"],
            [{"action": "shell", "resource": "mise run ok *", "effect": "ask"}],
        )


class GeneratedDecisionTests(unittest.TestCase):
    def test_codex_gets_no_rules_so_tasks_stay_in_the_sandbox(self):
        module = load_sync_module()
        self.assertEqual(module.build_codex_rules(["check", "test"]), "")

    def test_opencode_asks_before_running_tasks(self):
        module = load_sync_module()
        config = module.build_opencode_config(["check"])
        self.assertNotIn("permission", config)
        self.assertEqual(
            config["permissions"],
            [{"action": "shell", "resource": "mise run check *", "effect": "ask"}],
        )

    def test_claude_keeps_allowing_declared_tasks(self):
        module = load_sync_module()
        allow = module.build_claude_settings(["check"], None)["permissions"]["allow"]
        self.assertEqual(allow, ["Bash(mise run check)", "Bash(mise run check *)"])


class SymlinkedDirectoryRefusalTests(unittest.TestCase):
    """A repo must not redirect generated writes into global agent config."""

    def setUp(self):
        helpers.set_dry_run(False)
        self.addCleanup(helpers.set_dry_run, False)

    def make_repo(self, tmp):
        root = Path(tmp).resolve()
        home = root / "home"
        repo = home / "repo"
        repo.mkdir(parents=True)
        (repo / ".mise.toml").write_text('[tasks]\ncheck = "true"\n')
        global_dir = home / "global"
        global_dir.mkdir()
        (global_dir / "settings.json").write_text("global settings")
        (global_dir / "opencode.json").write_text("global opencode")
        (global_dir / "mise.rules").write_text("global rules")
        return home, repo, global_dir

    def run_sync(self, module, home, repo):
        with (
            mock.patch.object(helpers, "HOME", home),
            mock.patch.object(helpers, "NOW", "timestamp"),
            mock.patch("builtins.print"),
        ):
            module.sync_repo(repo, home / "no-overrides")

    def assert_global_untouched(self, home, global_dir):
        self.assertEqual((global_dir / "settings.json").read_text(), "global settings")
        self.assertEqual((global_dir / "opencode.json").read_text(), "global opencode")
        self.assertEqual((global_dir / "mise.rules").read_text(), "global rules")
        self.assertFalse((home / ".dotfiles-backup").exists())

    def test_refuses_symlinked_agent_directories(self):
        module = load_sync_module()
        with tempfile.TemporaryDirectory() as tmp:
            home, repo, global_dir = self.make_repo(tmp)
            (repo / ".claude").symlink_to(global_dir)
            (repo / ".opencode").symlink_to(global_dir)
            (repo / ".codex").symlink_to(global_dir)

            self.run_sync(module, home, repo)

            self.assert_global_untouched(home, global_dir)

    def test_refuses_symlinked_codex_rules_directory(self):
        module = load_sync_module()
        with tempfile.TemporaryDirectory() as tmp:
            home, repo, global_dir = self.make_repo(tmp)
            (repo / ".codex").mkdir()
            (repo / ".codex" / "rules").symlink_to(global_dir)

            self.run_sync(module, home, repo)

            self.assert_global_untouched(home, global_dir)
            # The unaffected paths are still generated inside the repo.
            self.assertTrue((repo / ".claude" / "settings.json").is_file())
            self.assertTrue((repo / ".opencode" / "opencode.json").is_file())

    def test_write_generated_raises_for_symlinked_parent(self):
        module = load_sync_module()
        with tempfile.TemporaryDirectory() as tmp:
            _home, repo, global_dir = self.make_repo(tmp)
            (repo / ".claude").symlink_to(global_dir)
            with self.assertRaises(module.UnsafeTargetError):
                module.write_generated(
                    repo, repo / ".claude" / "settings.json", "generated"
                )
            self.assertEqual(
                (global_dir / "settings.json").read_text(), "global settings"
            )

    def test_write_generated_raises_for_target_outside_repo(self):
        module = load_sync_module()
        with tempfile.TemporaryDirectory() as tmp:
            _home, repo, global_dir = self.make_repo(tmp)
            with self.assertRaises(module.UnsafeTargetError):
                module.write_generated(repo, global_dir / "settings.json", "x")

    def test_atomic_write_refuses_symlink_swapped_in_after_check(self):
        module = load_sync_module()
        with tempfile.TemporaryDirectory() as tmp:
            _home, repo, global_dir = self.make_repo(tmp)
            (repo / ".claude").symlink_to(global_dir)
            with self.assertRaises(OSError):
                module._write_atomically(
                    repo, repo / ".claude" / "settings.json", "generated"
                )
            self.assertEqual(
                (global_dir / "settings.json").read_text(), "global settings"
            )

    def test_removes_previously_generated_codex_allow_rules(self):
        module = load_sync_module()
        with tempfile.TemporaryDirectory() as tmp:
            home, repo, _ = self.make_repo(tmp)
            rules = repo / ".codex" / "rules" / "mise.rules"
            rules.parent.mkdir(parents=True)
            rules.write_text('prefix_rule(pattern = ["mise"], decision = "allow")\n')

            self.run_sync(module, home, repo)

            self.assertFalse(rules.exists())
            backup = (
                home
                / ".dotfiles-backup"
                / "timestamp"
                / "repo"
                / ".codex"
                / "rules"
                / "mise.rules"
            )
            self.assertTrue(backup.is_file())


if __name__ == "__main__":
    unittest.main()
