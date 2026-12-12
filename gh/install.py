#!/usr/bin/env python3
"""Installation script for GitHub CLI"""

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'script'))
from helpers import (
    ensure_package,
    info,
    is_dry_run,
    parse_dry_run,
    run_cmd,
    success,
    warn,
)

# gh extensions to install, as `owner/repo` -> release tag. gh installs
# each with `--pin`, which takes that release and keeps
# `gh extension upgrade` (and topgrade's github_cli_extensions step) from
# moving it; the version moves when Renovate bumps the tag here.
# `github/gh-stack` provides the `gh stack` command for stacked pull
# requests.
# renovate: datasource=github-releases depName=github/gh-stack
GH_STACK_VERSION = 'v0.3.0'
EXTENSIONS = {'github/gh-stack': GH_STACK_VERSION}


def installed_extensions():
    """Return {lowercased `owner/repo`: version} for installed extensions."""
    if is_dry_run():
        return {}
    try:
        result = run_cmd(['gh', 'extension', 'list'], capture_output=True)
    except subprocess.CalledProcessError:
        # No extensions installed at all makes older gh versions exit non-zero.
        return {}
    repos = {}
    for line in result.stdout.splitlines():
        # Columns are tab-separated: name, repo, version (plus optional flags).
        fields = line.split('\t')
        if len(fields) >= 2:
            version = fields[2].strip() if len(fields) >= 3 else ''
            repos[fields[1].strip().lower()] = version
    return repos


def install_extensions():
    """Install each gh extension at its pinned version. Returns True if all are."""
    present = installed_extensions()
    ok = True
    for repo, version in EXTENSIONS.items():
        current = present.get(repo.lower())
        if current == version:
            success(f"gh extension {repo} already at {version}")
            continue
        try:
            if current is not None:
                # `install --pin` refuses an extension that is already
                # there, so an unpinned or differently pinned copy goes first.
                info(f"Replacing gh extension {repo} {current or '(unknown version)'} with {version}...")
                run_cmd(['gh', 'extension', 'remove', repo.split('/', 1)[1].removeprefix('gh-')])
            else:
                info(f"Installing gh extension {repo} {version}...")
            run_cmd(['gh', 'extension', 'install', repo, '--pin', version])
            success(f"gh extension {repo} installed at {version}")
        except subprocess.CalledProcessError:
            warn(f"Failed to install gh extension {repo} {version}")
            ok = False
    return ok


def main():
    parse_dry_run()
    info("Installing GitHub CLI...")

    if not ensure_package(
        'GitHub CLI', brew='gh', pacman='github-cli', apt='gh', command='gh'
    ):
        return 1

    install_extensions()
    return 0


if __name__ == '__main__':
    sys.exit(main())
