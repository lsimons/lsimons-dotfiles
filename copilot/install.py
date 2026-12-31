#!/usr/bin/env python3
"""Installation script for GitHub Copilot CLI"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "script"))
from helpers import (
    SKILLS_DIR,
    ensure_package,
    info,
    install_npm_tool,
    install_symlinks,
    is_dry_run,
    link_directory,
    parse_dry_run,
    render_agents_md,
    success,
    warn,
    write_file,
)

# Powers the monthly $-spend segment in the status line, as for Claude Code.
CCUSAGE_SPEC = "npm:ccusage@20"

# The keys of Copilot CLI's settings.json that these dotfiles own.
MANAGED_SETTINGS = {
    # Copilot Fusion, which routes each request to a model. The settings file
    # calls it "auto"; autoTier is its routing profile.
    "model": "auto",
    "autoTier": "balance",
    # Off, or Copilot adds its own Co-authored-by trailer, which fights the
    # attribution line in the compiled instructions.
    "includeCoAuthoredBy": False,
    # "default" uses the terminal's own ANSI colours, so Ghostty's LSD Warm
    # themes carry over. Copilot has no custom theme files.
    "theme": "default",
    # New sessions keep working until the task is done. A request that would
    # prompt is denied there.
    "defaultMode": "autopilot",
    # A model approves the requests it judges safe (costs AI credits). It is
    # not a security boundary.
    "defaultPermissionMode": "assisted",
    "statusLine": {"type": "command", "command": "~/.copilot/statusline.sh"},
    # Less noise: no tab bar, and nothing in the footer that the status line
    # already shows.
    "tabs": {"enabled": False},
    "footer": {"showDirectory": False, "showBranch": False, "showAiUsed": False},
}


def merge_settings(current, managed):
    """Return current with managed applied, key by key inside objects."""
    merged = dict(current)
    for key, value in managed.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            value = merge_settings(merged[key], value)
        merged[key] = value
    return merged


def write_settings(settings_json):
    """Set MANAGED_SETTINGS and leave the other keys alone.

    Copilot writes other keys (model, allowedUrls, ...) itself. It reads the
    file as JSONC; one with comments is left untouched, to keep them.
    """
    settings = {}
    if settings_json.exists():
        try:
            settings = json.loads(settings_json.read_text())
        except json.JSONDecodeError:
            warn(f"{settings_json} is not plain JSON; not changing it")
            return
    updated = merge_settings(settings, MANAGED_SETTINGS)
    if updated == settings:
        success("Copilot CLI settings already up to date")
        return
    write_file(settings_json, json.dumps(updated, indent=2) + "\n", mode=0o600)
    success("Updated Copilot CLI settings")


def install_copilot_cli():
    """Install the GitHub Copilot CLI."""
    info("Installing copilot-cli...")

    if not ensure_package(
        "copilot-cli",
        brew="copilot-cli",
        mise="copilot",
        command="copilot",
    ):
        return 1
    return 0


def configure_copilot():
    """Link the instructions, skills and status line, and write settings."""
    home = Path.home()
    copilot_dir = home / ".copilot"
    instructions_md = copilot_dir / "copilot-instructions.md"

    # Ensure ~/.copilot exists
    if not is_dry_run():
        copilot_dir.mkdir(parents=True, exist_ok=True)

    render_agents_md(instructions_md)
    link_directory(SKILLS_DIR, copilot_dir / "skills")
    install_symlinks(Path(__file__).resolve().parent)
    write_settings(copilot_dir / "settings.json")


def main():
    parse_dry_run()
    info("Setting up GitHub Copilot CLI...")

    result = install_copilot_cli()
    if result != 0:
        return result

    if not install_npm_tool(CCUSAGE_SPEC):
        warn("Failed to install ccusage; status line monthly cost will be hidden")

    configure_copilot()
    return 0


if __name__ == "__main__":
    sys.exit(main())
