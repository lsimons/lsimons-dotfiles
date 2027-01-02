# Ubuntu setup

For Ubuntu under WSL2, see [WSL_UBUNTU_SETUP.md](WSL_UBUNTU_SETUP.md).

Nothing to prepare on Ubuntu 24.04 or newer, whose `python3` (3.12) is
new enough. On an older release, install a 3.11+ `python3` first (Ubuntu 22.04
ships 3.10, which is too old). Run the [install steps](../README.md#install). The bootstrap adds the
vendor apt repositories for mise, GitHub CLI, 1Password and Tailscale, which
Ubuntu's archive lacks or ships stale; the remaining developer CLIs come
from mise. Desktop topics (fonts, Ghostty, Zed, Vivaldi) install on a
desktop session and are skipped on a server or under WSL. Ghostty and
Iosevka come from Ubuntu's archive (26.04 and newer), Vivaldi from
Vivaldi's apt repository, and Zed from Zed Industries' snap. The
`gnome/` topic adds the dash favourites, default terminal and dark style
on Ubuntu Desktop, and `power/` keeps a remote-first machine awake.
