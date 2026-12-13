#!/usr/bin/env python3
"""Installation script for power management: whether this machine sleeps.

A machine used remotely (over SSH or Rex) must not suspend: a sleeping
box drops off the tailnet and cannot be woken from another machine.
Setting `power.sleep` to `false` in the machine config writes a
systemd-sleep drop-in that disallows every sleep mode:

    /etc/systemd/sleep.conf.d/10-lsimons-dotfiles.conf

With that in place logind reports suspend as unavailable, so GNOME hides
it, never suspends on idle (the login screen included), and `systemctl
suspend` refuses with a message instead of succeeding. This replaces
masking sleep.target and friends by hand: the drop-in is one file this
repo owns, so turning the flag off again removes it, where a mask does
not say who set it.

`power.sleep` true or absent: the drop-in is removed if an earlier run
wrote it, and nothing else is touched (masks set by hand stay).
"""

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "script"))
from helpers import (
    dry,
    error,
    get_machine_config,
    info,
    is_dry_run,
    parse_dry_run,
    success,
    sudo_write_file,
)

DROP_IN = Path("/etc/systemd/sleep.conf.d/10-lsimons-dotfiles.conf")
DROP_IN_CONTENT = (
    "# Managed by lsimons-dotfiles (power/install.py): power.sleep is false\n"
    "# in this machine's config. Do not edit by hand.\n"
    "[Sleep]\n"
    "AllowSuspend=no\n"
    "AllowHibernation=no\n"
    "AllowSuspendThenHibernate=no\n"
    "AllowHybridSleep=no\n"
)


def sleep_allowed():
    """`power.sleep` from the machine config; True when unset."""
    config, _ = get_machine_config()
    return config.get("power", {}).get("sleep", True)


def disallow_sleep():
    if sudo_write_file(DROP_IN, DROP_IN_CONTENT):
        success("Sleep disallowed (suspend, hibernate, hybrid sleep)")
    # False above means either "already up to date" or "write failed"
    # (reported already); the file itself tells them apart.
    if is_dry_run():
        return True
    try:
        return DROP_IN.read_text() == DROP_IN_CONTENT
    except OSError:
        return False


def remove_drop_in():
    if not DROP_IN.exists():
        return True
    info(f"power.sleep is not false; removing {DROP_IN}")
    if is_dry_run():
        dry(f"would remove {DROP_IN}")
        return True
    result = subprocess.run(["sudo", "rm", "-f", str(DROP_IN)], check=False)
    if result.returncode != 0:
        error(f"Failed to remove {DROP_IN}")
        return False
    success("Sleep allowed again")
    return True


def main():
    parse_dry_run()
    if sleep_allowed():
        info("power.sleep is not false for this machine; leaving sleep to the system")
        return 0 if remove_drop_in() else 1
    info("power.sleep is false for this machine; disallowing sleep...")
    return 0 if disallow_sleep() else 1


if __name__ == "__main__":
    sys.exit(main())
