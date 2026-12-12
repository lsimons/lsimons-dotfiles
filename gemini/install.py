#!/usr/bin/env python3
"""Installation script for Gemini CLI"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'script'))
from helpers import (
    SKILLS_DIR,
    brew_is_installed,
    brew_uninstall,
    error,
    info,
    install_npm_tool,
    is_dry_run,
    link_directory,
    parse_dry_run,
    render_agents_md,
    success,
    warn,
    write_file,
)

# Installed through mise's npm backend so the 7-day minimum_release_age
# applies. Below 1.0 every minor may break, so the prefix is major.minor
# (see install_npm_tool). Renovate bumps it.
GEMINI_SPEC = 'npm:@google/gemini-cli@0.72'


def disable_auto_update(settings_json):
    """Set general.enableAutoUpdate to false in ~/.gemini/settings.json.

    Gemini CLI updates itself on start-up. For any install it does not
    recognise as Homebrew, pnpm, yarn, bun or Volta (a mise npm tool
    included) it runs `npm install -g @google/gemini-cli@latest`, which
    would put an unpinned copy without the release-age soak back into the
    active node. mise upgrades it instead. Only this one key is managed;
    the rest of the file is left alone.
    """
    settings = {}
    if settings_json.exists():
        try:
            settings = json.loads(settings_json.read_text())
        except json.JSONDecodeError:
            warn(f"{settings_json} is not plain JSON; set general.enableAutoUpdate to false by hand")
            return
    general = settings.setdefault('general', {})
    if general.get('enableAutoUpdate') is False:
        success("Gemini CLI auto-update already off")
        return
    general['enableAutoUpdate'] = False
    write_file(settings_json, json.dumps(settings, indent=2) + '\n')
    success("Turned off Gemini CLI auto-update")


def configure_gemini():
    home = Path.home()
    gemini_dir = home / '.gemini'
    gemini_md = gemini_dir / 'GEMINI.md'

    if not is_dry_run():
        gemini_dir.mkdir(parents=True, exist_ok=True)

    render_agents_md(gemini_md)
    link_directory(SKILLS_DIR, gemini_dir / 'skills')
    disable_auto_update(gemini_dir / 'settings.json')


def main():
    parse_dry_run()
    info("Installing Gemini CLI...")

    # Migrate away from the Homebrew gemini-cli, which has a hard-coded
    # /opt/homebrew/opt/node shebang that breaks once node is managed by mise.
    if brew_is_installed('gemini-cli'):
        info("Removing Homebrew gemini-cli (replacing with the mise npm tool)...")
        if not brew_uninstall('gemini-cli'):
            warn("Failed to uninstall Homebrew gemini-cli; continuing anyway")

    if install_npm_tool(GEMINI_SPEC):
        success("Gemini CLI installed")
    else:
        error("Failed to install Gemini CLI")
        return 1

    configure_gemini()
    return 0


if __name__ == '__main__':
    sys.exit(main())
