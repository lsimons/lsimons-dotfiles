#!/usr/bin/env python3
"""Reinstall uv tools that were installed from a local checkout.

`uv tool install --constraints` saves the constraints in the tool's
receipt, and `uv tool upgrade` keeps applying them. For an editable
install it also reads the checkout's current pyproject.toml. Once a
pinned dependency is bumped there, the two pins contradict each other and
topgrade's `uv` step fails with "No solution found".

A project that pins this way has an `install:cli` mise task which
reinstalls it with constraints from its current uv.lock. This runs that
task for every installed uv tool whose checkout defines one. It installs
nothing that is not already installed, and does not pull the checkouts.

topgrade runs this as a pre-command, where a non-zero exit aborts the
whole topgrade run. So a failure here is a warning and the exit code is
always 0; if a conflict remains, the `uv` step still reports it.
"""

import subprocess
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "script"))
from helpers import info, warn

TASK = "install:cli"
MISE_CONFIGS = (".mise.toml", "mise.toml")


def uv_tool_dir():
    """Return the directory holding uv's installed tools."""
    result = subprocess.run(["uv", "tool", "dir"], capture_output=True, text=True, check=True)
    return Path(result.stdout.strip())


def receipt_checkouts(receipt):
    """Return the local checkouts a uv tool receipt was installed from."""
    requirements = tomllib.loads(receipt.read_text())["tool"]["requirements"]
    paths = (req.get("editable") or req.get("directory") for req in requirements)
    return [Path(path) for path in paths if path]


def has_install_task(checkout):
    """Return whether the checkout's own mise config defines the install task."""
    for name in MISE_CONFIGS:
        config = checkout / name
        if config.is_file() and TASK in tomllib.loads(config.read_text()).get("tasks", {}):
            return True
    return False


def find_checkouts(tool_dir):
    """Return the checkouts to reinstall, warning about unreadable receipts."""
    found = set()
    for receipt in sorted(tool_dir.glob("*/uv-receipt.toml")):
        try:
            found.update(path for path in receipt_checkouts(receipt) if has_install_task(path))
        except (OSError, KeyError, tomllib.TOMLDecodeError) as exc:
            warn(f"Skipping uv tool {receipt.parent.name}: {exc!r}")
    return sorted(found)


def main():
    # Keep our messages in order with mise's output when stdout is a pipe.
    sys.stdout.reconfigure(line_buffering=True)
    try:
        checkouts = find_checkouts(uv_tool_dir())
        if not checkouts:
            info(f"No installed uv tools with a {TASK} task")
        for checkout in checkouts:
            info(f"Reinstalling uv tool from {checkout}")
            result = subprocess.run(["mise", "run", TASK], cwd=checkout, check=False)
            if result.returncode != 0:
                warn(f"mise run {TASK} failed in {checkout} (exit {result.returncode})")
    except (OSError, subprocess.CalledProcessError) as exc:
        warn(f"Could not refresh uv tools: {exc}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
