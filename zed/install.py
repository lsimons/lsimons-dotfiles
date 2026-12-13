#!/usr/bin/env python3
"""Installation script for Zed editor"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'script'))
from helpers import (
    HOME,
    XDG_CONFIG_HOME,
    command_exists,
    ensure_package,
    info,
    install_symlinks,
    link_file,
    link_or_merge_json,
    parse_dry_run,
    private_overlay,
)

# Linux only has `zeditor`; this makes `zed` work there too, including the
# `command zed` that rex/rc.sh falls back to. In bin/, not the topic root:
# the shell rc files only source fixed names from a topic root.
COMMAND_LINK = HOME / '.local' / 'bin' / 'zed'
WRAPPER = Path(__file__).resolve().parent / 'bin' / 'zed.sh'
# The snap's own command, already named `zed`; no wrapper needed then.
SNAP_COMMAND = Path('/snap/bin/zed')


def main():
    parse_dry_run()
    topic_dir = Path(__file__).resolve().parent
    install_symlinks(topic_dir)
    # Not in symlinks.txt: the private overlay adds the LiteLLM provider,
    # and then settings.json is a merged file instead of a symlink.
    link_or_merge_json(
        topic_dir / 'settings.json.base',
        XDG_CONFIG_HOME / 'zed' / 'settings.json',
        private_overlay('zed', 'settings.json'),
    )

    info("Installing Zed...")

    # Arch's binary is called `zeditor`, not `zed` — `zed` is taken by an
    # unrelated Z-shell utility on some distributions. Optional there
    # because Arch only ships zed for x86_64; the config symlinks above
    # are installed regardless so the editor is configured if it exists.
    # Debian/Ubuntu have no package; Zed Industries publishes a snap
    # (classic confinement, updated by `snap refresh`), whose command is
    # /snap/bin/zed.
    if not ensure_package(
        'Zed',
        brew='zed',
        cask=True,
        macos_app='Zed',
        pacman='zed',
        snap='zed',
        snap_classic=True,
        command='zeditor',
        optional=True,
    ):
        return 1

    # Keyed on the binaries rather than the platform: macOS and the snap
    # have a real `zed`, and a Linux without a Zed build gets no dangling
    # `zed`.
    if command_exists('zeditor') and not SNAP_COMMAND.exists():
        link_file(WRAPPER, COMMAND_LINK)
    return 0


if __name__ == '__main__':
    sys.exit(main())
