#!/usr/bin/env python3
"""Install Node.js (via mise) + pnpm (via corepack)."""

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'script'))
from helpers import (
    command_exists,
    error,
    info,
    is_dry_run,
    mise_use,
    parse_dry_run,
    success,
)

# The pnpm that corepack runs outside a project with its own
# `packageManager` field. Without a pin, corepack's first `pnpm` call
# fetches whatever npm's `latest` tag names (no release-age soak) and
# records it as the default. `corepack install -g` records this version
# instead. Exact on purpose: given a range, corepack would pick the newest
# match itself, with no soak.
# Renovate bumps it (custom manager in renovate.json), after its 7-day
# minimumReleaseAge.
# renovate: datasource=npm depName=pnpm
PNPM_VERSION = "12.27.0"


def main():
    parse_dry_run()
    info("Installing Node.js via mise...")

    if not command_exists('mise') and not is_dry_run():
        error("mise not found; install the 'mise' topic first")
        return 1

    if not mise_use('node@24'):
        error("Failed to install Node.js via mise")
        return 1

    info(f"Enabling pnpm {PNPM_VERSION} via corepack...")
    for cmd in (
        ['corepack', 'enable', 'pnpm'],
        ['corepack', 'install', '--global', f'pnpm@{PNPM_VERSION}'],
    ):
        if is_dry_run():
            info(f"[dry-run] would run: mise exec -- {' '.join(cmd)}")
            continue
        try:
            subprocess.run(['mise', 'exec', '--', *cmd], check=True)
        except subprocess.CalledProcessError:
            error(f"Failed to run: {' '.join(cmd)}")
            return 1

    success("Node.js + pnpm installed")
    return 0


if __name__ == '__main__':
    sys.exit(main())
