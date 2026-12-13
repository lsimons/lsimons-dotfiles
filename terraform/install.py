#!/usr/bin/env python3
"""Installation script for tfenv and Terraform"""

import getpass
import grp
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'script'))
from helpers import (
    IS_ARCH,
    XDG_DATA_HOME_STR,
    command_exists,
    dry,
    ensure_package,
    error,
    info,
    is_dry_run,
    parse_dry_run,
    run_cmd,
    success,
    verify_fingerprints,
    warn,
)

# The Arch `tfenv` package is not stock tfenv: it stores Terraform versions
# and the global version file in /var/lib/tfenv, writable by the `tfenv`
# group, and leaves TFENV_CONFIG_DIR at the root-owned /opt/tfenv. Stock
# tfenv, when it finds its config dir unwritable, asks interactively whether
# to fall back to ~/.tfenv. Point it at an XDG path instead so it never asks.
# On Arch the config dir only holds install locks and the optional
# use-gpgv/use-gnupg files; the versions still land in /var/lib/tfenv.
# terraform/rc.sh exports the same path for interactive shells.
ARCH_TFENV_GROUP = 'tfenv'
ARCH_TFENV_CONFIG_DIR = os.path.join(XDG_DATA_HOME_STR, 'tfenv')

# A pinned Terraform rather than `latest`, so a new release arrives as a
# Renovate PR (after the usual 7-day wait) instead of on the next run.
# renovate: datasource=github-releases depName=hashicorp/terraform extractVersion=^v(?<version>.+)$
TERRAFORM_VERSION = '1.17.3'

# tfenv checks the OpenPGP signature on Terraform's SHA256SUMS only when
# a `use-gpgv` (or `use-gnupg`) file exists in TFENV_CONFIG_DIR; without
# one it logs "skipping OpenPGP signature verification" and trusts
# whatever the download host served. `trust-tfenv: yes` makes it verify
# against the HashiCorp key that ships inside tfenv
# (<TFENV_ROOT>/share/hashicorp-keys.pgp), which this installer first
# checks is exactly HashiCorp's release key. Fingerprint source: "PGP
# public keys" on https://www.hashicorp.com/en/trust/security.
HASHICORP_KEY_FINGERPRINT = 'C874011F0AB405110D02105534365D9472D7468F'
USE_GPGV_CONTENT = (
    '# Written by lsimons-dotfiles (terraform/install.py).\n'
    'trust-tfenv: yes\n'
)

# The Arch `tfenv` package does not ship tfenv's share/ directory, so
# there is no bundled key to trust. Then this installer fetches
# HashiCorp's key itself, checks the same fingerprint, stores it in
# TFENV_CONFIG_DIR and points tfenv's gpgv at it with a `binary:` line.
# tfenv expands that line unquoted, so the keyring path must not contain
# whitespace.
HASHICORP_KEY_URL = 'https://www.hashicorp.com/.well-known/pgp-key.txt'
FETCHED_KEYRING_NAME = 'hashicorp-keys.gpg'
FETCH_USER_AGENT = 'lsimons-dotfiles (+https://github.com/lsimons/lsimons-dotfiles)'


def use_gpgv_content_for_keyring(keyring):
    return (
        '# Written by lsimons-dotfiles (terraform/install.py).\n'
        f'binary: gpgv --keyring {keyring}\n'
    )


def ensure_tfenv_group_membership():
    """Add the current user to the Arch package's `tfenv` group.

    Returns True when the group is already active in this process, False
    when it is not (freshly added, or added in an earlier run without a
    re-login since). None means the group could not be joined.
    """
    user = getpass.getuser()

    if is_dry_run():
        dry(f"would add {user} to the {ARCH_TFENV_GROUP} group")
        return True

    try:
        group = grp.getgrnam(ARCH_TFENV_GROUP)
    except KeyError:
        error(f"No {ARCH_TFENV_GROUP} group exists; the tfenv package should create it")
        return None

    if group.gr_gid in os.getgroups():
        return True

    if user in group.gr_mem:
        warn(f"{user} is in the {ARCH_TFENV_GROUP} group but this session predates it")
        return False

    result = run_cmd(
        ['sudo', 'usermod', '-aG', ARCH_TFENV_GROUP, user], check=False, capture_output=True
    )
    if result.returncode != 0:
        error(
            f"Failed to add {user} to the {ARCH_TFENV_GROUP} group: "
            f"{(result.stderr or '').strip()}"
        )
        return None
    success(f"Added {user} to the {ARCH_TFENV_GROUP} group (log out and back in to pick it up)")
    return False


def tfenv_command(args, group_active):
    """Build a non-interactive tfenv invocation for this platform."""
    if not IS_ARCH:
        return ['tfenv', *args]
    cmd = ['env', f'TFENV_CONFIG_DIR={ARCH_TFENV_CONFIG_DIR}', 'tfenv', *args]
    if group_active:
        return cmd
    # The group only joins the process table at login. Until then, run
    # tfenv with it through sudo so this session can still write to
    # /var/lib/tfenv.
    return ['sudo', '-u', getpass.getuser(), '-g', ARCH_TFENV_GROUP, *cmd]


