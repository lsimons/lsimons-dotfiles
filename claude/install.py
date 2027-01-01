#!/usr/bin/env python3
"""Installation script for Claude Code"""

import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "script"))
from helpers import (
    SKILLS_DIR,
    ai_key_paths,
    command_exists,
    dry,
    ensure_package,
    error,
    get_machine_config,
    info,
    install_npm_tool,
    install_symlinks,
    is_dry_run,
    link_directory,
    link_file,
    parse_dry_run,
    private_overlay,
    render_agents_md,
    run_cmd,
    success,
    verify_fingerprints,
    verify_sha256,
    warn,
)

# claude-history is a TUI for reading past sessions: fuzzy search across
# transcripts, then a scrollable viewer. Terminal scrollback is unreliable
# for this because the TUI redraws progress boxes in place, so the
# scrollback holds the residue rather than the conversation.
#
# Installed from upstream's GitHub release binaries through mise, on every
# platform, which puts it behind mise's 7-day minimum_release_age like the
# other CLI tools. It used to come from the third-party raine/claude-history
# Homebrew tap, marked trusted, which makes the tap's Ruby code part of every
# `brew` run.
CLAUDE_HISTORY_MISE = "github:raine/claude-history"

# Claude Code's native install, done here rather than by piping
# https://claude.ai/install.sh into bash. Same steps as that script (find
# the version, check the binary against the release manifest, run
# `claude install`), plus the one it skips: the manifest's detached
# signature is checked against Anthropic's release key, pinned by
# fingerprint. Fingerprint source: "Binary integrity and code signing" in
# https://code.claude.com/docs/en/setup (also the apt repository steps on
# that page). Signed manifests exist from 2.1.89 on.
CLAUDE_RELEASES_URL = "https://downloads.claude.ai/claude-code-releases"
CLAUDE_KEY_URL = "https://downloads.claude.ai/keys/claude-code.asc"
CLAUDE_KEY_FINGERPRINT = "31DDDE24DDFAB679F42D7BD2BAA929FF1A7ECACE"
CLAUDE_CHANNEL = "latest"
CLAUDE_VERSIONS_DIR = Path.home() / ".local" / "share" / "claude" / "versions"
CLAUDE_DOWNLOAD_DIR = Path.home() / ".claude" / "downloads"
VERSION_PATTERN = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$")

# ccusage powers the status line's monthly $ spend. Installed through
# mise's npm backend so the 7-day minimum_release_age applies; the version
# is a major prefix on purpose (see install_npm_tool). Renovate bumps it.
CCUSAGE_SPEC = "npm:ccusage@20"


def write_settings(claude_dir, topic_dir):
    """Write ~/.claude/settings.json from the base config plus machine tweaks.

    The base config sets `attribution` to empty strings. JSON takes no
    comments, so the reason lives here: that is the documented off-switch for
    Claude Code's built-in `Co-Authored-By: Claude` trailer. Dropping the key
    does not disable the trailer, it restores the default one, which would
    fight the attribution line in the compiled instructions.
    """
    base_file = topic_dir / "settings.json.base"
    settings_path = claude_dir / "settings.json"

    with open(base_file) as f:
        settings = json.load(f)

    # Route git in Claude sessions to the Claude-specific git config
    # (signs with an on-disk SSH key instead of op-ssh-sign).
    xdg_config_home = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    settings.setdefault("env", {})["GIT_CONFIG_GLOBAL"] = str(
        xdg_config_home / "git" / "config.ai"
    )

    machine_config, hostname = get_machine_config()

    # The sandbox must read the AI signing key to sign commits. Its filename
    # follows the machine's ssh.aiKey (see helpers.ai_key_paths), so the
    # base file lists only allowed-signers and the key paths are added here.
    key_path, pub_path = ai_key_paths(machine_config.get("ssh", {}).get("aiKey"))
    allow_read = (
        settings.setdefault("sandbox", {})
        .setdefault("filesystem", {})
        .setdefault("allowRead", [])
    )
    for path in (pub_path, key_path):
        if str(path) not in allow_read:
            allow_read.append(str(path))

    if machine_config.get("claude", {}).get("removeDenyRules"):
        info(f"Removing deny rules for machine: {hostname}")
        settings.get("permissions", {}).pop("deny", None)

    if is_dry_run():
        dry(f"would write {settings_path}")
        return

    # If settings.json is currently a symlink, replace it with a real file
    if settings_path.is_symlink():
        settings_path.unlink()

    with open(settings_path, "w") as f:
        json.dump(settings, f, indent=2)
        f.write("\n")

    success(f"Wrote: {settings_path}")


def link_litellm_settings(claude_dir):
    """Link the settings `claude-litellm` (rc.sh) passes to --settings.

    The whole file lives in the private overlay, since the proxy URL is
    private. Without it there is nothing to link and claude-litellm refuses
    to run.
    """
    overlay = private_overlay("claude", "settings.litellm.json")
    if overlay is not None:
        link_file(overlay, claude_dir / "settings.litellm.json")


