#!/usr/bin/env python3
"""opencode-sbx: run OpenCode in a local Docker Sandbox (sbx) for this repo.

    opencode-sbx [--direct] [DIR [EXTRA_DIR[:ro] ...]] [-- opencode args]
    opencode-sbx --build
    opencode-sbx --sync [DIR]

Works like claude-sbx, in a sandbox of its own named <repository>-opencode.
Each start copies the OpenCode config installed on this machine, including
what the private overlay adds. GitHub Copilot and the LiteLLM proxy work
without a key in the sandbox: it only has placeholders, which sbx's proxy on
the host replaces.

OpenCode approves permission requests by itself: the sbx sandbox takes the
place of the prompts. Deny rules and policies still apply. Sessions stay in
the sandbox; `sbx rm` deletes them.

~/.local/bin/opencode-sbx links here; see opencode-sbx/install.py. What it
shares with claude-sbx is in sbx/sandbox.py.
"""

import json
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO_ROOT / "script"), str(REPO_ROOT / "sbx")]
from helpers import HOME, _deep_merge, get_provider_credential, op_read_command
from sandbox import (
    PROG,
    Agent,
    Error,
    allow_host,
    copy_config,
    copy_instructions,
    host_command,
    main,
    sbx,
    stash_and_read,
    write_file,
)

SANDBOX_CONFIG_DIR = "/home/agent/.config/opencode"
# Copied from ~/.config/opencode on every start, replacing what the sandbox has.
CONFIG_ITEMS = ("skills", "themes", "plugins/context-bar")
# A model call to review each permission request, which are all approved here.
APPROVAL_PLUGIN = "opencode-auto-approval-plugin"
LITELLM_VARIABLE = "LITELLM_API_KEY"
LITELLM_PLACEHOLDER = "sbx-litellm-key"
# sbx gives the sandbox a placeholder for the GitHub token, always, and says in
# the mode variable whether there is a login behind it. OpenCode looks for a
# Copilot login in a variable of its own.
LAUNCH = (
    'if [ -n "${GH_TOKEN-}" ] && [ "${SBX_CRED_GITHUB_MODE-}" != none ]; then '
    'export COPILOT_GITHUB_TOKEN="$GH_TOKEN"; fi; exec opencode "$@"'
)


def read_json(path):
    """A config file of the host, or {} when there is none."""
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text())
    except ValueError as e:
        raise Error(f"{path} is not plain JSON: {e}") from e


def sandbox_config(config):
    """The host's opencode.json without the plugin that reviews permissions."""
    plugins = [
        plugin
        for plugin in config.get("plugins", [])
        if APPROVAL_PLUGIN not in (plugin.get("package", "") if isinstance(plugin, dict) else plugin)
    ]
    return {**config, "plugins": plugins} if "plugins" in config else config


def sandbox_cli_config(config):
    """The host's cli.json, set to approve what no rule denies."""
    return {**config, "session": {**config.get("session", {}), "permissions": "autoaccept"}}


def litellm_hosts(config):
    """The hosts of the providers that take their key from LITELLM_API_KEY."""
    hosts = set()
    for provider in config.get("provider", {}).values():
        options = provider.get("options", {})
        if options.get("apiKey") == f"{{env:{LITELLM_VARIABLE}}}":
            url = urlsplit(options.get("baseURL", ""))
            # sbx's proxy puts the key in HTTPS requests only.
            if url.scheme == "https" and url.hostname:
                hosts.add(url.hostname)
    return sorted(hosts)


def set_litellm_key(name, config):
    """Let the sandbox use this machine's providers.litellm key.

    Returns the `sbx exec` options that give OpenCode a placeholder. sbx's
    proxy replaces it, in requests to the provider's hosts only.
    """
    hosts = litellm_hosts(config)
    if not hosts:
        return []
    try:
        account, ref = get_provider_credential("litellm")
    except ValueError as e:
        print(f"{PROG}: no LiteLLM key in the sandbox: {e}", file=sys.stderr)
        return []
    command = host_command(op_read_command({"ref": ref, "account": account}), "providers.litellm")
    for host in hosts:
        allow_host(name, host)
    sbx(
        "secret", "set-custom", "--sandbox", name,
        *(option for host in hosts for option in ("--host", host)),
        "--placeholder", LITELLM_PLACEHOLDER, "--header", "Authorization",
        # Without this, sbx runs op for every model request.
        "--refresh", "55m", "--command", command,
        capture_output=True,
    )  # fmt: skip
    return ["-e", f"{LITELLM_VARIABLE}={LITELLM_PLACEHOLDER}"]


class OpenCode(Agent):
    kind = "opencode"
    suffix = "-opencode"

    def __init__(self):
        config_home = os.environ.get("XDG_CONFIG_HOME") or HOME / ".config"
        self.host_dir = Path(config_home) / "opencode"

    def configure(self, name):
        config = sandbox_config(read_json(self.host_dir / "opencode.json"))
        cli_config = sandbox_cli_config(read_json(self.host_dir / "cli.json"))
        copy_config(name, self.host_dir, SANDBOX_CONFIG_DIR, CONFIG_ITEMS)
        copy_instructions(name, self.host_dir, SANDBOX_CONFIG_DIR, "AGENTS.md")
        # sbx can register its MCP gateway in this file.
        own = json.loads(stash_and_read(name, SANDBOX_CONFIG_DIR, "opencode.json", "{}"))
        files = {
            "opencode.json": _deep_merge(own, config),
            "cli.json": cli_config,
            # As on the host: the shared service would not get our variables.
            "service.json": {"disabled": True},
        }
        for filename, content in files.items():
            write_file(name, SANDBOX_CONFIG_DIR, filename, json.dumps(content, indent=2) + "\n")
        return set_litellm_key(name, config)

    def command(self, args):
        # `run` does not read the permission mode from cli.json.
        if args[:1] == ["run"]:
            args = ["run", "--auto", *args[1:]]
        return ["sh", "-c", LAUNCH, "opencode", *args]


if __name__ == "__main__":
    sys.exit(main(OpenCode()))
