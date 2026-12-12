#!/usr/bin/env python3
"""Installation script for memex (https://github.com/nicosuave/memex)

Local transcript search across every coding agent on this machine (Claude
Code, Codex, Cursor, OpenCode, Pi, OpenClaw, Copilot CLI), plus a herdr
plugin that turns its TUI into a session desk.

Indexing is deliberately left to the herdr plugin's session-start hook
rather than memex's own index-service (a launchd agent on macOS, a
systemd user unit on Linux): `index_on_startup` defaults to true in the
plugin, so every herdr session kicks off a background incremental index.
Run `memex index-service enable` by hand if a always-on daemon is ever
wanted instead.

The memex-search and instruction-improver skills are vendored in the
lsimons-skills repository (see `agents/README.md`), not installed by
`memex setup`, which prompts for a TTY.
"""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "script"))
from helpers import (
    IS_MACOS,
    brew_is_installed,
    brew_uninstall,
    command_exists,
    dry,
    ensure_package,
    error,
    info,
    is_dry_run,
    parse_dry_run,
    run_cmd,
    success,
    warn,
)

# No mise registry entry yet; upstream publishes linux/macos tarballs on
# its GitHub releases, which mise's github backend installs directly, on
# every platform and behind mise's 7-day minimum_release_age. On macOS this
# replaces the third-party nicosuave/tap Homebrew tap, which had to be
# marked trusted and so put the tap's Ruby code in every `brew` run; on
# Arch it replaces the AUR package named `memex`, which is not tied to
# this upstream.
MISE_TOOL = "github:nicosuave/memex"

# What earlier versions of this installer set up on macOS; removed again
# by remove_homebrew_tap().
TAP = "nicosuave/tap"
FORMULA = "nicosuave/tap/memex"

HERDR_PLUGIN = "nicosuave/memex"
HERDR_PLUGIN_ID = "nicosuave.memex"
# The plugin's hooks run in every herdr session, so it is pinned to the
# commit of a release tag. herdr fetches exactly that commit
# (`git fetch --depth 1 origin <ref>`) and records it, so `herdr plugin
# update` keeps to it as well. Renovate bumps tag and commit together.
# renovate: datasource=github-tags depName=nicosuave/memex currentValue=v0.37.0
HERDR_PLUGIN_COMMIT = "e364e0899a66941d5657a4cdb333ff723a3099a1"


def remove_homebrew_tap():
    """Drop the Homebrew memex formula and nicosuave/tap, if present.

    Idempotent: each step checks first. The tap is only untapped when no
    formula or cask from it is still installed, so anything else taken
    from it by hand is left alone (with a warning). Returns False only
    when the formula could not be uninstalled.
    """
    if not IS_MACOS or not command_exists("brew"):
        return True
    if is_dry_run():
        dry(f"would brew uninstall {FORMULA} and untap {TAP} if present and unused")
        return True

    if brew_is_installed(FORMULA):
        info(f"Replacing the Homebrew {FORMULA} with mise's {MISE_TOOL}...")
        if not brew_uninstall(FORMULA):
            error(f"Failed to uninstall {FORMULA}")
            return False

    taps = run_cmd(["brew", "tap"], check=False, capture_output=True)
    if TAP not in (taps.stdout or "").split():
        return True
    listed = run_cmd(["brew", "list", "--full-name"], check=False, capture_output=True)
    if listed.returncode != 0:
        warn(f"Could not list Homebrew packages; leaving {TAP} tapped")
        return True
    still_used = [name for name in (listed.stdout or "").split() if name.startswith(f"{TAP}/")]
    if still_used:
        warn(f"{TAP} still provides {', '.join(still_used)}; leaving it tapped")
        return True
    result = run_cmd(["brew", "untap", TAP], check=False, capture_output=True)
    if result.returncode == 0:
        success(f"Untapped {TAP}")
    else:
        warn(f"Failed to untap {TAP}: {(result.stderr or '').strip()}")
    return True


def install_memex():
    """Install the memex CLI with mise (see MISE_TOOL)."""
    if not remove_homebrew_tap():
        return False
    return ensure_package("memex", mise=MISE_TOOL, command="memex")


def herdr_plugin_commit():
    """The commit the memex herdr plugin is installed at, or None if absent.

    `herdr plugin list` prints each plugin as
    `- <id> (<name>) <state> [github:<owner/repo>@<commit>]`.
    """
    result = run_cmd(["herdr", "plugin", "list"], check=False, capture_output=True)
    if result.returncode != 0:
        return None
    pattern = re.compile(
        rf"^- {re.escape(HERDR_PLUGIN_ID)} .*\[github:{re.escape(HERDR_PLUGIN)}@([0-9a-f]{{40}})\]",
        re.MULTILINE,
    )
    match = pattern.search(result.stdout or "")
    return match.group(1) if match else None


def install_herdr_plugin():
    """Register memex as a herdr plugin at HERDR_PLUGIN_COMMIT.

    `herdr plugin install` fetches and rebuilds every run, so guard on
    the installed commit to keep repeat installs cheap. A plugin at any
    other commit (an older pin, or an unpinned install) is reinstalled
    at the pin. `--yes` skips herdr's interactive preview, which an
    installer cannot answer; the reviewed pin stands in for it.
    """
    if not command_exists("herdr"):
        info("herdr not installed; skipping the memex herdr plugin")
        return

    if is_dry_run():
        dry(f"would install herdr plugin {HERDR_PLUGIN} at {HERDR_PLUGIN_COMMIT} unless already there")
        return

    installed = herdr_plugin_commit()
    if installed == HERDR_PLUGIN_COMMIT:
        success(f"memex herdr plugin already at pinned commit {HERDR_PLUGIN_COMMIT[:12]}")
        return
    if installed:
        info(f"Moving the memex herdr plugin from {installed[:12]} to {HERDR_PLUGIN_COMMIT[:12]}...")

    result = run_cmd(
        ["herdr", "plugin", "install", HERDR_PLUGIN, "--ref", HERDR_PLUGIN_COMMIT, "--yes"],
        check=False,
    )
    if result.returncode == 0:
        success(f"memex herdr plugin installed at {HERDR_PLUGIN_COMMIT[:12]}")
    else:
        warn("Failed to install the memex herdr plugin")


def main():
    parse_dry_run()
    info("Installing memex...")

    if not install_memex():
        return 1

    install_herdr_plugin()
    return 0


if __name__ == "__main__":
    sys.exit(main())
