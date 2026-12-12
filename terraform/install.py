#!/usr/bin/env python3
"""Installation script for tfenv and Terraform"""

import getpass
import grp
import os
import shutil
import subprocess
import sys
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
    key_path = root / 'share' / 'hashicorp-keys.pgp'
    if not key_path.is_file():
        error(f"{key_path} is missing; tfenv cannot check Terraform's signatures")
        return False
    if not verify_fingerprints(key_path.read_bytes(), [HASHICORP_KEY_FINGERPRINT], str(key_path)):
        return False
    config_dir = Path(ARCH_TFENV_CONFIG_DIR) if IS_ARCH else root
    marker = config_dir / 'use-gpgv'
    if marker.is_file() and marker.read_text() == USE_GPGV_CONTENT:
        success(f"tfenv already verifies Terraform signatures ({marker})")
        return True
    config_dir.mkdir(parents=True, exist_ok=True)
    marker.write_text(USE_GPGV_CONTENT)
    success(f"tfenv now verifies Terraform signatures ({marker})")
    return True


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
