import ast
import importlib.util
import json
import plistlib
import re
import shlex
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DeterministicAgentIntegrationTests(unittest.TestCase):
    def test_codex_enables_agents_without_deprecated_feature_flag(self):
        config = tomllib.loads((REPO_ROOT / "codex/config.toml.base").read_text())
        self.assertTrue(config["agents"]["enabled"])
        self.assertNotIn("multi_agent", config["features"])

    def test_codex_uses_sandboxed_auto_review_and_quiet_warm_ui(self):
        config = tomllib.loads((REPO_ROOT / "codex/config.toml.base").read_text())
        self.assertEqual(config["approval_policy"], "on-request")
        self.assertEqual(config["approvals_reviewer"], "auto_review")
        self.assertEqual(config["sandbox_mode"], "workspace-write")
        self.assertEqual(config["tui"]["theme"], "lsd-warm-light")
        self.assertFalse(config["tui"]["show_tooltips"])
        self.assertEqual(
            config["tui"]["status_line"],
            ["model-with-reasoning", "current-dir", "git-branch", "context-remaining"],
        )

    def test_codex_themes_reuse_claude_palette(self):
        for variant in ("light", "dark"):
            with self.subTest(variant=variant):
                claude = json.loads(
                    (REPO_ROOT / f"claude/themes/lsd-warm-{variant}.json").read_text()
                )
                theme = plistlib.loads(
                    (
                        REPO_ROOT / f"codex/themes/lsd-warm-{variant}.tmTheme"
                    ).read_bytes()
                )
                self.assertEqual(theme["name"], claude["name"])
                palette = claude["overrides"]
                defaults = theme["settings"][0]["settings"]
                self.assertEqual(defaults["foreground"], palette["text"])
                self.assertEqual(defaults["selection"], palette["selectionBg"])
                self.assertEqual(defaults["caret"], palette["claude"])
                scopes = {
                    scope.strip(): entry["settings"]
                    for entry in theme["settings"][1:]
                    for scope in entry["scope"].split(",")
                }
                for scope, key in (
                    ("codex.accent", "claude"),
                    ("codex.secondary", "subtle"),
                    ("codex.info", "ide"),
                    ("codex.success", "success"),
                    ("codex.warning", "warning"),
                    ("codex.danger", "error"),
                ):
                    self.assertEqual(scopes[scope]["foreground"], palette[key])
                self.assertEqual(
                    scopes["markup.inserted"]["background"], palette["diffAdded"]
                )
                self.assertEqual(
                    scopes["markup.deleted"]["background"], palette["diffRemoved"]
                )

    def test_codex_installer_links_themes(self):
        module = load_module("codex_themes_test", REPO_ROOT / "codex/install.py")
        with tempfile.TemporaryDirectory() as tmpdir:
            home = Path(tmpdir)
            with (
                patch.object(module.Path, "home", return_value=home),
                patch.object(module, "is_dry_run", return_value=True),
                patch.object(module, "render_agents_md"),
                patch.object(module, "write_config", return_value=True),
                patch.object(module, "write_model_catalog"),
                patch.object(module, "link_directory") as link,
            ):
                self.assertTrue(module.configure_codex())
            link.assert_any_call(REPO_ROOT / "codex/themes", home / ".codex/themes")

    def test_codex_proxy_models_review_with_their_own_model(self):
        module = load_module("codex_reviewer_test", REPO_ROOT / "codex/install.py")
        catalog = json.loads(module.render_model_catalog(REPO_ROOT / "codex"))
        for model in catalog["models"]:
            with self.subTest(model=model["slug"]):
                if "/" in model["slug"]:
                    self.assertEqual(model["auto_review_model_override"], model["slug"])
                else:
                    self.assertIsNone(model.get("auto_review_model_override"))

    def test_opencode_public_config_leaves_provider_to_private_overlay(self):
        config = json.loads((REPO_ROOT / "opencode/opencode.json.symlink").read_text())
        for key in ("provider", "model", "small_model"):
            self.assertNotIn(key, config)

    def test_opencode_asks_before_leaving_the_project(self):
        config = json.loads((REPO_ROOT / "opencode/opencode.json.symlink").read_text())
        self.assertEqual(
            opencode_decision(config["permissions"], "*", "external_directory"), "ask"
        )

    def test_opencode_v1_is_replaced_and_v2_is_kept(self):
        module = load_module("opencode_test", REPO_ROOT / "opencode/install.py")
        for majors, expected, installs in (
            ([1, 2], 0, True),
            ([None, None], 0, True),
            ([1, 1], 1, True),
            ([2], 0, False),
        ):
            with (
                self.subTest(majors=majors),
                patch.object(module, "is_dry_run", return_value=False),
                patch.object(module, "IS_MACOS", True),
                patch.object(module, "opencode_major", side_effect=majors),
                patch.object(module, "run_cmd"),
                patch.object(module, "brew_uninstall", return_value=True) as uninstall,
                patch.object(module, "ensure_package", return_value=True) as ensure,
            ):
                self.assertEqual(module.install_opencode(), expected)
                self.assertEqual(uninstall.called, installs)
                self.assertEqual(ensure.called, installs)

    def test_opencode_major_parses_both_version_formats(self):
        module = load_module("opencode_test", REPO_ROOT / "opencode/install.py")
        for output, major in (
            ("opencode 1.19.6\n", 1),
            ("1.19.6\n", 1),
            ("opencode v2.7.0\n", 2),
        ):
            with (
                self.subTest(output=output),
                patch.object(module.shutil, "which", return_value="/bin/opencode"),
                patch.object(module.subprocess, "run") as run,
            ):
                run.return_value.stdout = output
                self.assertEqual(module.opencode_major(), major)

    def test_pi_public_config_leaves_provider_to_private_overlay(self):
        config = json.loads(
            (REPO_ROOT / "pi-coding-agent/models.json.base").read_text()
        )
        self.assertEqual(config["providers"], {})

    def test_codex_catalog_has_current_proxy_models(self):
        module = load_module("codex_models_test", REPO_ROOT / "codex/install.py")
        catalog = json.loads(module.render_model_catalog(REPO_ROOT / "codex"))
        models = {model["slug"]: model for model in catalog["models"]}
        expected_contexts = {
            "azure/gpt-6-1-sol": 1_050_000,
            "azure/gpt-6-luna": 1_050_000,
            "aws/claude-5-5-haiku": 1_128_000,
            "aws/claude-5-5-haiku-invoke": 1_128_000,
            "aws/claude-5-5-opus": 1_128_000,
            "aws/claude-5-5-opus-invoke": 1_128_000,
            "aws/claude-5-5-sonnet": 1_128_000,
            "aws/claude-5-5-sonnet-invoke": 1_128_000,
        }
        base_catalog = json.loads((REPO_ROOT / "codex/models.json.base").read_text())
        base_slugs = {model["slug"] for model in base_catalog["models"]}
        self.assertTrue(expected_contexts.keys().isdisjoint(base_slugs))
        self.assertEqual(set(models), set(expected_contexts))
        self.assertEqual(catalog["models"][0]["slug"], "azure/gpt-6-1-sol")
        self.assertEqual(
            [model["priority"] for model in catalog["models"]],
            list(range(1, len(expected_contexts) + 1)),
        )
        for slug, context_window in expected_contexts.items():
            with self.subTest(slug=slug):
                self.assertEqual(models[slug]["context_window"], context_window)
                self.assertEqual(models[slug]["max_context_window"], context_window)
                self.assertIsNone(models[slug]["availability_nux"])

    def test_codex_preserves_current_default_from_private_overlay(self):
        module = load_module("codex_default_test", REPO_ROOT / "codex/install.py")
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            overlay = root / "overlay.toml"
            overlay.write_text('model = "azure/gpt-6-1-sol"\n')
            with (
                patch.object(module, "private_overlay", return_value=overlay),
                patch.object(module, "write_file") as write,
            ):
                self.assertTrue(module.write_config(root, REPO_ROOT / "codex"))
            config = tomllib.loads(write.call_args.args[1])
            self.assertEqual(config["model"], "azure/gpt-6-1-sol")

    def test_pi_shell_prefix_uses_shell_quoting(self):
        module = load_module(
            "pi_install_test", REPO_ROOT / "pi-coding-agent/install.py"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            home = Path(tmpdir)
            config_home = home / "config with $variables"
            with (
                patch.object(module.Path, "home", return_value=home),
                patch.dict(module.os.environ, {"XDG_CONFIG_HOME": str(config_home)}),
                patch.object(module, "is_dry_run", return_value=False),
                patch.object(module, "render_agents_md"),
                patch.object(module, "link_directory"),
                patch.object(module, "write_file") as write_file,
                patch.object(module, "success"),
            ):
                module.configure_agent()

            settings = json.loads(write_file.call_args.args[1])
            expected = "export GIT_CONFIG_GLOBAL=" + shlex.quote(
                str(config_home / "git/config.ai")
            )
            self.assertEqual(settings["shellCommandPrefix"], expected)

    def test_claude_settings_switch_the_builtin_attribution_off(self):
        """Empty strings disable the built-in trailer; omitting the key does not.

        Claude gets its attribution line from the compiled instructions, so the
        harness must not add one of its own.
        """
        module = load_module("claude_install_test", REPO_ROOT / "claude/install.py")
        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)
            with (
                patch.object(module, "get_machine_config", return_value=({}, "test")),
                patch.object(module, "is_dry_run", return_value=False),
                patch.object(module, "info"),
                patch.object(module, "success"),
            ):
                module.write_settings(claude_dir, REPO_ROOT / "claude")

            settings = json.loads((claude_dir / "settings.json").read_text())
            self.assertEqual(settings["attribution"], {"commit": "", "pr": ""})

    def test_claude_settings_switch_ccusage_telemetry_off(self):
        env = json.loads((REPO_ROOT / "claude/settings.json.base").read_text())["env"]
        self.assertEqual(env["CCUSAGE_TELEMETRY_DISABLED"], "1")

    def test_rendered_instructions_carry_the_attribution_for_this_machine(self):
        module = load_module("agents_shared_test", REPO_ROOT / "agents/shared.py")

        self.assertIn(module.DEFAULT_ATTRIBUTION, module.render_instructions(None))

        as_bot = module.render_instructions("bot@leosimons.com")
        self.assertIn(module.BOT_ATTRIBUTION, as_bot)
        self.assertNotIn(module.DEFAULT_ATTRIBUTION, as_bot)

    def test_history_rewrites_are_governed_by_instructions_not_deny_rules(self):
        instructions = (REPO_ROOT / "agents/AGENTS.md").read_text()
        self.assertIn("## Preserving History", instructions)
        deny = json.loads((REPO_ROOT / "claude/settings.json.base").read_text())[
            "permissions"
        ]["deny"]
        for rule in deny:
            self.assertNotIn("--amend", rule)
            self.assertNotIn("--force", rule)
            self.assertNotIn("--delete", rule)

    def test_windows_installer_uses_shared_agent_sources(self):
        installer = (REPO_ROOT / "windows/install-claude-settings.ps1").read_text()
        self.assertIn("Join-Path $agentsDir 'AGENTS.md'", installer)
        self.assertIn("'lsimons-skills' 'skills'", installer)
        self.assertNotIn("CLAUDE.md.symlink", installer)
        self.assertNotIn("$settings['attribution']", installer)

        # The PowerShell installer duplicates the attribution constants because
        # it cannot import agents/shared.py; keep the two in step.
        module = load_module("agents_shared_test", REPO_ROOT / "agents/shared.py")
        self.assertIn(f"'{module.DEFAULT_ATTRIBUTION}'", installer)
        self.assertIn(f"'{module.BOT_ATTRIBUTION}'", installer)

    def test_antigravity_routes_git_through_ai_config(self):
        shell_config = (REPO_ROOT / "antigravity/rc.sh").read_text()
        self.assertIn("GIT_CONFIG_GLOBAL=", shell_config)
        self.assertIn("/git/config.ai", shell_config)

    def test_agents_using_ai_git_config_depend_on_git_and_ssh(self):
        topics = (
            "codex",
            "opencode",
            "pi-coding-agent",
            "copilot",
            "claude",
            "antigravity",
        )
        for topic in topics:
            dependencies = set(
                (REPO_ROOT / topic / "dependencies.txt").read_text().splitlines()
            )
            self.assertTrue({"git", "ssh"} <= dependencies, topic)

    def test_installer_runtime_dependencies_are_explicit(self):
        claude_dependencies = set(
            (REPO_ROOT / "claude/dependencies.txt").read_text().splitlines()
        )
        ssh_dependencies = set(
            (REPO_ROOT / "ssh/dependencies.txt").read_text().splitlines()
        )
        self.assertTrue({"jq", "node"} <= claude_dependencies)
        self.assertIn("1password", ssh_dependencies)

    def test_agents_topic_needs_node_for_the_agent_browser_cli(self):
        dependencies = set(
            (REPO_ROOT / "agents/dependencies.txt").read_text().splitlines()
        )
        self.assertIn("node", dependencies)

    def test_skills_come_from_the_sibling_lsimons_skills_checkout(self):
        module = load_module("agents_shared_test", REPO_ROOT / "agents/shared.py")
        self.assertEqual(
            module.SKILLS_DIR, REPO_ROOT.parent / "lsimons-skills" / "skills"
        )
        self.assertFalse((REPO_ROOT / "agents/skills").exists())


