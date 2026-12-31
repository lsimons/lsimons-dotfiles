#!/usr/bin/env python3
"""Installation script for Google Antigravity CLI (`agy`)"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'script'))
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
CCUSAGE_SPEC = 'npm:ccusage@20'

# The keys of Antigravity CLI's settings.json that these dotfiles own.
MANAGED_SETTINGS = {
    # Agent commands run inside agy's OS sandbox.
    'enableTerminalSandbox': True,
    # Follow the terminal's background, like Ghostty does.
    'colorScheme': 'adaptive',
    'lightColorScheme': 'lsd-warm-light',
    'darkColorScheme': 'lsd-warm-dark',
    'statusLine': {'type': 'command', 'command': '~/.gemini/antigravity-cli/statusline.sh'},
}


def write_settings(settings_json):
    """Set MANAGED_SETTINGS in settings.json and leave the rest alone.

    agy writes other keys (trusted workspaces, model, ...) itself.
    """
    settings = {}
    if settings_json.exists():
        try:
            settings = json.loads(settings_json.read_text())
        except json.JSONDecodeError:
            warn(f"{settings_json} is not plain JSON; not changing it")
            return
    if all(settings.get(key) == value for key, value in MANAGED_SETTINGS.items()):
        success("Antigravity CLI settings already up to date")
        return
    settings.update(MANAGED_SETTINGS)
    write_file(settings_json, json.dumps(settings, indent=2) + '\n')
    success("Updated Antigravity CLI settings")


def configure_antigravity():
    # Antigravity keeps Gemini CLI's ~/.gemini directory.
    gemini_dir = Path.home() / '.gemini'

    if not is_dry_run():
        gemini_dir.mkdir(parents=True, exist_ok=True)

    render_agents_md(gemini_dir / 'GEMINI.md')
    # config/skills is the global location the CLI, app and IDE all read.
    link_directory(SKILLS_DIR, gemini_dir / 'config' / 'skills')
    cli_dir = gemini_dir / 'antigravity-cli'
    topic_dir = Path(__file__).resolve().parent
    link_directory(topic_dir / 'themes', cli_dir / 'themes')
    install_symlinks(topic_dir)
    write_settings(cli_dir / 'settings.json')


def main():
    parse_dry_run()
    info("Installing Antigravity CLI...")

    if not ensure_package(
        "Antigravity CLI",
        brew='antigravity-cli',
        cask=True,
        mise='agy',
        command='agy',
    ):
        return 1

    if not install_npm_tool(CCUSAGE_SPEC):
        warn("Failed to install ccusage; status line cost segment will be hidden")

    configure_antigravity()
    return 0


if __name__ == '__main__':
    sys.exit(main())
