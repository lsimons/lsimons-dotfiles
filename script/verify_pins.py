#!/usr/bin/env python3
"""Check that every download pinned by SHA-256 still has that hash.

Some installers are pinned twice: to a git commit, which Renovate bumps,
and to the SHA-256 of the file at that commit, which Renovate cannot
compute. This fetches each such file at its pinned commit and compares.
On a Renovate bump PR it fails until the hash is updated by hand, and it
prints the hash it found so that is a copy and paste after reviewing the
upstream diff. Needs the network, so it runs as its own CI step rather
than inside `check.py`.

Run: python3 script/verify_pins.py
"""

import importlib.util
import re
import sys
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "script"))
from helpers import sha256_hex

USER_AGENT = "lsimons-dotfiles (+https://github.com/lsimons/lsimons-dotfiles)"


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_installer():
    return load_module("dotfiles_install_for_pins", REPO_ROOT / "script" / "install.py")


def powershell_string(text, name):
    """The value of `$name = '...'` in a PowerShell script."""
    match = re.search(rf"^\${name}\s*=\s*'([^']*)'", text, re.MULTILINE)
    if not match:
        raise SystemExit(f"${name} not found")
    return match.group(1)


def pins():
    """(label, url, expected sha256) for every SHA-256-pinned download."""
    installer = load_installer()
    yield (
        "Homebrew install.sh (script/install.py HOMEBREW_INSTALL_SHA256)",
        installer.HOMEBREW_INSTALL_URL,
        installer.HOMEBREW_INSTALL_SHA256,
    )

    phase1 = (REPO_ROOT / "windows" / "bootstrap-phase1.ps1").read_text()
    commit = powershell_string(phase1, "ScoopInstallerCommit")
    yield (
        "Scoop install.ps1 (windows/bootstrap-phase1.ps1 $ScoopInstallerSha256)",
        f"https://raw.githubusercontent.com/ScoopInstaller/Install/{commit}/install.ps1",
        powershell_string(phase1, "ScoopInstallerSha256"),
    )

    fonts = load_module("dotfiles_fonts_for_pins", REPO_ROOT / "fonts" / "install.py")
    yield (
        "Lilex Nerd Font (fonts/install.py LILEX_NERD_FONT_SHA256)",
        fonts.LILEX_NERD_FONT_URL,
        fonts.LILEX_NERD_FONT_SHA256,
    )

    for repo in installer.APT_REPOS:
        for _path, url, (kind, expected) in repo.get("extra_files", ()):
            if kind == "sha256":
                yield (f"{repo['name']} {url} (script/install.py APT_REPOS)", url, expected)


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def main():
    failed = False
    for label, url, expected in pins():
        actual = sha256_hex(fetch(url))
        if actual == expected:
            print(f"ok       {label}")
        else:
            failed = True
            print(f"MISMATCH {label}\n  url:      {url}\n  pinned:   {expected}\n  fetched:  {actual}")
    if failed:
        print(
            "\nA pinned file changed. If this is a Renovate bump of the commit, review the"
            "\nupstream diff, then put the fetched hash in place of the pinned one."
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