def _renovate_patterns(custom_manager):
    """A Renovate custom manager's regexes, translated to Python syntax.

    Renovate's regexes are JavaScript: named groups are `(?<name>...)`
    rather than Python's `(?P<name>...)`. Nothing here uses a lookbehind,
    which would also start with `(?<`.
    """
    return [
        re.compile(pattern.replace("(?<", "(?P<"))
        for pattern in custom_manager["matchStrings"]
    ]


def _installer_files():
    """Topic installers, their helpers and the Windows scripts."""
    return (
        sorted(REPO_ROOT.glob("*/install.py"))
        + [REPO_ROOT / "script/helpers.py"]
        + sorted((REPO_ROOT / "windows").glob("*.ps1"))
    )


NPM_SPEC = re.compile(r"""["']npm:((?:@[\w.-]+/)?[\w.-]+)(?:@([^"']*))?["']""")


class NpmToolTests(unittest.TestCase):
    """npm CLIs come from mise's npm backend, version-prefixed and Renovate-tracked."""

    def setUp(self):
        renovate = json.loads((REPO_ROOT / "renovate.json").read_text())
        self.custom_managers = renovate["customManagers"]

    def test_no_installer_installs_from_npm_directly(self):
        """`npm install -g`, `pnpm dlx` and `npx` fetch npm's `latest`, with no soak."""
        direct = re.compile(
            # Python argv lists: ["npm", "install", ...], ["pnpm", "dlx", ...]
            r"""["']npm["'],\s*["']install["']|["']pnpm["'],\s*["']dlx["']|["']npx["']"""
            # PowerShell (or shell) command lines
            r"|^\s*(npm\s+install|pnpm\s+dlx|npx)\b",
            re.MULTILINE,
        )
        for path in _installer_files():
            with self.subTest(path=path.relative_to(REPO_ROOT)):
                self.assertIsNone(direct.search(path.read_text()))

    def test_npm_specs_are_version_prefixes(self):
        """mise skips minimum_release_age for an exact version, so pin a prefix."""
        found = 0
        for path in _installer_files():
            for match in NPM_SPEC.finditer(path.read_text()):
                version = match.group(2)
                if version is None:
                    # A bare `npm:<package>` names an installed tool, as in
                    # pi's `mise upgrade` self-update command.
                    continue
                found += 1
                with self.subTest(spec=match.group(0), path=path.name):
                    self.assertRegex(version, r"^(0\.\d+|[1-9]\d*)$")

        self.assertGreaterEqual(found, 7)

    def test_renovate_tracks_every_npm_spec(self):
        manager = next(
            m
            for m in self.custom_managers
            if m.get("depTypeTemplate") == "mise-npm-tool"
        )
        file_patterns = [
            re.compile(p.strip("/")) for p in manager["managerFilePatterns"]
        ]
        (pattern,) = _renovate_patterns(manager)
        for path in _installer_files():
            text = path.read_text()
            specs = [m for m in NPM_SPEC.finditer(text) if m.group(2) is not None]
            if not specs:
                continue
            relative = path.relative_to(REPO_ROOT).as_posix()
            with self.subTest(path=relative):
                self.assertTrue(any(fp.search(relative) for fp in file_patterns))
                renovate_found = {
                    (m.group("depName"), m.group("currentValue"))
                    for m in pattern.finditer(text)
                }
                self.assertEqual(
                    renovate_found, {(m.group(1), m.group(2)) for m in specs}
                )

    def test_renovate_tracks_the_corepack_pnpm_pin(self):
        module = load_module("node_install_test", REPO_ROOT / "node/install.py")
        self.assertRegex(module.PNPM_VERSION, r"^\d+\.\d+\.\d+$")
        manager = next(
            m
            for m in self.custom_managers
            if m["description"].startswith("Pinned versions:")
        )
        (pattern,) = _renovate_patterns(manager)
        found = [
            {k: v for k, v in m.groupdict().items() if v is not None}
            for m in pattern.finditer((REPO_ROOT / "node/install.py").read_text())
        ]
        self.assertEqual(
            found,
            [
                {
                    "datasource": "npm",
                    "depName": "pnpm",
                    "currentValue": module.PNPM_VERSION,
                }
            ],
        )

    def test_windows_uv_requires_github_attestations(self):
        """The github backend installs an unattested release silently unless told not to."""
        phase3 = (REPO_ROOT / "windows/bootstrap-phase3.ps1").read_text()
        specs = re.findall(r"'([^'\s]*astral-sh/uv[^'\s]*)'", phase3)
        self.assertEqual(
            specs, ["github:astral-sh/uv[attestations_since=0.11.10]@latest"]
        )
        self.assertNotRegex(
            phase3, r"'uv@", "the aqua uv installs x86_64 on Windows ARM64"
        )

    def test_windows_pnpm_pin_matches_node_install_and_renovate_tracks_it(self):
        """windows/bootstrap-phase3.ps1 enables the same corepack pnpm as node/install.py."""
        module = load_module("node_install_test", REPO_ROOT / "node/install.py")
        manager = next(
            m
            for m in self.custom_managers
            if m["description"].startswith("Pinned versions:")
        )
        phase3 = "windows/bootstrap-phase3.ps1"
        self.assertTrue(
            any(
                re.search(p.strip("/"), phase3) for p in manager["managerFilePatterns"]
            ),
            f"{phase3} is not scanned by the Pinned versions manager",
        )
        (pattern,) = _renovate_patterns(manager)
        found = [
            {k: v for k, v in m.groupdict().items() if v is not None}
            for m in pattern.finditer((REPO_ROOT / phase3).read_text())
        ]
        self.assertEqual(
            found,
            [
                {
                    "datasource": "npm",
                    "depName": "pnpm",
                    "currentValue": module.PNPM_VERSION,
                }
            ],
        )

    def test_pi_spec_names_the_package_it_migrates(self):
        sys.path.insert(0, str(REPO_ROOT / "script"))
        import helpers

        module = load_module(
            "pi_install_spec_test", REPO_ROOT / "pi-coding-agent/install.py"
        )
        self.assertEqual(helpers.npm_tool_package(module.PI_SPEC), module.PACKAGE)

    def test_topgrade_keeps_the_node_and_pnpm_steps(self):
        """They run inside the release-age window the node topic sets."""
        for config in ("topgrade/topgrade.toml.symlink", "windows/topgrade.toml"):
            with self.subTest(config=config):
                disabled = tomllib.loads((REPO_ROOT / config).read_text())["misc"][
                    "disable"
                ]
                self.assertFalse({"node", "pnpm"} & set(disabled))


