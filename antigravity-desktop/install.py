#!/usr/bin/env python3
"""Installation script for the Google Antigravity desktop app"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'script'))
from helpers import (
    ensure_package,
    info,
    link_directory,
    parse_dry_run,
)


def main():
    parse_dry_run()
    info("Installing the Antigravity app...")

    # Debian/Ubuntu get the package from Google's apt repository, which
    # script/install.py's bootstrap configures.
    if not ensure_package(
        'Antigravity',
        brew='antigravity',
        cask=True,
        apt='antigravity-app',
        macos_app='Antigravity',
    ):
        return 1

    # A theme is a plugin in Antigravity's shared config; pick it once under
    # Settings > Appearance > Preset.
    link_directory(
        Path(__file__).resolve().parent / 'plugins' / 'lsd-warm',
        Path.home() / '.gemini' / 'config' / 'plugins' / 'lsd-warm',
    )
    return 0


if __name__ == '__main__':
    sys.exit(main())
