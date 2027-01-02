# Platforms

| Platform | Installer | Packages from | Desktop topics | Notes |
|----------|-----------|---------------|----------------|-------|
| macOS | `install.py` | Homebrew (formulae and casks) | yes | Needs `brew install python` first; see [macOS setup](MACOS_SETUP.md) |
| Ubuntu / Debian | `install.py` | apt, mise for the rest | on a desktop session | Tested on real hardware: Ubuntu 26.04 LTS Desktop (GNOME) on an Intel Mac mini (Late 2014); remote use is SSH and Rex. Ubuntu's archive has no mise or 1Password CLI and a stale gh; the bootstrap adds the vendors' apt repositories for those |
| Ubuntu under WSL2 | `install.py` | apt, mise for the rest | no | The Windows host owns editor, browser, fonts and the 1Password app; the `1password/` topic bridges the Windows app's SSH agent and CLI into WSL. See [WSL_UBUNTU_SETUP.md](WSL_UBUNTU_SETUP.md) |
| Windows 11 (native) | `windows/*.ps1` | winget, Scoop, mise | yes | Not handled by `install.py`. PowerShell bootstrap for the Windows host, x64 or ARM64; see [windows/README.md](../windows/README.md). Pair with WSL2 above for the Linux shell |

Topics that belong on one platform name it in `platforms.txt`, and the installer
skips them elsewhere. [TOPICS.md](TOPICS.md) covers how a topic installer
handles platforms.

## Installer troubleshooting

### `ModuleNotFoundError: No module named 'tomllib'`

The installer needs Python 3.11 or newer, and macOS ships 3.9 in the
Command Line Tools. Install a newer Python and re-run:

```bash
brew install python              # macOS
sudo apt-get install -y python3  # Debian/Ubuntu
./script/install.py
```

On a Mac with no Homebrew either, install Homebrew first (see
https://brew.sh). The installer does that itself normally, but it cannot
get that far on Python 3.9.

### A topic was skipped on Linux

Expected for `dock`, `terminal`, `swiftdialog` and `timeout`, and under
WSL also for `fonts`, `ghostty`, `gnome`, `power`, `vivaldi` and `zed` — see
the table above. The installer names every topic it skips and
why.

### XDG directories not created

Re-run installer:
```bash
~/.dotfiles/script/install.py
```