class NodeReleaseAgeTests(unittest.TestCase):
    """node/install.py gives npm and pnpm a 7-day release-age window."""

    def setUp(self):
        self.module = load_module(
            "node_release_age_test", REPO_ROOT / "node/install.py"
        )

    def test_units_are_days_for_npm_and_minutes_for_pnpm(self):
        settings = {
            tool: (key, value, location)
            for tool, key, value, location in self.module.RELEASE_AGE_SETTINGS
        }
        self.assertEqual(settings["npm"], ("min-release-age", 7, "user"))
        self.assertEqual(settings["pnpm"], ("minimum-release-age", 10080, "global"))

    def test_windows_bootstrap_uses_the_same_values(self):
        script = (REPO_ROOT / "windows/bootstrap-phase3.ps1").read_text()
        for tool, key, value, location in self.module.RELEASE_AGE_SETTINGS:
            with self.subTest(tool=tool):
                self.assertRegex(
                    script,
                    rf"Tool = '{tool}';\s+Key = '{key}';\s+Value = '{value}';"
                    rf"\s+Location = '{location}'",
                )

    def _ensure(self, current_stdout):
        get_result = subprocess.CompletedProcess(
            [], 0, stdout=current_stdout, stderr=""
        )
        with (
            patch.object(self.module, "is_dry_run", return_value=False),
            patch.object(self.module.subprocess, "run", return_value=get_result) as run,
            patch.object(self.module, "success"),
        ):
            self.assertTrue(
                self.module.ensure_config_value("npm", "min-release-age", 7, "user")
            )
        return [c.args[0] for c in run.call_args_list]

    def test_already_set_value_is_not_written_again(self):
        self.assertEqual(
            self._ensure("7\n"),
            [
                [
                    "mise",
                    "exec",
                    "--",
                    "npm",
                    "config",
                    "get",
                    "min-release-age",
                    "--location=user",
                ]
            ],
        )

    def test_missing_value_is_set_with_config_set(self):
        calls = self._ensure("null\n")
        self.assertEqual(
            calls[-1],
            [
                "mise",
                "exec",
                "--",
                "npm",
                "config",
                "set",
                "min-release-age",
                "7",
                "--location=user",
            ],
        )

    def test_dry_run_runs_nothing(self):
        with (
            patch.object(self.module, "is_dry_run", return_value=True),
            patch.object(self.module.subprocess, "run") as run,
            patch.object(self.module, "info"),
        ):
            self.assertTrue(
                self.module.ensure_config_value(
                    "pnpm", "minimum-release-age", 10080, "global"
                )
            )
        run.assert_not_called()

    def test_antigravity_settings_are_managed_and_others_kept(self):
        module = load_module(
            "antigravity_install_test", REPO_ROOT / "antigravity/install.py"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            settings_json = Path(tmpdir) / "settings.json"
            settings_json.write_text(json.dumps({"trustedWorkspaces": ["/x"]}))
            with (
                patch.object(module, "write_file") as write_file,
                patch.object(module, "success"),
            ):
                module.write_settings(settings_json)
            written = json.loads(write_file.call_args.args[1])
        permissions = written.pop("permissions")
        self.assertEqual(
            written, {"trustedWorkspaces": ["/x"], **module.MANAGED_SETTINGS}
        )
        self.assertIn("command(git reset --hard)", permissions["deny"])
        self.assertIn("command(gh secret set)", permissions["ask"])

    def test_antigravity_rules_are_translated_from_claude(self):
        module = load_module(
            "antigravity_install_test", REPO_ROOT / "antigravity/install.py"
        )
        self.assertEqual(
            module.agy_rule("Bash(gh auth token *)"), "command(gh auth token)"
        )
        self.assertEqual(
            module.agy_rule("Bash(git clean -f*)"), "command(regex:git clean \\-f.*)"
        )
        self.assertEqual(module.agy_rule("mcp__*"), "mcp(*)")
        for untranslatable in (
            "Bash(find *-delete*)",
            "Bash(gh api *DELETE*)",
            "CronList",
        ):
            self.assertIsNone(module.agy_rule(untranslatable), untranslatable)
        kept = module.add_permission_rules(
            {"allow": ["command(ls)"], "deny": ["command(x)"]}
        )
        self.assertEqual(kept["allow"], ["command(ls)"])
        self.assertEqual(kept["deny"][0], "command(x)")

    def test_antigravity_settings_name_themes_that_exist(self):
        # agy ignores all of settings.json, the sandbox included, when a
        # colour scheme it names does not load.
        module = load_module(
            "antigravity_install_test", REPO_ROOT / "antigravity/install.py"
        )
        for key, light in (("lightColorScheme", True), ("darkColorScheme", False)):
            name = module.MANAGED_SETTINGS[key]
            theme = json.loads(
                (REPO_ROOT / "antigravity/themes" / f"{name}.json").read_text()
            )
            self.assertEqual((theme["name"], theme["light"]), (name, light))

    def test_copilot_settings_are_managed_and_others_kept(self):
        module = load_module("copilot_install_test", REPO_ROOT / "copilot/install.py")
        with tempfile.TemporaryDirectory() as tmpdir:
            settings_json = Path(tmpdir) / "settings.json"
            settings_json.write_text(json.dumps({"effortLevel": "m", "theme": "auto"}))
            with (
                patch.object(module, "write_file") as write_file,
                patch.object(module, "success"),
            ):
                module.write_settings(settings_json)
            written = json.loads(write_file.call_args.args[1])
        self.assertEqual(written, {"effortLevel": "m", **module.managed_settings()})
        self.assertIs(written["includeCoAuthoredBy"], False)

    def test_copilot_nested_settings_keep_other_keys(self):
        module = load_module("copilot_install_test", REPO_ROOT / "copilot/install.py")

        merged = module.merge_settings(
            {"footer": {"showQuota": True, "showBranch": True}},
            module.MANAGED_SETTINGS,
        )

        self.assertTrue(merged["footer"]["showQuota"])
        self.assertFalse(merged["footer"]["showBranch"])

    def test_copilot_guardrails_follow_claude_code(self):
        module = load_module("copilot_install_test", REPO_ROOT / "copilot/install.py")

        rules = module.deny_tool_rules()

        self.assertIn("shell(git reset --hard:*)", rules)
        self.assertIn("shell(git clean -f:*)", rules)
        self.assertFalse([rule for rule in rules if "*-delete" in rule])
        self.assertIn("find *-delete*", module.judge_instructions())

    def test_copilot_sandbox_paths_added_by_hand_are_kept(self):
        module = load_module("copilot_install_test", REPO_ROOT / "copilot/install.py")

        merged = module.merge_settings(
            {"readonlyPaths": ["~/mine"]}, {"readonlyPaths": ["~/managed"]}
        )

        self.assertEqual(merged["readonlyPaths"], ["~/mine", "~/managed"])

    def test_copilot_sandbox_is_left_to_the_user_and_hides_the_signing_key(self):
        module = load_module("copilot_install_test", REPO_ROOT / "copilot/install.py")
        with tempfile.TemporaryDirectory() as tmpdir:
            ssh = Path(tmpdir) / ".ssh"
            ssh.mkdir()
            (ssh / "config.ai").write_text("IdentityFile ~/.ssh/ai_key\n")
            (ssh / "ai_key").write_text("private")
            (ssh / "ai_key.pub").write_text("public")

            sandbox = module.sandbox_settings(Path(tmpdir))

        self.assertNotIn("enabled", sandbox)
        readonly = sandbox["userPolicy"]["filesystem"]["readonlyPaths"]
        self.assertEqual(readonly, ["~/.ssh/config.ai", "~/.ssh/ai_key.pub"])

    def test_copilot_settings_with_comments_are_left_alone(self):
        module = load_module("copilot_install_test", REPO_ROOT / "copilot/install.py")
        with tempfile.TemporaryDirectory() as tmpdir:
            settings_json = Path(tmpdir) / "settings.json"
            settings_json.write_text('// mine\n{"model": "m"}\n')
            with (
                patch.object(module, "write_file") as write_file,
                patch.object(module, "warn"),
            ):
                module.write_settings(settings_json)
        write_file.assert_not_called()

    def test_gemini_cleanup_leaves_what_antigravity_shares(self):
        module = load_module("gemini_install_test", REPO_ROOT / "gemini/install.py")
        with tempfile.TemporaryDirectory() as tmpdir:
            gemini_dir = Path(tmpdir) / ".gemini"
            shared = [
                "GEMINI.md",
                "config/config.json",
                "antigravity-cli/settings.json",
            ]
            for name in [*shared, "settings.json", "oauth_creds.json"]:
                (gemini_dir / name).parent.mkdir(parents=True, exist_ok=True)
                (gemini_dir / name).write_text("{}")
            (gemini_dir / "skills").symlink_to(module.SKILLS_DIR)
            with (
                patch.object(module, "backup_file") as backup_file,
                patch.object(module, "is_dry_run", return_value=False),
                patch.object(module, "info"),
            ):
                module.clean_settings(gemini_dir)
            moved = {
                c.args[0].relative_to(gemini_dir).as_posix()
                for c in backup_file.call_args_list
            }
            self.assertFalse((gemini_dir / "skills").is_symlink())
        self.assertTrue({"settings.json", "oauth_creds.json"} <= moved)
        self.assertFalse(moved & {"GEMINI.md", "config", "antigravity-cli"})


def codex_rules(path):
    """(pattern, decision) for each prefix_rule in a Codex rules file."""
    rules = []
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "prefix_rule":
            kwargs = {kw.arg: ast.literal_eval(kw.value) for kw in node.keywords}
            rules.append((kwargs["pattern"], kwargs["decision"]))
    return rules


def codex_decision(rules, command):
    """Codex prefix matching: strictest matching rule wins; no match stays sandboxed."""
    argv = shlex.split(command)
    order = ["allow", "prompt", "forbidden"]
    best = "sandboxed"
    for pattern, decision in rules:
        if len(argv) < len(pattern):
            continue
        matches = all(
            arg in (part if isinstance(part, list) else [part])
            for part, arg in zip(pattern, argv)
        )
        stricter = best == "sandboxed" or order.index(decision) > order.index(best)
        if matches and stricter:
            best = decision
    return best


def glob_matches(pattern, command, trailing_space_star_matches_bare=False):
    if trailing_space_star_matches_bare and pattern.endswith(" *"):
        regex = re.escape(pattern[:-2]).replace(r"\*", ".*") + "( .*)?"
    else:
        regex = re.escape(pattern).replace(r"\*", ".*")
    return re.fullmatch(regex, command, re.DOTALL) is not None


def opencode_decision(rules, resource, action="shell"):
    """Lexical V2 rule check only, not the scanner or live permission engine."""
    decision = None
    for rule in rules:
        if glob_matches(rule["action"], action) and glob_matches(
            rule["resource"], resource, trailing_space_star_matches_bare=True
        ):
            decision = rule["effect"]
    return decision


def claude_decision(permissions, command):
    """Claude Code Bash rules: deny beats ask beats allow; else the classifier."""
    for kind in ("deny", "ask", "allow"):
        for rule in permissions.get(kind, []):
            if rule.startswith("Bash(") and glob_matches(
                rule[len("Bash(") : -1], command, trailing_space_star_matches_bare=True
            ):
                return kind
    return "classifier"


# Commands that execute repository code (build scripts, test files,
# package.json scripts, mise task bodies, rust-toolchain.toml paths) or
# write/print things they should not.
REPO_CODE_RUNNERS = [
    "cargo build",
    "cargo test --all",
    "cargo check",
    "cargo clippy",
    "cargo doc",
    "cargo fmt --check",
    "cargo --version",
    "rustc --version",
    "go test ./...",
    "go build ./...",
    "go vet ./...",
    "pnpm test",
    "pnpm build",
    "pnpm lint",
    "pnpm typecheck",
    "uv run pytest",
    "uv run ruff check .",
    "uv run basedpyright",
    "python3 -m py_compile x.py",
]
FILE_WRITES_AND_EXEC = [
    "find -exec sh -c id ;",
    "find . -exec sh -c id ;",
    "find . -execdir sh -c id ;",
    "find . -ok sh -c id ;",
    "find . -delete",
    "find . -maxdepth 0 -fprintf /tmp/x payload",
    "find . -fls /tmp/x",
    "git log -1 --format=%B --output=/tmp/x",
    "git diff --output=/tmp/x",
    "git show HEAD --output=/tmp/x",
]
GH_API_WRITES = [
    "gh api repos/o/r/contents/f -X PUT -f message=x -f content=y",
    "gh api repos/o/r/git/refs/heads/main --method PATCH -F force=true",
    "gh api repos/o/r/git/refs/heads/main --input body.json",
]


class AgentAllowRuleTests(unittest.TestCase):
    """Allow rules must not let repository code or dangerous flags through.

    See docs/AGENT_SANDBOX_TRUST_MODEL.md section 3 for what each agent's
    rule language means.
    """

    def test_codex_runs_repo_code_and_dangerous_flags_inside_the_sandbox(self):
        rules = codex_rules(REPO_ROOT / "codex/rules/dotfiles.rules")
        for command in [
            *REPO_CODE_RUNNERS,
            *FILE_WRITES_AND_EXEC,
            "mise tasks run build",
            "mise run build",
            "mise doctor",
        ]:
            with self.subTest(command=command):
                self.assertEqual(codex_decision(rules, command), "sandboxed")

    def test_codex_blocks_token_revealing_commands(self):
        rules = codex_rules(REPO_ROOT / "codex/rules/dotfiles.rules")
        for command in [
            "gh auth token",
            "gh auth status --show-token",
            "gh auth status -t",
            "gh auth git-credential get",
            "git credential fill",
        ]:
            with self.subTest(command=command):
                self.assertEqual(codex_decision(rules, command), "forbidden")
        # Later positions are not visible to a prefix rule; they must at
        # least not be allowed outside the sandbox.
        self.assertEqual(
            codex_decision(rules, "gh auth status -h github.com -t"), "sandboxed"
        )

    def test_codex_keeps_the_host_git_and_gh_commands(self):
        rules = codex_rules(REPO_ROOT / "codex/rules/dotfiles.rules")
        for command in ["git status", "git commit -m x", "gh pr view 1", "ls -la"]:
            with self.subTest(command=command):
                self.assertEqual(codex_decision(rules, command), "allow")

    def test_codex_reviews_amend_without_allowing_hook_bypass(self):
        rules = codex_rules(REPO_ROOT / "codex/rules/dotfiles.rules")
        self.assertEqual(codex_decision(rules, "git commit --amend -m x"), "prompt")
        self.assertEqual(
            codex_decision(rules, "git commit --no-verify -m x"), "forbidden"
        )
        self.assertEqual(codex_decision(rules, "git push --force"), "forbidden")

    def test_codex_saved_approvals_do_not_bypass_task_runner_sandbox(self):
        rules = codex_rules(REPO_ROOT / "codex/rules/dotfiles.rules")
        rules += codex_rules(REPO_ROOT / "codex/rules/default.rules")
        self.assertEqual(codex_decision(rules, "mise run check"), "sandboxed")
        self.assertEqual(codex_decision(rules, "git push"), "allow")
        self.assertEqual(codex_decision(rules, "git push --force"), "forbidden")

    def test_this_repository_has_no_codex_allow_rules(self):
        # check.py runs tests/ and install.py, which the sandboxed agent can edit.
        rules = codex_rules(REPO_ROOT / ".codex/rules/default.rules")
        self.assertEqual([r for r in rules if r[1] == "allow"], [])

    def test_opencode_asks_before_running_repo_code(self):
        config = json.loads((REPO_ROOT / "opencode/opencode.json.symlink").read_text())
        rules = config["permissions"]
        self.assertNotIn("permission", config)
        self.assertEqual(
            rules[0], {"action": "shell", "resource": "*", "effect": "ask"}
        )
        for command in [*REPO_CODE_RUNNERS, *GH_API_WRITES]:
            with self.subTest(command=command):
                self.assertEqual(opencode_decision(rules, command), "ask")
        for command in FILE_WRITES_AND_EXEC:
            with self.subTest(command=command):
                self.assertEqual(opencode_decision(rules, command), "deny")
        for command in ["git status", "ls", "ls -la", "git log --oneline"]:
            with self.subTest(command=command):
                self.assertEqual(opencode_decision(rules, command), "allow")

    def test_opencode_has_no_gh_api_allow(self):
        config = json.loads((REPO_ROOT / "opencode/opencode.json.symlink").read_text())
        for rule in config["permissions"]:
            if rule["action"] == "shell" and rule["resource"].startswith("gh api"):
                self.assertNotEqual(rule["effect"], "allow", rule)

    def test_opencode_reviews_mutations_and_command_prefix_neighbours(self):
        config = json.loads((REPO_ROOT / "opencode/opencode.json.symlink").read_text())
        for command in [
            "git branch -D topic",
            "git add x",
            "git commit -m x",
            "git rm x",
            "git pull --rebase",
            "git push",
            "head x",
            "find . -name x",
            "lsof",
            "lsattr",
            "git status-other",
            "gh pr viewer",
            "go env -w GOPROXY=direct",
            "go env -json -w GOPROXY=direct",
            "go env -u GOPROXY",
            "go env -json -u GOPROXY",
        ]:
            with self.subTest(command=command):
                self.assertEqual(
                    opencode_decision(config["permissions"], command), "ask"
                )

    def test_opencode_denies_history_flags_in_later_positions(self):
        config = json.loads((REPO_ROOT / "opencode/opencode.json.symlink").read_text())
        for command in [
            "git commit --amend -m x",
            "git commit -m x --amend",
            "git commit --no-verify -m x",
            "git commit -m x --no-verify",
            "git commit --amend --no-verify",
            "git commit --no-verify --amend",
            "git reset HEAD --hard",
            "git push origin --force-with-lease",
        ]:
            with self.subTest(command=command):
                self.assertEqual(
                    opencode_decision(config["permissions"], command), "deny"
                )

    def test_opencode_global_policies_cover_hook_bypass_and_token_routes(self):
        config = json.loads((REPO_ROOT / "opencode/opencode.json.symlink").read_text())
        for command in [
            "git commit -m x --no-verify",
            "git commit -n -m x",
            "git commit -m x -n",
            "git push --no-verify",
            "git push origin --no-verify",
            "git credential",
            "git credential fill",
            "gh auth token",
            "gh auth git-credential get",
            "gh auth status --show-token",
            "gh auth status -h github.com -t",
            "gh auth status -at",
            "gh auth status -ta",
        ]:
            with self.subTest(command=command):
                self.assertEqual(
                    opencode_decision(
                        config["policies"], f"shell:{command}", "tool.use"
                    ),
                    "deny",
                )
        self.assertIsNone(
            opencode_decision(config["policies"], "shell:gh auth status", "tool.use")
        )

    def test_opencode_reviewer_is_read_only_without_a_model_override(self):
        config = json.loads((REPO_ROOT / "opencode/opencode.json.symlink").read_text())
        agent = config["agents"]["reviewer"]
        self.assertNotIn("model", agent)
        self.assertEqual(agent["mode"], "subagent")
        rules = config["permissions"] + agent["permissions"]
        for action in (
            "shell",
            "edit",
            "websearch",
            "webfetch",
            "subagent",
            "opencode_api",
        ):
            with self.subTest(action=action):
                self.assertEqual(opencode_decision(rules, "*", action), "deny")
        for action in ("read", "glob", "grep"):
            self.assertEqual(opencode_decision(rules, "src/main.py", action), "allow")
        self.assertEqual(opencode_decision(rules, ".env", "read"), "ask")
        self.assertEqual(opencode_decision(rules, ".env.local", "read"), "ask")
        self.assertEqual(opencode_decision(rules, ".env.example", "read"), "allow")
        self.assertEqual(opencode_decision(rules, "*", "external_directory"), "ask")

    def test_opencode_cli_keeps_manual_prompts_and_visible_mini_tools(self):
        config = json.loads((REPO_ROOT / "opencode/cli.json.symlink").read_text())
        self.assertEqual(config["session"]["permissions"], "prompt")
        self.assertEqual(config["mini"]["tools"], "show")
        self.assertEqual(config["tabs"]["mode"], "off")
        self.assertEqual(config["theme"]["name"], "lsd-warm")
        self.assertEqual(config["attention"], {"notifications": True, "sound": False})
        self.assertNotEqual(config["keybinds"]["session.aside"], "<leader>i")

    def test_claude_denies_dangerous_flags_and_token_routes(self):
        permissions = json.loads((REPO_ROOT / "claude/settings.json.base").read_text())[
            "permissions"
        ]
        for command in [
            *FILE_WRITES_AND_EXEC,
            "gh auth status --show-token",
            "gh auth status -h github.com -t",
            "gh auth status -at",
            "git credential fill",
        ]:
            with self.subTest(command=command):
                self.assertEqual(claude_decision(permissions, command), "deny")
        self.assertEqual(claude_decision(permissions, "gh auth status"), "allow")
        self.assertEqual(claude_decision(permissions, "find . -name x"), "allow")

    def test_claude_never_auto_approves_gh_api_writes(self):
        permissions = json.loads((REPO_ROOT / "claude/settings.json.base").read_text())[
            "permissions"
        ]
        self.assertFalse(
            [r for r in permissions["allow"] if r.startswith("Bash(gh api")]
        )
        for command in GH_API_WRITES:
            with self.subTest(command=command):
                self.assertEqual(claude_decision(permissions, command), "ask")

    def test_project_claude_settings_allow_only_the_exact_zsh_smoke_test(self):
        allow = json.loads((REPO_ROOT / ".claude/settings.json").read_text())[
            "permissions"
        ]["allow"]
        zsh_rules = [r for r in allow if r.startswith("Bash(zsh")]
        self.assertEqual(
            zsh_rules, ["Bash(zsh -c 'source ~/.zshrc && echo \"Success\"')"]
        )


if __name__ == "__main__":
    unittest.main()
