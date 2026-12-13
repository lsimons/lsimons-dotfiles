#!/usr/bin/env python3
"""Installation script for tfenv and Terraform"""

import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'script'))
from helpers import (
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
)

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

    Writes `use-gpgv` into TFENV_ROOT, tfenv's default TFENV_CONFIG_DIR. A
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
        error(f"{key_path} is missing; tfenv has no HashiCorp key to verify against")
        return False
    if not verify_fingerprints(
        key_path.read_bytes(), [HASHICORP_KEY_FINGERPRINT], str(key_path)
    ):
        return False
    marker = root / 'use-gpgv'
    if marker.is_file() and marker.read_text() == USE_GPGV_CONTENT:
        success(f"tfenv already verifies Terraform signatures ({marker})")
        return True
    marker.write_text(USE_GPGV_CONTENT)
    success(f"tfenv now verifies Terraform signatures ({marker})")
    return True


def main():
    parse_dry_run()
    info("Installing tfenv and Terraform...")

    if not ensure_package(
        'tfenv', brew='tfenv', mise='tfenv', command='tfenv'
    ):
        return 1
    # gpgv checks the signatures (enable_signature_check), gpg the key's
    # fingerprint. macOS does not ship either.
    if not ensure_package('GnuPG', brew='gnupg', apt='gnupg', command='gpgv'):
        return 1

    if not enable_signature_check():
        error("Not installing Terraform without a signature check")
        return 1

    info(f"Installing Terraform {TERRAFORM_VERSION}...")
    try:
        run_cmd(['tfenv', 'install', TERRAFORM_VERSION], check=True)
        run_cmd(['tfenv', 'use', TERRAFORM_VERSION], check=True)
        success(f"Terraform {TERRAFORM_VERSION} installed")
    except subprocess.CalledProcessError:
        error("Failed to install Terraform via tfenv")
        return 1

    return 0


if __name__ == '__main__':
    sys.exit(main())
