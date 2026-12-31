#!/usr/bin/env python3
"""Uninstall Gemini CLI, which Antigravity CLI replaces (see antigravity/)."""

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'script'))
from helpers import (
    SKILLS_DIR,
    backup_file,
    brew_uninstall,
    command_exists,
    dry,
    error,
    info,
    is_dry_run,
    npm_global_installed,
    npm_uninstall_global,
    parse_dry_run,
    success,
)

PACKAGE = '@google/gemini-cli'
MISE_TOOL = f'npm:{PACKAGE}'

# What Gemini CLI alone keeps in ~/.gemini. Antigravity shares the directory,
# so GEMINI.md, config/ and antigravity-cli/ must stay where they are.
GEMINI_ONLY = (
    'settings.json',
    'oauth_creds.json',
    'google_accounts.json',
    'state.json',
    'projects.json',
    'trustedFolders.json',
    'history',
    'tmp',
)


def mise_has_gemini():
    """True if mise has Gemini CLI installed or requested."""
    result = subprocess.run(
        ['mise', 'ls', '--json', MISE_TOOL], capture_output=True, text=True, check=True
    )
    return bool(json.loads(result.stdout))


def uninstall_mise_tool():
    if is_dry_run():
        dry(f"would remove {MISE_TOOL} from mise if present")
        return True
    if not command_exists('mise') or not mise_has_gemini():
        return True
    info("Removing the mise Gemini CLI...")
    # unuse drops it from the global config and prunes it; uninstall catches
    # an installed version that the global config no longer names.
    subprocess.run(['mise', 'unuse', '-g', MISE_TOOL], check=True)
    if mise_has_gemini():
        subprocess.run(['mise', 'uninstall', '--all', MISE_TOOL], check=True)
    return True


def uninstall_gemini():
    """Remove every way an earlier version of these dotfiles installed it."""
    ok = brew_uninstall('gemini-cli')
    try:
        ok = uninstall_mise_tool() and ok
    except (subprocess.CalledProcessError, json.JSONDecodeError) as exc:
        error(f"Could not remove {MISE_TOOL}: {exc}")
        ok = False
    if npm_global_installed(PACKAGE):
        ok = npm_uninstall_global(PACKAGE) and ok
    return ok


def clean_settings(gemini_dir):
    """Move Gemini CLI's own files to the dotfiles backup directory."""
    for name in GEMINI_ONLY:
        backup_file(gemini_dir / name)

    # The CLI-only skills link; antigravity/ links config/skills instead, and
    # agy would read both. Anything else at that path is not ours to move.
    skills = gemini_dir / 'skills'
    if skills.is_symlink() and skills.resolve() == SKILLS_DIR.resolve():
        if is_dry_run():
            dry(f"would remove {skills}")
        else:
            skills.unlink()
            info(f"Removed {skills}")


def main():
    parse_dry_run()
    info("Removing Gemini CLI...")

    if not uninstall_gemini():
        error("Failed to uninstall Gemini CLI")
        return 1

    clean_settings(Path.home() / '.gemini')
    success("Gemini CLI removed")
    return 0


if __name__ == '__main__':
    sys.exit(main())
