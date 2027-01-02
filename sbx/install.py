#!/usr/bin/env python3
"""Installation script for sbx, the Docker Sandboxes CLI.

Runs on a machine with `claude.sbx` or `opencode.sbx` in
machines/<hostname>.json. Installs the cask from Docker's Homebrew tap and
sets sbx's own settings. `sbx login` is interactive, so that stays with the
owner. claude-sbx/ and opencode-sbx/ build on this topic.
"""

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "script"))
from helpers import (
    command_exists,
    dry,
    ensure_package,
    error,
    get_machine_config,
    info,
    is_dry_run,
    parse_dry_run,
    run_cmd,
    success,
    warn,
)

TAP = "docker/tap"
CASK = f"{TAP}/sbx"
# For /var/lib/docker in each new sandbox; the default of 10g is too small to
# build images like image/Dockerfile.
DOCKER_VOLUME = "20g"


def install_sbx():
    """Install the cask, after trusting it.

    Homebrew refuses to load casks from untrusted third-party taps. Only this
    cask is trusted, not the whole tap.
    """
    if command_exists("sbx") and not is_dry_run():
        success("sbx already installed")
        return True
    try:
        run_cmd(["brew", "tap", TAP])
        run_cmd(["brew", "trust", "--cask", CASK])
    except (OSError, subprocess.CalledProcessError) as exc:
        error(f"Failed to trust {CASK}: {exc}")
        return False
    return ensure_package("sbx", brew=CASK, cask=True)


def set_setting(key, value):
    """Set one of sbx's own settings. True if that changed it."""
    command = ["sbx", "settings", "set", key, value]
    if is_dry_run():
        dry(f"would run: {' '.join(command)} (only if it differs)")
        return False
    current = run_cmd(["sbx", "settings", "get", key], check=False, capture_output=True)
    if current.returncode == 0 and current.stdout.strip() == value:
        success(f"sbx setting {key} is already {value}")
        return False
    if run_cmd(command, check=False, capture_output=True).returncode != 0:
        warn(f"Failed to change an sbx setting; try: {' '.join(command)}")
        return False
    success(f"Set sbx setting {key} to {value}")
    return True


def configure_sbx():
    """Opt out of usage analytics and enlarge the disk for Docker in a sandbox.

    Without restarting the daemon, as that stops every running sandbox.
    """
    if set_setting("telemetry.disabled", "true"):
        warn("A running sbx daemon keeps sending telemetry until `sbx daemon restart`, which stops all sandboxes")
    if set_setting("sandbox.disk.dockerVolume", DOCKER_VOLUME):
        info("Existing sandboxes keep the size of their Docker disk")


def main():
    parse_dry_run()
    config, _ = get_machine_config()
    if not any(config.get(agent, {}).get("sbx") is True for agent in ("claude", "opencode")):
        info("Neither claude.sbx nor opencode.sbx is enabled for this machine; skipping sbx")
        return 0
    info("Installing sbx...")
    if not install_sbx():
        return 1
    configure_sbx()
    return 0


if __name__ == "__main__":
    sys.exit(main())
