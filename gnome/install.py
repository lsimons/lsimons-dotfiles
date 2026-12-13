#!/usr/bin/env python3
"""Installation script for the GNOME desktop layer (Ubuntu Desktop).

The GNOME counterpart of `omarchy/` on Hyprland and `dock/` plus
`terminal/` on macOS. It only adjusts GNOME's own settings, through
gsettings, and one file under ~/.config:

* Dash favourites: the apps `dock/` pins on macOS, appended when their
  desktop entry exists. Favourites already there stay, like the Dock.
* Ghostty as the default terminal, via ~/.config/xdg-terminals.list
  (xdg-terminal-exec), ahead of the system's Ptyxis.
* Dark style, matching the LSD Warm Dark default elsewhere: GNOME's
  color-scheme, and on Ubuntu the dark variant of the Yaru GTK and icon
  themes (what Settings > Appearance does).
* The monospace font: Ghostty's font family when it is installed,
  otherwise JetBrains Mono, at the size already set.

Everything is skipped when gnome-shell is not installed (Omarchy, a
server), and the gsettings part when there is no session bus to reach
dconf: without one gsettings falls back to a memory backend and every
write would silently vanish.
"""

import ast
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "script"))
from helpers import (
    HOME,
    XDG_CONFIG_HOME,
    dry,
    error,
    info,
    is_dry_run,
    link_file,
    parse_dry_run,
    success,
    warn,
)

TOPIC_DIR = Path(__file__).resolve().parent

# The apps dock/install.py pins on macOS, in Dock order, by desktop entry
# id (the snap's entry is <snap>_<app>.desktop).
FAVORITES = [
    "vivaldi-stable.desktop",
    "com.mitchellh.ghostty.desktop",
    "zed_zed.desktop",
    "1password.desktop",
    "org.gnome.Settings.desktop",
]

APPLICATION_DIRS = [
    HOME / ".local" / "share" / "applications",
    Path("/usr/local/share/applications"),
    Path("/usr/share/applications"),
    Path("/var/lib/snapd/desktop/applications"),
]

TERMINALS_LIST = XDG_CONFIG_HOME / "xdg-terminals.list"

# Ghostty's font-family (ghostty/config.symlink), then a fallback that
# Ubuntu packages (fonts/install.py).
MONOSPACE_FAMILIES = ["Lilex Nerd Font Mono", "JetBrains Mono"]

THEMES_DIR = Path("/usr/share/themes")
ICONS_DIR = Path("/usr/share/icons")


def gnome_installed():
    """gnome-shell on PATH. Probed directly rather than via command_exists,
    which answers no in dry-run, so the dry run shows the real plan."""
    return shutil.which("gnome-shell") is not None


def gsettings_get(schema, key):
    result = subprocess.run(
        ["gsettings", "get", schema, key], capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def gsettings_set(schema, key, value, label):
    """Set a key to a GVariant text `value` unless it already has it."""
    current = gsettings_get(schema, key)
    if current == value:
        success(f"{label} already set")
        return True
    if is_dry_run():
        dry(f"would run: gsettings set {schema} {key} {value}")
        return True
    result = subprocess.run(
        ["gsettings", "set", schema, key, value], capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        error(f"Setting {schema} {key} failed: {result.stderr.strip()}")
        return False
    success(f"{label} set to {value}")
    return True


def gvariant_string(text):
    """GVariant text for a string, e.g. 'Yaru-dark'."""
    return repr(str(text))


def parse_string_list(gvariant):
    """A GVariant `as` in text form (['a', 'b'] or @as []) as a list."""
    if gvariant is None:
        return []
    if gvariant.startswith("@as"):
        gvariant = gvariant[len("@as"):].strip()
    return list(ast.literal_eval(gvariant))


def parse_string(gvariant):
    return ast.literal_eval(gvariant) if gvariant else ""


def desktop_entry_exists(entry):
    return any((directory / entry).is_file() for directory in APPLICATION_DIRS)


def merged_favorites(current, wanted, exists=desktop_entry_exists):
    """`current` plus every installed entry of `wanted` not in it yet."""
    merged = list(current)
    for entry in wanted:
        if entry not in merged and exists(entry):
            merged.append(entry)
    return merged


def dark_variant(theme, available):
    """The dark variant of a Yaru theme name, if that variant exists.

    `Yaru` -> `Yaru-dark`, `Yaru-blue` -> `Yaru-blue-dark`. Anything
    already dark, not Yaru, or without an installed dark variant is
    returned unchanged.
    """
    if not theme.startswith("Yaru") or theme.endswith("-dark"):
        return theme
    candidate = f"{theme}-dark"
    return candidate if candidate in available else theme


def installed_font_families():
    result = subprocess.run(
        ["fc-list", ":", "family"], capture_output=True, text=True, check=False
    )
    families = set()
    for line in (result.stdout or "").splitlines():
        families.update(name.strip() for name in line.split(","))
    return families


def monospace_font(current, families):
    """`<family> <size>` for the first installed family, keeping the size."""
    size = current.rsplit(" ", 1)[-1] if current else "11"
    if not size.replace(".", "", 1).isdigit():
        size = "11"
    for family in MONOSPACE_FAMILIES:
        if family in families:
            return f"{family} {size}"
    return current


def configure_favorites():
    current = parse_string_list(gsettings_get("org.gnome.shell", "favorite-apps"))
    merged = merged_favorites(current, FAVORITES)
    for entry in FAVORITES:
        if not desktop_entry_exists(entry):
            warn(f"Not adding {entry} to the dash: no such desktop entry")
    return gsettings_set(
        "org.gnome.shell", "favorite-apps", repr(merged), "Dash favourites"
    )


def configure_appearance():
    ok = gsettings_set(
        "org.gnome.desktop.interface", "color-scheme", "'prefer-dark'", "Dark style"
    )
    for key, directory in (("gtk-theme", THEMES_DIR), ("icon-theme", ICONS_DIR)):
        current = parse_string(gsettings_get("org.gnome.desktop.interface", key))
        available = {p.name for p in directory.iterdir()} if directory.is_dir() else set()
        wanted = dark_variant(current, available)
        if wanted != current:
            ok = gsettings_set(
                "org.gnome.desktop.interface", key, gvariant_string(wanted), key
            ) and ok
    return ok


def configure_monospace_font():
    current = parse_string(gsettings_get("org.gnome.desktop.interface", "monospace-font-name"))
    wanted = monospace_font(current, installed_font_families())
    if wanted == current:
        success(f"Monospace font already {current}")
        return True
    return gsettings_set(
        "org.gnome.desktop.interface", "monospace-font-name",
        gvariant_string(wanted), "Monospace font",
    )


def main():
    parse_dry_run()
    if not gnome_installed():
        info("GNOME is not installed on this machine; skipping the GNOME desktop layer")
        return 0
    info("Configuring the GNOME desktop...")

    ok = link_file(TOPIC_DIR / "xdg-terminals.list", TERMINALS_LIST)

    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        warn(
            "No D-Bus session bus (DBUS_SESSION_BUS_ADDRESS is unset); "
            "skipping the gsettings part. Re-run from a desktop or SSH login session."
        )
        return 0 if ok else 1

    ok = configure_favorites() and ok
    ok = configure_appearance() and ok
    ok = configure_monospace_font() and ok
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
