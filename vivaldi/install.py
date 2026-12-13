#!/usr/bin/env python3
"""Installation script for Vivaldi Browser.

macOS: the Homebrew cask. Arch: the `vivaldi` package.

Debian/Ubuntu: `vivaldi-stable` from Vivaldi's own apt repository. The
package manages that repository itself: its postinst (and a daily cron
job) writes /etc/apt/sources.list.d/vivaldi.sources and the keyring it
names. So this topic only writes the same two files, with the same
content, when they are absent, which gets the first install going. The
package then rewrites them identically, rather than adding a second
entry for the same URI with a different Signed-By, which would make
every `apt-get update` fail. Once the sources file exists, from either
source, this topic leaves it to the package.

Vivaldi's snap is not used: 1Password's browser integration cannot reach
a snap-confined browser.
"""

import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'script'))
from helpers import (
    IS_DEBIAN,
    dry,
    ensure_package,
    error,
    info,
    is_dry_run,
    parse_dry_run,
    run_cmd,
    success,
    sudo_write_file,
    verify_fingerprints,
)

# "Vivaldi Package Composer KEY11 <packager@vivaldi.com>": the key the
# vivaldi-stable .deb embeds and installs as APT_KEYRING (its cron job's
# GPG_FILE), and the one KEY_URL serves. It expires 2027-02-07; the .deb
# already carries its successor (KEY12, 7C7CB2D56F7D2A950BCCAB4EBCE0DE545220E3E9,
# as /usr/share/keyrings/vivaldi-5220E3E9.gpg). When Vivaldi switches,
# update the fingerprint, keyring name and sources together.
KEY_FINGERPRINT = '8D1FA52AEF58A09D889DD4221256C34716BD9233'
KEY_URL = 'https://repo.vivaldi.com/stable/linux_signing_key.pub'
APT_KEYRING = Path('/usr/share/keyrings/vivaldi-16BD9233.gpg')
APT_SOURCES = Path('/etc/apt/sources.list.d/vivaldi.sources')


def apt_sources_content(arch):
    """Byte for byte what the package's gen_sources_content() writes."""
    return (
        "### THIS FILE IS AUTOMATICALLY CONFIGURED ###\n"
        "# Changes to this file will not be preserved.\n"
        "# This file will not be recreated if removed.\n"
        "X-Repolib-Name: Vivaldi\n"
        "Types: deb\n"
        "URIs: https://repo.vivaldi.com/stable/deb/\n"
        "Suites: stable\n"
        "Components: main\n"
        f"Architectures: {arch}\n"
        f"Signed-By: {APT_KEYRING}\n"
    )


def install_keyring():
    """Download Vivaldi's key, check its fingerprint, install it dearmored."""
    if APT_KEYRING.exists():
        success(f"{APT_KEYRING} already present")
        return True
    if is_dry_run():
        dry(f"would install the Vivaldi apt keyring {KEY_FINGERPRINT} to {APT_KEYRING}")
        return True
    with tempfile.TemporaryDirectory() as tmp:
        key_path = Path(tmp) / 'vivaldi.asc'
        result = run_cmd(["curl", "-fsSL", "-o", str(key_path), KEY_URL], check=False, capture_output=True)
        if result.returncode != 0:
            error(f"Could not download {KEY_URL}: {(result.stderr or '').strip()}")
            return False
        if not verify_fingerprints(key_path.read_bytes(), [KEY_FINGERPRINT], KEY_URL):
            return False
        keyring_path = Path(tmp) / APT_KEYRING.name
        result = run_cmd(
            ["gpg", "--batch", "--dearmor", "-o", str(keyring_path), str(key_path)],
            check=False, capture_output=True,
        )
        if result.returncode != 0:
            error(f"Could not dearmor {KEY_URL}: {(result.stderr or '').strip()}")
            return False
        result = run_cmd(
            ["sudo", "install", "-D", "-m", "0644", str(keyring_path), str(APT_KEYRING)],
            check=False, capture_output=True,
        )
        if result.returncode != 0:
            error(f"Installing {APT_KEYRING} failed: {(result.stderr or '').strip()}")
            return False
    success(f"Installed the Vivaldi apt keyring {KEY_FINGERPRINT}")
    return True


def configure_apt_repo():
    """Add Vivaldi's apt repository unless it is already there."""
    if APT_SOURCES.exists():
        success(f"Vivaldi apt repository already configured ({APT_SOURCES.name})")
        return True
    info("Adding Vivaldi's apt repository...")
    if not install_keyring():
        return False
    arch = (run_cmd(["dpkg", "--print-architecture"], check=False, capture_output=True).stdout or "").strip() or "amd64"
    if not sudo_write_file(APT_SOURCES, apt_sources_content(arch)):
        # Absent above, so not writing it means the write failed.
        return False
    if is_dry_run():
        dry("would run: apt-get update")
        return True
    try:
        subprocess.run(["sudo", "apt-get", "update"], check=True)
    except subprocess.CalledProcessError:
        error("apt-get update failed after adding Vivaldi's repository")
        return False
    return True


def main():
    parse_dry_run()
    info("Installing Vivaldi Browser...")

    if IS_DEBIAN and not configure_apt_repo():
        return 1

    # Optional on Arch: Vivaldi ships x86_64 binaries only there, so the
    # AUR package has nothing to install from on aarch64 (where Omarchy
    # provides omarchy-chromium instead). A missing browser should not
    # fail the whole run.
    if not ensure_package(
        'Vivaldi Browser',
        brew='vivaldi',
        cask=True,
        macos_app='Vivaldi',
        pacman='vivaldi',
        apt='vivaldi-stable',
        command='vivaldi',
        optional=True,
    ):
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
