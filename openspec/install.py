#!/usr/bin/env python3
"""Installation script for openspec"""

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'script'))
from helpers import (
    brew_is_installed,
    error,
    info,
    install_npm_tool,
    parse_dry_run,
    run_cmd,
    success,
    warn,
)

# Installed through mise's npm backend so the 7-day minimum_release_age
# applies; the version is a major prefix on purpose (see install_npm_tool).
# Renovate bumps it.
OPENSPEC_SPEC = 'npm:@fission-ai/openspec@2'


def uninstall_brew_openspec():
    """Remove the legacy Homebrew openspec so the mise-managed copy wins on PATH."""
    if not brew_is_installed('openspec'):
        return
    info("Removing legacy Homebrew openspec...")
    try:
        run_cmd(['brew', 'uninstall', 'openspec'], check=True)
        success("Uninstalled brew openspec")
    except subprocess.CalledProcessError:
        warn("Failed to uninstall brew openspec; continuing")


def main():
    parse_dry_run()
    info("Installing openspec...")

    uninstall_brew_openspec()

    if not install_npm_tool(OPENSPEC_SPEC):
        error(f"Failed to install {OPENSPEC_SPEC} via mise")
        return 1

    success("openspec installed")
    return 0


if __name__ == '__main__':
    sys.exit(main())
