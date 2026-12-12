#!/usr/bin/env python3
"""Installation script for Oh My Zsh"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'script'))
from helpers import (
    XDG_DATA_HOME_STR,
    command_exists,
    dry,
    ensure_package,
    ensure_pinned_checkout,
    info,
    install_symlinks,
    is_dry_run,
    parse_dry_run,
    run_cmd,
    success,
)

# Both checkouts are code that every interactive zsh sources, so each is
# pinned to a commit and moved only when the pin changes (Renovate opens
# the PR; see renovate.json). topgrade's `shell` step, which would pull
# them forward to upstream HEAD, is disabled in topgrade/topgrade.toml.
OMZ_REPO = 'https://github.com/ohmyzsh/ohmyzsh.git'
# renovate: datasource=git-refs depName=ohmyzsh/ohmyzsh packageName=https://github.com/ohmyzsh/ohmyzsh currentValue=master
OMZ_COMMIT = '2dee1cb94f5221de0bc13f4f3fa3680d58207f9e'
OMZ_DIR = Path.home() / '.oh-my-zsh'

P10K_REPO = 'https://github.com/romkatv/powerlevel10k.git'
# renovate: datasource=git-refs depName=romkatv/powerlevel10k packageName=https://github.com/romkatv/powerlevel10k currentValue=master
P10K_COMMIT = '50a35cc8d9f1488d18fb8aea6cddcfc31189cc9f'
P10K_SOURCE_DIR = Path(XDG_DATA_HOME_STR) / 'powerlevel10k'


def install_oh_my_zsh():
    """Check out Oh My Zsh at OMZ_COMMIT in ~/.oh-my-zsh.

    This used to pipe upstream's tools/install.sh from master into sh.
    Besides cloning the repository, that script starts zsh and runs chsh
    (the old call turned both off with RUNZSH=no and CHSH=no) and swaps
    ~/.zshrc for its template, which the zsh topic's linked zshrc does
    not want. So the clone is all that is needed, and a pinned checkout
    does it without running unpinned code. An existing install from
    install.sh is moved to the pin too.
    """
    info("Installing Oh My Zsh...")
    return ensure_pinned_checkout(OMZ_REPO, OMZ_DIR, OMZ_COMMIT, 'Oh My Zsh')


def powerlevel10k_theme_paths():
    """Every place a packaged or cloned theme can be, as oh-my-zsh/rc.zsh
    searches them."""
    candidates = []
    if command_exists('brew'):
        prefix = run_cmd(
            ['brew', '--prefix', 'powerlevel10k'], check=False, capture_output=True
        )
        if prefix.returncode == 0:
            candidates.append(
                Path(prefix.stdout.strip()) / 'share/powerlevel10k/powerlevel10k.zsh-theme'
            )
    candidates += [
        Path('/usr/share/zsh-theme-powerlevel10k/powerlevel10k.zsh-theme'),
        Path('/usr/local/share/powerlevel10k/powerlevel10k.zsh-theme'),
        P10K_SOURCE_DIR / 'powerlevel10k.zsh-theme',
    ]
    return candidates


def install_powerlevel10k():
    info("Installing powerlevel10k...")

    # Homebrew and the AUR package the theme (Arch names the package after
    # what it is rather than after the theme); Debian/Ubuntu do not, so
    # there it is cloned from upstream instead, which is also romkatv's
    # own recommended install. oh-my-zsh/rc.zsh knows every one
    # of these locations.
    if not ensure_package(
        'powerlevel10k',
        brew='powerlevel10k',
        aur='zsh-theme-powerlevel10k',
        optional=True,
    ):
        return False

    if is_dry_run():
        dry(f"would check out {P10K_REPO} at {P10K_COMMIT} in {P10K_SOURCE_DIR} if no packaged theme is found")
        return True
    # The clone is one of the candidates, so test the packaged ones only:
    # an existing clone must still be moved to the pin.
    packaged = [path for path in powerlevel10k_theme_paths() if P10K_SOURCE_DIR not in path.parents]
    if any(path.is_file() for path in packaged):
        success("powerlevel10k theme present")
        return True

    return ensure_pinned_checkout(P10K_REPO, P10K_SOURCE_DIR, P10K_COMMIT, 'powerlevel10k')


def main():
    parse_dry_run()

    install_symlinks(Path(__file__).resolve().parent)
    if not install_oh_my_zsh():
        return 1
    if not install_powerlevel10k():
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
