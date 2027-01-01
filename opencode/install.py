#!/usr/bin/env python3
"""Installation script for OpenCode 2"""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "script"))
from helpers import (
    IS_MACOS,
    SKILLS_DIR,
    brew_uninstall,
    dry,
    ensure_package,
    error,
    info,
    is_dry_run,
    link_directory,
    link_file,
    link_or_merge_json,
    parse_dry_run,
    private_overlay,
    render_agents_md,
    run_cmd,
    success,
)

TAP = "anomalyco/tap"
FORMULA = f"{TAP}/opencode-v2"
MISE_TOOL = "opencode@2"


def opencode_command():
    """Return the argv prefix that runs the installed OpenCode.

    A tool mise has only just installed may not be on PATH yet.
    """
    if shutil.which("opencode"):
        return ["opencode"]
    return ["mise", "exec", MISE_TOOL, "--", "opencode"]


def opencode_major():
    """Return the major version of the `opencode` on PATH, or None."""
    if not shutil.which("opencode"):
        return None
    result = subprocess.run(
        ["opencode", "--version"], capture_output=True, text=True, check=False
    )
    match = re.search(r"\bv?(\d+)\.\d+", result.stdout)
    return int(match.group(1)) if match else None


def replace_v1_formula():
    """Trust the v2 formula and remove v1, which installs the same binary.

    Homebrew refuses to load formulae from untrusted third-party taps. Only
    this formula is trusted, not the whole tap.
    """
    try:
        run_cmd(["brew", "tap", TAP])
        run_cmd(["brew", "trust", "--formula", FORMULA])
    except (OSError, subprocess.CalledProcessError) as exc:
        error(f"Failed to trust {FORMULA}: {exc}")
        return False
    return brew_uninstall("opencode")


def install_opencode():
    """Install OpenCode 2 from brew or mise, replacing OpenCode 1."""
    info("Installing OpenCode...")

    if not is_dry_run() and (opencode_major() or 0) >= 2:
        success("OpenCode 2 already installed")
        return 0

    if IS_MACOS and not replace_v1_formula():
        return 1

    # No command= probe: v1 has the same command name and would satisfy it.
    if not ensure_package("OpenCode 2", brew=FORMULA, mise=MISE_TOOL):
        return 1

    if not is_dry_run() and opencode_major() not in (None, 2):
        error(
            f"{shutil.which('opencode')} is not OpenCode 2; "
            "remove it or fix PATH, then rerun"
        )
        return 1
    return 0


def disable_shared_service():
    """Give every `opencode` its own private server.

    OpenCode 2 runs tools and model calls in a shared background service that
    does not get the environment of the shell it is used from. rc.sh passes
    LITELLM_API_KEY and GIT_CONFIG_GLOBAL that way; a private server inherits
    them, and the key does not outlive the session in a daemon.
    """
    try:
        run_cmd([*opencode_command(), "service", "set", "disabled", "true"])
    except (OSError, subprocess.CalledProcessError) as exc:
        error(f"Failed to disable the OpenCode background service: {exc}")
        return False
    return True


def configure_opencode():
    """Configure OpenCode symlinks."""
    home = Path.home()
    xdg_config_home = Path(os.environ.get("XDG_CONFIG_HOME", home / ".config"))
    dotfiles = home / ".dotfiles"
    opencode_dir = xdg_config_home / "opencode"
    agents_md = opencode_dir / "AGENTS.md"
    config_json = opencode_dir / "opencode.json"
    legacy_config_json = opencode_dir / "config.json"
    cli_json = opencode_dir / "cli.json"
    cli_json_source = dotfiles / "opencode" / "cli.json.symlink"
    legacy_tui_json = opencode_dir / "tui.json"
    themes_source = dotfiles / "opencode" / "themes"

    if not is_dry_run():
        opencode_dir.mkdir(parents=True, exist_ok=True)

    render_agents_md(agents_md)
    # The LiteLLM provider and default models come from the private overlay.
    # Read from this checkout: ~/.dotfiles does not exist yet in a dry run.
    link_or_merge_json(
        Path(__file__).resolve().parent / "opencode.json.symlink",
        config_json,
        private_overlay("opencode", "opencode.json"),
    )
    link_file(cli_json_source, cli_json)
    link_directory(themes_source, opencode_dir / "themes")
    link_directory(SKILLS_DIR, opencode_dir / "skills")
    # Link only our plugin, never replace the directory containing other plugins.
    link_directory(
        dotfiles / "opencode" / "plugins" / "context-bar",
        opencode_dir / "plugins" / "context-bar",
    )

    # OpenCode 2 reads cli.json instead of tui.json.
    for legacy in (legacy_config_json, legacy_tui_json):
        if legacy.is_symlink():
            if is_dry_run():
                dry(f"would remove legacy symlink {legacy}")
            else:
                legacy.unlink()


def main():
    parse_dry_run()
    info("Setting up OpenCode...")

    result = install_opencode()
    if result != 0:
        return result

    configure_opencode()
    return 0 if disable_shared_service() else 1


if __name__ == "__main__":
    sys.exit(main())