def tfenv_root():
    """The directory tfenv runs from (its TFENV_ROOT), or None.

    tfenv derives TFENV_ROOT from the real path of its own bin/tfenv.
    Through mise, `tfenv` on PATH may be a shim, so ask mise first.
    """
    candidates = []
    if command_exists('mise'):
        result = run_cmd(['mise', 'which', 'tfenv'], check=False, capture_output=True)
        if result.returncode == 0 and result.stdout.strip():
            candidates.append(result.stdout.strip())
    on_path = shutil.which('tfenv')
    if on_path:
        candidates.append(on_path)
    for candidate in candidates:
        root = Path(candidate).resolve().parent.parent
        if (root / 'libexec' / 'tfenv-install').is_file():
            return root
    return None


def enable_signature_check():
    """Make tfenv verify SHA256SUMS signatures against HashiCorp's key.

    Writes `use-gpgv` into the TFENV_CONFIG_DIR tfenv will use: the XDG
    path on Arch, TFENV_ROOT (tfenv's default) everywhere else. A
    Homebrew or mise upgrade of tfenv moves TFENV_ROOT, so this runs on
    every install and writes the file again there.
    """
    if is_dry_run():
        dry(f"would check tfenv's bundled HashiCorp key is {HASHICORP_KEY_FINGERPRINT} and write use-gpgv")
        return True
    root = tfenv_root()
    if root is None:
        error("Could not find tfenv's install directory to check its HashiCorp key")
        return False
    config_dir = Path(ARCH_TFENV_CONFIG_DIR) if IS_ARCH else root
    key_path = root / 'share' / 'hashicorp-keys.pgp'
    if key_path.is_file():
        if not verify_fingerprints(
            key_path.read_bytes(), [HASHICORP_KEY_FINGERPRINT], str(key_path)
        ):
            return False
        content = USE_GPGV_CONTENT
    else:
        info(f"{key_path} is missing; fetching HashiCorp's key from {HASHICORP_KEY_URL}")
        keyring = store_hashicorp_key(config_dir)
        if keyring is None:
            return False
        content = use_gpgv_content_for_keyring(keyring)
    marker = config_dir / 'use-gpgv'
    if marker.is_file() and marker.read_text() == content:
        success(f"tfenv already verifies Terraform signatures ({marker})")
        return True
    config_dir.mkdir(parents=True, exist_ok=True)
    marker.write_text(content)
    success(f"tfenv now verifies Terraform signatures ({marker})")
    return True


def fetch_hashicorp_key():
    request = urllib.request.Request(HASHICORP_KEY_URL, headers={'User-Agent': FETCH_USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def store_hashicorp_key(config_dir):
    """Fetch, check and store HashiCorp's key as a gpgv keyring.

    Returns the keyring path, or None if any step failed.
    """
    keyring = config_dir / FETCHED_KEYRING_NAME
    if any(c.isspace() for c in str(keyring)):
        error(f"{keyring} contains whitespace; tfenv cannot pass it to gpgv")
        return None
    try:
        key = fetch_hashicorp_key()
    except OSError as exc:
        error(f"Could not download {HASHICORP_KEY_URL}: {exc}")
        return None
    if not verify_fingerprints(key, [HASHICORP_KEY_FINGERPRINT], HASHICORP_KEY_URL):
        return None
    # gpgv reads binary keyrings only.
    result = subprocess.run(['gpg', '--dearmor'], input=key, capture_output=True, check=False)
    if result.returncode != 0:
        error(f"Could not dearmor HashiCorp's key: {result.stderr.decode(errors='replace').strip()}")
        return None
    config_dir.mkdir(parents=True, exist_ok=True)
    keyring.write_bytes(result.stdout)
    return keyring


def main():
    parse_dry_run()
    info("Installing tfenv and Terraform...")

    if not ensure_package(
        'tfenv', brew='tfenv', aur='tfenv', mise='tfenv', command='tfenv'
    ):
        return 1
    # gpgv checks the signatures (enable_signature_check), gpg the key's
    # fingerprint. macOS does not ship either.
    if not ensure_package('GnuPG', brew='gnupg', pacman='gnupg', apt='gnupg', command='gpgv'):
        return 1

    group_active = True
    if IS_ARCH:
        group_active = ensure_tfenv_group_membership()
        if group_active is None:
            return 1
        if not is_dry_run():
            os.makedirs(ARCH_TFENV_CONFIG_DIR, exist_ok=True)

    if not enable_signature_check():
        error("Not installing Terraform without a signature check")
        return 1

    info(f"Installing Terraform {TERRAFORM_VERSION}...")
    try:
        run_cmd(tfenv_command(['install', TERRAFORM_VERSION], group_active), check=True)
        run_cmd(tfenv_command(['use', TERRAFORM_VERSION], group_active), check=True)
        success(f"Terraform {TERRAFORM_VERSION} installed")
    except subprocess.CalledProcessError:
        error("Failed to install Terraform via tfenv")
        return 1

    return 0


if __name__ == '__main__':
    sys.exit(main())
