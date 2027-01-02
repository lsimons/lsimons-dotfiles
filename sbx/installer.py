"""Install steps that claude-sbx and opencode-sbx share; see their install.py."""

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "script"))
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

SIGN_SCRIPT = REPO_ROOT / "claude-docker" / "bin" / "git-sign.sh"
BIN = HOME / ".local" / "bin"


def build_template(name, wrapper):
    """Build and load the template once. False only if a build was tried and failed."""
    command = f"{wrapper} --build"
    if is_dry_run():
        dry(f"would run: {command} (only if the template is missing)")
        return True
    if not command_exists("sbx"):
        warn(f"sbx not on PATH; build the template later with: {command}")
        return True
    if run_cmd(["docker", "info"], check=False, capture_output=True).returncode != 0:
        warn(f"docker is not running; build the template later with: {command}")
        return True
    templates = run_cmd(["sbx", "template", "ls"], check=False, capture_output=True)
    if templates.returncode != 0:
        warn(f"sbx is not ready; run `sbx login`, then build the template with: {command}")
        return True
    if name in templates.stdout:
        success(f"sbx template already loaded (rebuild with: {command})")
        return True
    info(f"Building the {name} template; this takes a few minutes...")
    try:
        run_cmd([sys.executable, str(wrapper), "--build"], check=True)
    except subprocess.CalledProcessError:
        error(f"Failed to build the {name} template")
        return False
    success(f"Loaded the {name} template")
    return True


def install(agent):
    """Install <agent>-sbx if this machine's config has `<agent>.sbx`."""
    parse_dry_run()
    name = f"{agent}-sbx"
    if get_machine_config()[0].get(agent, {}).get("sbx") is not True:
        info(f"{agent}.sbx is not enabled for this machine; skipping {name}")
        return 0
    info(f"Installing {name}...")
    wrapper = REPO_ROOT / name / "bin" / f"{name}.py"
    link_file(wrapper, BIN / name)
    link_file(SIGN_SCRIPT, BIN / "git-sign")
    return 0 if build_template(name, wrapper) else 1
