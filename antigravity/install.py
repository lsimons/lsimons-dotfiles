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
    is_dry_run,
    link_directory,
    parse_dry_run,
    render_agents_md,
    success,
    warn,
    write_file,
)


def enable_sandbox(settings_json):
    """Set enableTerminalSandbox in Antigravity CLI's settings.json.

    Agent commands then run inside agy's OS sandbox. Only this one key is
    managed; agy writes others (trusted workspaces, model, ...) itself.
    """
    settings = {}
    if settings_json.exists():
        try:
            settings = json.loads(settings_json.read_text())
        except json.JSONDecodeError:
            warn(f"{settings_json} is not plain JSON; set enableTerminalSandbox to true by hand")
            return
    if settings.get('enableTerminalSandbox') is True:
        success("Antigravity CLI terminal sandbox already on")
        return
    settings['enableTerminalSandbox'] = True
    write_file(settings_json, json.dumps(settings, indent=2) + '\n')
    success("Turned on the Antigravity CLI terminal sandbox")


def configure_antigravity():
    # Antigravity keeps Gemini CLI's ~/.gemini directory.
    gemini_dir = Path.home() / '.gemini'

    if not is_dry_run():
        gemini_dir.mkdir(parents=True, exist_ok=True)

    render_agents_md(gemini_dir / 'GEMINI.md')
    # config/skills is the global location the CLI, app and IDE all read.
    link_directory(SKILLS_DIR, gemini_dir / 'config' / 'skills')
    enable_sandbox(gemini_dir / 'antigravity-cli' / 'settings.json')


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

    configure_antigravity()
    return 0


if __name__ == '__main__':
    sys.exit(main())
