#!/usr/bin/env python3
"""Install the cairo graphics library and what pycairo needs to build.

Follows https://pycairo.readthedocs.io/en/latest/getting_started.html.
Pycairo itself is not installed globally: it is pulled in per run with
`uv run --with pycairo`, which builds it against this cairo once and caches
the result, so neither the system nor the mise Python is modified.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "script"))
from helpers import ensure_package, error, info, parse_dry_run, success

# (label, brew formula, pacman package, apt package). Debian splits the
# headers into -dev packages; Homebrew and Arch ship them with the library
# (and the Python headers with Python itself).
PACKAGES = [
    ("cairo", "cairo", "cairo", "libcairo2-dev"),
    ("pkg-config", "pkgconf", "pkgconf", "pkg-config"),
    ("Python headers", "python@3", "python", "python3-dev"),
]


def main():
    parse_dry_run()
    info("Installing cairo and pycairo build dependencies...")

    failed = [
        label
        for label, brew, pacman, apt in PACKAGES
        if not ensure_package(label, brew=brew, pacman=pacman, apt=apt)
    ]

    if failed:
        error(f"Failed to install: {', '.join(failed)}")
        return 1

    success("cairo installed; use pycairo via `uv run --with pycairo`")
    return 0


if __name__ == "__main__":
    sys.exit(main())
