#!/usr/bin/env python3
"""Install Node.js (via mise) + pnpm (via corepack)."""

import os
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

# The same 7-day boundary the mise topic gives mise's minimum_release_age,
# for packages installed by hand with npm or pnpm (`npm install -g`,
# `pnpm add -g`) and for topgrade's `node` and `pnpm` steps, which update
# them. The two tools count in different units:
#   npm  `min-release-age`      a number of DAYS    (user config, ~/.npmrc)
#   pnpm `minimum-release-age`  a number of MINUTES (pnpm's global config)
# Both also apply to project installs on this machine; a project that
# needs a brand-new release overrides them in its own config.
NPM_MIN_RELEASE_AGE_DAYS = 7
PNPM_MINIMUM_RELEASE_AGE_MINUTES = 7 * 24 * 60  # 10080

# (tool, config key, value, config location)
RELEASE_AGE_SETTINGS = (
    ("npm", "min-release-age", NPM_MIN_RELEASE_AGE_DAYS, "user"),
    ("pnpm", "minimum-release-age", PNPM_MINIMUM_RELEASE_AGE_MINUTES, "global"),
)


def ensure_config_value(tool, key, value, location):
    """Set one npm/pnpm config key at `location`, only if it differs.

    Reads the current value first, so a re-run writes nothing, and uses
    the tool's own `config set`, so every other key in that file is kept.
    Returns True on success, False on failure.
    """
    wanted = str(value)
    get_cmd = [tool, "config", "get", key, f"--location={location}"]
    set_cmd = [tool, "config", "set", key, wanted, f"--location={location}"]
    if is_dry_run():
        info(f"[dry-run] would ensure {tool} {key}={wanted} ({location} config)")
        return True
    # pnpm is a corepack shim; never let it stop at a download prompt.
    env = {**os.environ, "COREPACK_ENABLE_DOWNLOAD_PROMPT": "0"}
    current = subprocess.run(
        ["mise", "exec", "--", *get_cmd],
        capture_output=True, text=True, check=False, env=env,
    )
    if current.returncode == 0 and current.stdout.strip() == wanted:
        success(f"{tool} {key} already {wanted}")
        return True
    try:
        subprocess.run(["mise", "exec", "--", *set_cmd], check=True, env=env)
    except subprocess.CalledProcessError:
        error(f"Failed to run: {' '.join(set_cmd)}")
        return False
    success(f"Set {tool} {key}={wanted} ({location} config)")
    return True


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

    for tool, key, value, location in RELEASE_AGE_SETTINGS:
        if not ensure_config_value(tool, key, value, location):
            return 1

    success("Node.js + pnpm installed")
    return 0


if __name__ == '__main__':
    sys.exit(main())
