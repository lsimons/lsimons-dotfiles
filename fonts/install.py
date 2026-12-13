#!/usr/bin/env python3
"""Installation script for fonts"""

import io
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "script"))
from helpers import (
    IS_DEBIAN,
    XDG_DATA_HOME_STR,
    dry,
    ensure_package,
    error,
    info,
    is_dry_run,
    parse_dry_run,
    success,
    verify_sha256,
)

# (label, brew cask, pacman package, apt package, optional). Arch splits
# and renames these: Homebrew's font-lilex + font-lilex-nerd-font are one
# ttf-lilex-nerd package, and there is no aarch64 build of Iosevka in the
# repos, so it is left to fontconfig's fallbacks rather than failing the
# run. Debian/Ubuntu package Iosevka (fonts-iosevka, universe) but not
# Lilex at all, which makes Lilex optional too; the Nerd Font variant,
# the one the Ghostty and Zed configs use, comes from the Nerd Fonts
# release there instead (see install_lilex_nerd_font).
FONTS = [
    ("Cascadia Code", "font-cascadia-code", "ttf-cascadia-code", "fonts-cascadia-code", False),
    ("Iosevka", "font-iosevka", "otf-iosevka", "fonts-iosevka", True),
    ("JetBrains Mono", "font-jetbrains-mono", "ttf-jetbrains-mono", "fonts-jetbrains-mono", False),
    ("Lilex", "font-lilex", "ttf-lilex-nerd", None, True),
    ("Lilex Nerd Font", "font-lilex-nerd-font", "ttf-lilex-nerd", None, True),
]
RELEASE_FONT = "Lilex Nerd Font"

# Lilex Nerd Font from the Nerd Fonts GitHub release, for Debian/Ubuntu.
# Pinned to the release's SHA-256 (as listed in its SHA-256.txt asset).
# Renovate bumps the version; the SHA-256 must then be updated by hand,
# and until it is, script/verify_pins.py fails CI on the bump PR (it
# prints the hash it found).
# renovate: datasource=github-releases depName=ryanoasis/nerd-fonts
NERD_FONTS_VERSION = "v3.5.1"
LILEX_NERD_FONT_SHA256 = "34ba9564bcb32c03d2d8e1404e72c5c4320fa99231ba99f4c566a24224f350a3"
LILEX_NERD_FONT_URL = (
    "https://github.com/ryanoasis/nerd-fonts/releases/download/"
    f"{NERD_FONTS_VERSION}/Lilex.tar.xz"
)
# fontconfig scans $XDG_DATA_HOME/fonts on every distribution.
LILEX_FONT_DIR = Path(XDG_DATA_HOME_STR) / "fonts" / "lilex-nerd-font"
# Records which archive the directory holds, so a re-run is a no-op and
# a version bump replaces the files.
STAMP = LILEX_FONT_DIR / ".lsimons-dotfiles-sha256"

USER_AGENT = "lsimons-dotfiles (+https://github.com/lsimons/lsimons-dotfiles)"


def font_members(archive):
    """The .ttf files in the archive, by base name (no paths, no links)."""
    return [m for m in archive.getmembers() if m.isfile() and m.name.endswith(".ttf")]


def install_lilex_nerd_font():
    try:
        if STAMP.read_text().strip() == LILEX_NERD_FONT_SHA256:
            success(f"{RELEASE_FONT} {NERD_FONTS_VERSION} already installed")
            return True
    except OSError:
        pass
    if is_dry_run():
        dry(f"would download {LILEX_NERD_FONT_URL}, check its SHA-256 and unpack it into {LILEX_FONT_DIR}")
        return True

    info(f"Installing {RELEASE_FONT} {NERD_FONTS_VERSION} from the Nerd Fonts release...")
    request = urllib.request.Request(LILEX_NERD_FONT_URL, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            data = response.read()
    except OSError as exc:
        error(f"Could not download {LILEX_NERD_FONT_URL}: {exc}")
        return False
    if not verify_sha256(data, LILEX_NERD_FONT_SHA256, LILEX_NERD_FONT_URL):
        return False

    # Unpack next to the target, then swap it in, so a failure halfway
    # leaves the previous version (or nothing) rather than half of one.
    LILEX_FONT_DIR.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=LILEX_FONT_DIR.parent) as tmp:
        staging = Path(tmp) / "fonts"
        staging.mkdir()
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:xz") as archive:
            members = font_members(archive)
            if not members:
                error(f"{LILEX_NERD_FONT_URL} contains no .ttf files")
                return False
            for member in members:
                source = archive.extractfile(member)
                if source is None:
                    continue
                (staging / Path(member.name).name).write_bytes(source.read())
        (staging / STAMP.name).write_text(LILEX_NERD_FONT_SHA256 + "\n")
        if LILEX_FONT_DIR.exists():
            shutil.rmtree(LILEX_FONT_DIR)
        staging.rename(LILEX_FONT_DIR)

    result = subprocess.run(["fc-cache", "-f", str(LILEX_FONT_DIR)], check=False)
    if result.returncode != 0:
        error(f"fc-cache failed for {LILEX_FONT_DIR}")
        return False
    success(f"{RELEASE_FONT} {NERD_FONTS_VERSION} installed in {LILEX_FONT_DIR} ({len(members)} files)")
    return True


def main():
    parse_dry_run()
    info("Installing fonts...")

    for label, brew, pacman, apt, optional in FONTS:
        if IS_DEBIAN and label == RELEASE_FONT:
            if not install_lilex_nerd_font():
                error(f"Failed to install {label}")
                return 1
            continue
        if not ensure_package(
            label, brew=brew, cask=True, pacman=pacman, apt=apt, optional=optional
        ):
            error(f"Failed to install {label}")
            return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
