#!/usr/bin/env python3
"""Installation script for Google Antigravity CLI (`agy`)"""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'script'))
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
CCUSAGE_SPEC = 'npm:ccusage@20'

# The keys of Antigravity CLI's settings.json that these dotfiles own.
MANAGED_SETTINGS = {
    # Agent commands run inside agy's OS sandbox.
    'enableTerminalSandbox': True,
    # Follow the terminal's background, like Ghostty does.
    'colorScheme': 'adaptive',
    'lightColorScheme': 'lsd-warm-light',
    'darkColorScheme': 'lsd-warm-dark',
    'notifications': True,
    'statusLine': {'type': 'command', 'command': '~/.gemini/antigravity-cli/statusline.sh'},
}


# Claude Code's guardrails are the source for agy's.
CLAUDE_SETTINGS = Path(__file__).resolve().parent.parent / 'claude' / 'settings.json.base'


def agy_rule(claude_rule):
    """The agy permission rule for a Claude Code one, or None if it has none.

    agy matches a command by its leading words; `regex:` makes each word an
    anchored regular expression. Neither can say "this flag anywhere", so a
    rule with a wildcard before its last word has no equivalent.
    """
    if claude_rule == 'mcp__*':
        return 'mcp(*)'
    if not (claude_rule.startswith('Bash(') and claude_rule.endswith(')')):
        return None
    words = claude_rule[len('Bash('):-1].removesuffix(' *').split(' ')
    if any('*' in word for word in words[:-1]) or words[-1].startswith('*'):
        return None
    if not any('*' in word for word in words):
        return f"command({' '.join(words)})"
    pattern = ' '.join(re.escape(word).replace(r'\*', '.*') for word in words)
    return f'command(regex:{pattern})'


def add_permission_rules(permissions):
    """`permissions` with Claude Code's deny and ask rules added.

    Rules already there stay, including ones added with /permissions.
    """
    claude = json.loads(CLAUDE_SETTINGS.read_text())['permissions']
    merged = dict(permissions)
    for kind in ('deny', 'ask'):
        rules = list(merged.get(kind, []))
        for rule in filter(None, map(agy_rule, claude[kind])):
            if rule not in rules:
                rules.append(rule)
        merged[kind] = rules
    return merged


def write_settings(settings_json):
    """Set MANAGED_SETTINGS and the permission rules; leave the rest alone.

    agy writes other keys (trusted workspaces, model, ...) itself.
    """
    settings = {}
    if settings_json.exists():
        try:
            settings = json.loads(settings_json.read_text())
        except json.JSONDecodeError:
            warn(f"{settings_json} is not plain JSON; not changing it")
            return
    updated = {**settings, **MANAGED_SETTINGS}
    updated['permissions'] = add_permission_rules(settings.get('permissions', {}))
    if updated == settings:
        success("Antigravity CLI settings already up to date")
        return
    settings = updated
    write_file(settings_json, json.dumps(settings, indent=2) + '\n')
    success("Updated Antigravity CLI settings")


def configure_antigravity():
    # Antigravity keeps Gemini CLI's ~/.gemini directory.
    gemini_dir = Path.home() / '.gemini'

    if not is_dry_run():
        gemini_dir.mkdir(parents=True, exist_ok=True)

    render_agents_md(gemini_dir / 'GEMINI.md')
    # config/skills is the global location the CLI, app and IDE all read.
    link_directory(SKILLS_DIR, gemini_dir / 'config' / 'skills')
    cli_dir = gemini_dir / 'antigravity-cli'
    topic_dir = Path(__file__).resolve().parent
    link_directory(topic_dir / 'themes', cli_dir / 'themes')
    install_symlinks(topic_dir)
    write_settings(cli_dir / 'settings.json')


def main():
    parse_dry_run()
    info("Installing Antigravity CLI...")

    if not ensure_package(
        "Antigravity CLI",
        brew='antigravity-cli',
        cask=True,
        mise='agy',
        command='agy',
    ):
        return 1

    if not install_npm_tool(CCUSAGE_SPEC):
        warn("Failed to install ccusage; status line cost segment will be hidden")

    configure_antigravity()
    return 0


if __name__ == '__main__':
    sys.exit(main())
