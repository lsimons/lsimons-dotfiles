#!/usr/bin/env python3
"""Installation script for Codex CLI."""

import copy
import json
import os
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "script"))
from helpers import (
    SKILLS_DIR,
    command_exists,
    ensure_package,
    error,
    info,
    install_npm_tool,
    is_dry_run,
    link_directory,
    link_file,
    parse_dry_run,
    private_overlay,
    render_agents_md,
    success,
    write_file,
)

CCUSAGE_SPEC = "npm:ccusage@20"

PROXY_MODELS = (
    {
        "source": "azure/gpt-5-6-sol",
        "slug": "azure/gpt-6-1-sol",
        "display_name": "GPT-6.1 Sol (Azure)",
        "description": "Latest frontier GPT model through the Azure proxy.",
        "context_window": 1_050_000,
    },
    {
        "source": "azure/gpt-5-6-luna",
        "slug": "azure/gpt-6-luna",
        "display_name": "GPT-6 Luna (Azure)",
        "description": "Fast and affordable GPT-6 model through the Azure proxy.",
        "context_window": 1_050_000,
    },
    {
        "source": "gpt-5.5",
        "slug": "aws/claude-5-5-opus",
        "display_name": "Claude 5.5 Opus (AWS)",
        "description": "Latest Claude 5.5 model through the AWS proxy.",
        "context_window": 1_128_000,
        "claude": True,
    },
    {
        "source": "gpt-5.5",
        "slug": "aws/claude-5-5-opus-invoke",
        "display_name": "Claude 5.5 Opus Invoke (AWS)",
        "description": "Latest Claude 5.5 model through the AWS proxy.",
        "context_window": 1_128_000,
        "claude": True,
    },
    {
        "source": "gpt-5.5",
        "slug": "aws/claude-5-5-sonnet",
        "display_name": "Claude 5.5 Sonnet (AWS)",
        "description": "Latest Claude 5.5 model through the AWS proxy.",
        "context_window": 1_128_000,
        "claude": True,
    },
    {
        "source": "gpt-5.5",
        "slug": "aws/claude-5-5-sonnet-invoke",
        "display_name": "Claude 5.5 Sonnet Invoke (AWS)",
        "description": "Latest Claude 5.5 model through the AWS proxy.",
        "context_window": 1_128_000,
        "claude": True,
    },
    {
        "source": "gpt-5.5",
        "slug": "aws/claude-5-5-haiku",
        "display_name": "Claude 5.5 Haiku (AWS)",
        "description": "Latest Claude 5.5 model through the AWS proxy.",
        "context_window": 1_128_000,
        "claude": True,
    },
    {
        "source": "gpt-5.5",
        "slug": "aws/claude-5-5-haiku-invoke",
        "display_name": "Claude 5.5 Haiku Invoke (AWS)",
        "description": "Latest Claude 5.5 model through the AWS proxy.",
        "context_window": 1_128_000,
        "claude": True,
    },
)

GPT_INSTRUCTION_PREFIX = "You are Codex, a coding agent based on GPT-5."
CLAUDE_INSTRUCTION_PREFIX = "You are Codex, a coding agent powered by Claude."


def split_toml_overlay(text):
    """Split a TOML overlay into (top-level keys, tables).

    Top-level keys must come before the first table header, so the
    overlay's keys go in front of the base config and its tables after it.
    """
    lines = text.splitlines(keepends=True)
    for index, line in enumerate(lines):
        if line.lstrip().startswith("["):
            return "".join(lines[:index]), "".join(lines[index:])
    return text, ""


def install_codex():
    """Install the Codex CLI."""
    info("Installing Codex...")

    if not ensure_package(
        "Codex",
        brew="codex",
        cask=True,
        mise="codex",
        command="codex",
    ):
        return 1
    return 0


