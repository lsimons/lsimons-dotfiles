#!/usr/bin/env python3
"""Installation script for GitHub Copilot CLI"""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "script"))
from helpers import (
    SKILLS_DIR,
    ensure_package,
    info,
    install_npm_tool,
    install_symlinks,
    is_dry_run,
    link_directory,
    parse_dry_run,
    render_agents_md,
    success,
    warn,
    write_file,
)

# Powers the monthly $-spend segment in the status line, as for Claude Code.
CCUSAGE_SPEC = "npm:ccusage@20"

# Claude Code's guardrails are the source for Copilot's.
CLAUDE_SETTINGS = Path(__file__).resolve().parent.parent / "claude" / "settings.json.base"

# The keys of Copilot CLI's settings.json that these dotfiles own.
MANAGED_SETTINGS = {
    # Copilot Fusion, which routes each request to a model. The settings file
    # calls it "auto"; autoTier is its routing profile.
    "model": "auto",
    "autoTier": "balance",
    # Off, or Copilot adds its own Co-authored-by trailer, which fights the
    # attribution line in the compiled instructions.
    "includeCoAuthoredBy": False,
    # "default" uses the terminal's own ANSI colours, so Ghostty's LSD Warm
    # themes carry over. Copilot has no custom theme files.
    "theme": "default",
    # New sessions keep working until the task is done. A request that would
    # prompt is denied there.
    "defaultMode": "autopilot",
    # A model approves the requests it judges safe (costs AI credits). It is
    # not a security boundary.
    "defaultPermissionMode": "assisted",
    "statusLine": {"type": "command", "command": "~/.copilot/statusline.sh"},
    # Less noise: no tab bar, and nothing in the footer that the status line
    # already shows.
    "tabs": {"enabled": False},
    "footer": {"showDirectory": False, "showBranch": False, "showAiUsed": False},
}


def claude_shell_rules(kind):
    """The commands in Claude Code's `deny` or `ask` Bash rules."""
    rules = json.loads(CLAUDE_SETTINGS.read_text())["permissions"][kind]
    return [rule[len("Bash("):-1] for rule in rules if rule.startswith("Bash(")]


def deny_tool_rules():
    """--deny-tool patterns for the deny rules Copilot can express.

    `shell(words:*)` matches a command by its leading words. A rule with a
    wildcard before its end ("this flag anywhere") has no equivalent and is
    left to the Assisted Permissions judge.
    """
    patterns = []
    for command in claude_shell_rules("deny"):
        words = command.removesuffix(" *").removesuffix("*")
        if "*" not in words:
            patterns.append(f"shell({words}:*)")
    return patterns


def judge_instructions():
    """Claude Code's deny and ask rules, for the Assisted Permissions judge."""
    lines = []
    for kind, heading in (("deny", "Never approve"), ("ask", "Always ask the user before")):
        lines.append(f"{heading} shell commands matching these patterns (* is any text):")
        lines.extend(f"- {command}" for command in claude_shell_rules(kind))
    return "\n".join(lines)


def sandbox_settings(home):
    """What sandboxed shell commands may reach, for when the sandbox is on.

    `enabled` is not managed: the sandbox hides the SSH agent, so commits made
    inside it cannot be signed. Turn it on with `/sandbox enable` or
    `--sandbox`. The signing key itself is deliberately not granted.
    """
    readonly = ["~/.config/git", "~/.config/mise", "~/.local/share/mise", "~/.gitignore",
                "~/.ssh/config.ai"]
    ssh_config = home / ".ssh" / "config.ai"
    if ssh_config.exists():
        for line in ssh_config.read_text().splitlines():
            words = line.split()
            if len(words) == 2 and words[0] == "IdentityFile":
                readonly.append(f"{words[1]}.pub")

    def existing(paths):
        return [p for p in paths if (home / p.removeprefix("~/")).exists()]

    return {
        "userPolicy": {"filesystem": {
            # Work often spans sibling repositories.
            "readwritePaths": existing(["~/git"]),
            "readonlyPaths": existing(readonly),
        }},
    }


def managed_settings():
    """MANAGED_SETTINGS plus the parts computed for this machine."""
    return {
        **MANAGED_SETTINGS,
        "assistedApprovalInstructions": judge_instructions(),
        "sandbox": sandbox_settings(Path.home()),
    }


def merge_settings(current, managed):
    """Return current with managed applied, key by key inside objects."""
    merged = dict(current)
    for key, value in managed.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            value = merge_settings(merged[key], value)
        elif key.endswith("Paths") and isinstance(merged.get(key), list):
            # Keep paths added with /sandbox.
            value = merged[key] + [path for path in value if path not in merged[key]]
        merged[key] = value
    return merged


def write_settings(settings_json):
    """Set MANAGED_SETTINGS and leave the other keys alone.

    Copilot writes other keys (model, allowedUrls, ...) itself. It reads the
    file as JSONC; one with comments is left untouched, to keep them.
    """
    settings = {}
    if settings_json.exists():
        try:
            settings = json.loads(settings_json.read_text())
        except json.JSONDecodeError:
            warn(f"{settings_json} is not plain JSON; not changing it")
            return
    updated = merge_settings(settings, managed_settings())
    if updated == settings:
        success("Copilot CLI settings already up to date")
        return
    write_file(settings_json, json.dumps(updated, indent=2) + "\n", mode=0o600)
    success("Updated Copilot CLI settings")


def install_copilot_cli():
    """Install the GitHub Copilot CLI."""
    info("Installing copilot-cli...")

    if not ensure_package(
        "copilot-cli",
        brew="copilot-cli",
        mise="copilot",
        command="copilot",
    ):
        return 1
    return 0


def configure_copilot():
    """Link the instructions, skills and status line, and write settings."""
    home = Path.home()
    copilot_dir = home / ".copilot"
    instructions_md = copilot_dir / "copilot-instructions.md"

    # Ensure ~/.copilot exists
    if not is_dry_run():
        copilot_dir.mkdir(parents=True, exist_ok=True)

    render_agents_md(instructions_md)
    link_directory(SKILLS_DIR, copilot_dir / "skills")
    install_symlinks(Path(__file__).resolve().parent)
    write_settings(copilot_dir / "settings.json")
    # rc.sh turns these into --deny-tool flags; settings.json has no deny list.
    config_home = Path(os.environ.get("XDG_CONFIG_HOME", home / ".config"))
    write_file(config_home / "copilot-dotfiles" / "deny-tools",
               "".join(f"{rule}\n" for rule in deny_tool_rules()))


def main():
    parse_dry_run()
    info("Setting up GitHub Copilot CLI...")

    result = install_copilot_cli()
    if result != 0:
        return result

    if not install_npm_tool(CCUSAGE_SPEC):
        warn("Failed to install ccusage; status line monthly cost will be hidden")

    configure_copilot()
    return 0


if __name__ == "__main__":
    sys.exit(main())
