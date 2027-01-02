#!/usr/bin/env python3
"""Installation script for claude-sbx: Claude Code in a local Docker Sandbox.

Opt-in per machine through `claude.sbx` in machines/<hostname>.json: it needs
the sbx CLI, a running docker engine and a multi-GB image.

It links ~/.local/bin/claude-sbx to bin/claude-sbx.py and ~/.local/bin/git-sign
to claude-docker's signing script, and builds the sbx template when missing.
sbx itself is installed by hand (`brew trust docker/tap && brew install
docker/tap/sbx`, then `sbx login`): trusting a tap is the owner's call.
"""

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "script"))
from helpers import (
    HOME,
    command_exists,
    dry,
    error,
    get_machine_config,
    info,
    is_dry_run,
    link_file,
    parse_dry_run,
    run_cmd,
    success,
    warn,
)

TOPIC = Path(__file__).resolve().parent
WRAPPER = TOPIC / "bin" / "claude-sbx.py"
SIGN_SCRIPT = TOPIC.parent / "claude-docker" / "bin" / "git-sign.sh"
BIN = HOME / ".local" / "bin"


def sbx_enabled():
    config, _ = get_machine_config()
    return config.get("claude", {}).get("sbx") is True


def build_template():
    """Build and load the template once. False only if a build was tried and failed."""
    command = f"{WRAPPER} --build"
    if is_dry_run():
        dry(f"would run: {command} (only if the template is missing)")
        return True
    if not command_exists("sbx"):
        warn("sbx not on PATH; see https://docs.docker.com/sandboxes/get-started/")
        return True
    if run_cmd(["docker", "info"], check=False, capture_output=True).returncode != 0:
        warn(f"docker is not running; build the template later with: {command}")
        return True
    templates = run_cmd(["sbx", "template", "ls"], check=False, capture_output=True, text=True)
    if templates.returncode != 0:
        warn(f"sbx is not ready (`sbx login`?); build the template later with: {command}")
        return True
    if "claude-sbx" in templates.stdout:
        success(f"sbx template already loaded (rebuild with: {command})")
        return True
    info("Building the claude-sbx template; this takes a few minutes...")
    try:
        run_cmd([sys.executable, str(WRAPPER), "--build"], check=True)
    except subprocess.CalledProcessError:
        error("Failed to build the claude-sbx template")
        return False
    success("Loaded the claude-sbx template")
    return True


def main():
    parse_dry_run()
    if not sbx_enabled():
        info("claude.sbx is not enabled for this machine; skipping claude-sbx")
        return 0
    info("Installing claude-sbx...")
    link_file(WRAPPER, BIN / "claude-sbx")
    link_file(SIGN_SCRIPT, BIN / "git-sign")
    return 0 if build_template() else 1


if __name__ == "__main__":
    sys.exit(main())