def render_model_catalog(topic_dir):
    """Render only current proxy models from compatible legacy templates."""
    catalog = json.loads((topic_dir / "models.json.base").read_text())
    templates = {model["slug"]: model for model in catalog["models"]}
    catalog["models"] = []

    # The first model is the catalog default: GPT-6.1 Sol.
    for priority, spec in enumerate(PROXY_MODELS, start=1):
        model = copy.deepcopy(templates[spec["source"]])
        model.update(
            slug=spec["slug"],
            display_name=spec["display_name"],
            description=spec["description"],
            context_window=spec["context_window"],
            max_context_window=spec["context_window"],
            priority=priority,
            availability_nux=None,
        )
        if spec.get("claude"):
            model["supported_reasoning_levels"] = model["supported_reasoning_levels"][
                :3
            ]
            model["additional_speed_tiers"] = []
            model["service_tiers"] = []
            for container, key in (
                (model, "base_instructions"),
                (model["model_messages"], "instructions_template"),
            ):
                instructions = container[key]
                if not instructions.startswith(GPT_INSTRUCTION_PREFIX):
                    raise ValueError(
                        f"{spec['source']} has an unexpected instruction template"
                    )
                container[key] = instructions.replace(
                    GPT_INSTRUCTION_PREFIX, CLAUDE_INSTRUCTION_PREFIX, 1
                )
        catalog["models"].append(model)

    # A custom proxy may not serve the bundled codex-auto-review model.
    # Review with the selected proxy model instead, keeping its provider.
    for model in catalog["models"]:
        if "/" in model["slug"]:
            model["auto_review_model_override"] = model["slug"]

    return json.dumps(catalog, indent=2) + "\n"


def write_model_catalog(codex_dir, topic_dir):
    """Write the expanded Codex model catalog, replacing the legacy symlink."""
    models_path = codex_dir / "models.json"
    if models_path.is_symlink() and not is_dry_run():
        models_path.unlink()
    write_file(models_path, render_model_catalog(topic_dir))


def write_config(codex_dir, topic_dir):
    """Write ~/.codex/config.toml with the AI-specific git config.

    A private overlay (codex/config.toml in the private repository) adds
    work-only settings such as the model provider; it may not repeat a key
    the base config sets.
    """
    config_path = codex_dir / "config.toml"
    config = (topic_dir / "config.toml.base").read_text()
    config = config.replace(
        'args = ["/Users/lsimons/.codex/statusline.py"]',
        f"args = [{json.dumps(str(codex_dir / 'statusline.py'))}]",
    )
    overlay = private_overlay("codex", "config.toml")
    if overlay is not None:
        overlay_keys, overlay_tables = split_toml_overlay(overlay.read_text())
        config = f"{overlay_keys}\n{config}\n{overlay_tables}"
        info(f"Merging private overlay: {overlay}")
    xdg_config_home = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    git_config = xdg_config_home / "git" / "config.ai"
    config += (
        "\n[shell_environment_policy]\n"
        f"set = {{ GIT_CONFIG_GLOBAL = {json.dumps(str(git_config))} }}\n"
    )

    try:
        tomllib.loads(config)
    except tomllib.TOMLDecodeError as exc:
        error(f"Codex config is not valid TOML after merging overlays: {exc}")
        return False

    if config_path.is_symlink() and not is_dry_run():
        config_path.unlink()

    write_file(config_path, config)
    success(f"Wrote: {config_path}")
    return True


def configure_codex():
    """Configure Codex."""
    home = Path.home()
    dotfiles = home / ".dotfiles"
    codex_dir = home / ".codex"
    agents_md = codex_dir / "AGENTS.md"
    topic_dir = Path(__file__).resolve().parent

    if not is_dry_run():
        codex_dir.mkdir(parents=True, exist_ok=True)

    render_agents_md(agents_md)
    if not write_config(codex_dir, topic_dir):
        return False
    write_model_catalog(codex_dir, topic_dir)
    link_file(topic_dir / "statusline.py", codex_dir / "statusline.py")
    link_directory(topic_dir / "themes", codex_dir / "themes")
    link_directory(dotfiles / "codex" / "rules", codex_dir / "rules")
    link_directory(SKILLS_DIR, codex_dir / "skills")
    return True


def main():
    parse_dry_run()
    info("Setting up Codex...")

    result = install_codex()
    if result != 0:
        return result

    if not command_exists("ccusage") and not install_npm_tool(CCUSAGE_SPEC):
        error("ccusage is required for the Codex session/month cost status line")
        return 1

    if not configure_codex():
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