def install_mcp_servers(topic_dir):
    """Sync user-scope MCP servers from mcp-servers.json.

    MCP servers do not live in settings.json — Claude Code keeps user-scope
    servers in ~/.claude.json, which it owns and rewrites at runtime. So this
    reads the current state from that file but makes changes through the
    `claude mcp` CLI rather than writing the file directly. A server is only
    removed and re-added when its config actually differs, because a
    remove/add cycle discards any stored OAuth authorization for it.
    """
    source = topic_dir / "mcp-servers.json"
    if not source.exists():
        return

    with open(source) as f:
        source_config = json.load(f)
    wanted = source_config.get("mcpServers", {})
    # Servers listed here were once installed by this topic and must be
    # removed explicitly. Servers that are simply absent from mcpServers are
    # left alone, because they may have been added by hand.
    removed = source_config.get("removedMcpServers", [])

    if not command_exists("claude"):
        warn("claude CLI not on PATH; skipping MCP server config")
        return

    config_path = Path.home() / ".claude.json"
    current = {}
    if config_path.exists():
        try:
            with open(config_path) as f:
                current = json.load(f).get("mcpServers", {})
        except (OSError, json.JSONDecodeError):
            warn(f"Could not read {config_path}; treating MCP config as empty")

    for name, config in wanted.items():
        if current.get(name) == config:
            success(f"MCP server already configured: {name}")
            continue

        if is_dry_run():
            dry(f"would configure MCP server {name}")
            continue

        if name in current:
            info(f"Updating MCP server: {name}")
            run_cmd(["claude", "mcp", "remove", "--scope", "user", name], check=False)
        else:
            info(f"Adding MCP server: {name}")

        try:
            run_cmd(
                [
                    "claude",
                    "mcp",
                    "add-json",
                    "--scope",
                    "user",
                    name,
                    json.dumps(config),
                ],
                check=True,
            )
            success(f"MCP server configured: {name}")
        except subprocess.CalledProcessError:
            warn(f"Failed to configure MCP server: {name}")

    for name in removed:
        if name not in current:
            success(f"MCP server already removed: {name}")
            continue

        if is_dry_run():
            dry(f"would remove MCP server {name}")
            continue

        info(f"Removing MCP server: {name}")
        try:
            run_cmd(["claude", "mcp", "remove", "--scope", "user", name], check=True)
            success(f"MCP server removed: {name}")
        except subprocess.CalledProcessError:
            warn(f"Failed to remove MCP server: {name}")


def install_claude_history():
    """Install the claude-history TUI with mise (see CLAUDE_HISTORY_MISE).

    Optional: it is a convenience TUI, not something the rest of the setup
    needs. Upstream publishes no linux-arm64 binary, so there it warns.
    """
    ensure_package(
        "claude-history",
        mise=CLAUDE_HISTORY_MISE,
        command="claude-history",
        optional=True,
    )


def claude_platform():
    """The release platform name install.sh would pick, e.g. darwin-arm64."""
    system = platform.system()
    if system not in ("Darwin", "Linux"):
        return None
    machine = platform.machine().lower()
    arch = {"x86_64": "x64", "amd64": "x64", "arm64": "arm64", "aarch64": "arm64"}.get(machine)
    if arch is None:
        return None
    if system == "Darwin":
        # An x64 shell under Rosetta on an Apple Silicon Mac gets the native build.
        if arch == "x64":
            translated = run_cmd(
                ["sysctl", "-n", "sysctl.proc_translated"], check=False, capture_output=True
            )
            if (translated.stdout or "").strip() == "1":
                arch = "arm64"
        return f"darwin-{arch}"
    if any(Path(f"/lib/libc.musl-{m}.so.1").exists() for m in ("x86_64", "aarch64")):
        return f"linux-{arch}-musl"
    return f"linux-{arch}"


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "lsimons-dotfiles"})
    with urllib.request.urlopen(request, timeout=300) as response:
        return response.read()


def manifest_signature_is_valid(manifest, signature, key):
    """True if `signature` is a good signature on `manifest` by the pinned key.

    The key is checked against CLAUDE_KEY_FINGERPRINT before use, imported
    into a throwaway keyring (the user's own is never touched), and gpg's
    VALIDSIG status line must name that fingerprint as the primary key.
    """
    if not verify_fingerprints(key, [CLAUDE_KEY_FINGERPRINT], CLAUDE_KEY_URL):
        return False
    with tempfile.TemporaryDirectory() as home:
        home_path = Path(home)
        manifest_path = home_path / "manifest.json"
        signature_path = home_path / "manifest.json.sig"
        manifest_path.write_bytes(manifest)
        signature_path.write_bytes(signature)
        gpg = ["gpg", "--batch", "--no-tty", "--homedir", home]
        imported = subprocess.run([*gpg, "--import"], input=key, capture_output=True, check=False)
        if imported.returncode != 0:
            stderr = imported.stderr.decode(errors="replace").strip()
            error(f"Could not import the Claude Code release key: {stderr}")
            return False
        verified = subprocess.run(
            [*gpg, "--status-fd", "1", "--verify", str(signature_path), str(manifest_path)],
            capture_output=True,
            check=False,
        )
    if verified.returncode == 0:
        for line in verified.stdout.decode(errors="replace").splitlines():
            fields = line.split()
            # [GNUPG:] VALIDSIG <signing key fpr> ... <primary key fpr>
            if fields[:2] == ["[GNUPG:]", "VALIDSIG"] and fields[-1] == CLAUDE_KEY_FINGERPRINT:
                return True
    error("The Claude Code release manifest is not validly signed by the pinned release key")
    return False


