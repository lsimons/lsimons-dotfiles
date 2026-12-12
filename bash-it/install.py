#!/usr/bin/env python3
"""Installation script for Bash-it"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'script'))
from helpers import ensure_pinned_checkout, info, parse_dry_run

# Every interactive bash sources this checkout (bash-it/rc.bash), so it is
# pinned to a commit and moved only when the pin changes (Renovate opens
# the PR; see renovate.json). topgrade's `shell` step, which would run
# `bash-it update`, is disabled in topgrade/topgrade.toml.
BASH_IT_REPO = 'https://github.com/Bash-it/bash-it.git'
# renovate: datasource=git-refs depName=Bash-it/bash-it packageName=https://github.com/Bash-it/bash-it currentValue=master
BASH_IT_COMMIT = '0191fca5df3ee8528786af1cd70eef5f900b4410'


def main():
    parse_dry_run()
    info("Installing Bash-it...")

    xdg_data = Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local/share'))
    bash_it_dir = xdg_data / 'bash-it'

    if not ensure_pinned_checkout(BASH_IT_REPO, bash_it_dir, BASH_IT_COMMIT, 'Bash-it'):
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