def install_claude_code():
    """Install or update Claude Code natively, verifying what it downloads.

    Returns True when Claude Code is installed afterwards.
    """
    if is_dry_run():
        dry(
            f"would install the {CLAUDE_CHANNEL} Claude Code from {CLAUDE_RELEASES_URL}, "
            f"checking its signed manifest against key {CLAUDE_KEY_FINGERPRINT}"
        )
        return True

    release_platform = claude_platform()
    if release_platform is None:
        error(f"No Claude Code release for {platform.system()} {platform.machine()}")
        return False

    try:
        version = fetch(f"{CLAUDE_RELEASES_URL}/{CLAUDE_CHANNEL}").decode().strip()
        if not VERSION_PATTERN.match(version):
            error(f"Unexpected Claude Code version from {CLAUDE_RELEASES_URL}/{CLAUDE_CHANNEL}: {version[:80]!r}")
            return False
        if (CLAUDE_VERSIONS_DIR / version).exists():
            success(f"Claude Code {version} already installed")
            return True

        info(f"Downloading Claude Code {version} for {release_platform}...")
        manifest = fetch(f"{CLAUDE_RELEASES_URL}/{version}/manifest.json")
        signature = fetch(f"{CLAUDE_RELEASES_URL}/{version}/manifest.json.sig")
        if not manifest_signature_is_valid(manifest, signature, fetch(CLAUDE_KEY_URL)):
            return False
        checksum = (
            json.loads(manifest).get("platforms", {}).get(release_platform, {}).get("checksum", "")
        )
        if not re.fullmatch(r"[0-9a-f]{64}", checksum):
            error(f"No checksum for {release_platform} in the Claude Code {version} manifest")
            return False
        binary = fetch(f"{CLAUDE_RELEASES_URL}/{version}/{release_platform}/claude")
    except (OSError, ValueError) as exc:
        error(f"Failed to download Claude Code: {exc}")
        return False
    if not verify_sha256(binary, checksum, f"Claude Code {version} ({release_platform})"):
        return False

    CLAUDE_DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    binary_path = CLAUDE_DOWNLOAD_DIR / f"claude-{version}-{release_platform}"
    binary_path.write_bytes(binary)
    binary_path.chmod(0o755)
    try:
        # Sets up ~/.local/bin/claude and the versions directory, as
        # install.sh does with the binary it downloaded.
        run_cmd([str(binary_path), "install"], check=True, cwd=str(CLAUDE_DOWNLOAD_DIR))
    except subprocess.CalledProcessError:
        error("`claude install` failed")
        return False
    finally:
        binary_path.unlink(missing_ok=True)
    success(f"Claude Code {version} installed (signed manifest verified)")
    return True


def main():
    info("Installing Claude Code...")
    parse_dry_run()
    install_symlinks(Path(__file__).resolve().parent)

    # Ensure ~/.claude directory exists
    claude_dir = Path.home() / ".claude"
    if is_dry_run():
        dry(f"would mkdir {claude_dir}")
    else:
        claude_dir.mkdir(parents=True, exist_ok=True)

    topic_dir = Path(__file__).resolve().parent

    render_agents_md(claude_dir / "CLAUDE.md")
    link_directory(SKILLS_DIR, claude_dir / "skills")

    # Link themes directory (LSD Warm Light/Dark, etc.). Claude Code picks up
    # custom themes from ~/.claude/themes/*.json; activate via /theme.
    themes_src = topic_dir / "themes"
    themes_dst = claude_dir / "themes"
    if themes_src.exists():
        link_directory(themes_src, themes_dst)

    write_settings(claude_dir, topic_dir)
    link_litellm_settings(claude_dir)

    info("Installing/updating Claude Code...")
    # gpg checks the release manifest's signature; macOS does not ship it.
    if not ensure_package("GnuPG", brew="gnupg", apt="gnupg", command="gpg"):
        return 1
    if not install_claude_code():
        error("Failed to install Claude Code")
        return 1

    # ccusage powers the monthly $-spend segment in the status line.
    if install_npm_tool(CCUSAGE_SPEC):
        success("ccusage installed")
    else:
        warn("Failed to install ccusage; status line cost segment will be hidden")

    # ccusage pings home once a day unless told not to. The env var in
    # settings.json covers Claude Code; this covers running ccusage by hand.
    if is_dry_run():
        dry("would run: ccusage telemetry disable")
    elif command_exists("ccusage"):
        try:
            run_cmd(["ccusage", "telemetry", "disable"], check=True)
            success("ccusage telemetry disabled")
        except subprocess.CalledProcessError:
            warn("Failed to disable ccusage telemetry")

    install_claude_history()
    install_mcp_servers(topic_dir)

    return 0


if __name__ == "__main__":
    sys.exit(main())
