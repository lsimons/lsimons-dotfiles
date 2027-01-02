# Writing a topic

Each topic is a directory in the root of this repository.

## Adding a topic

1. Create a directory:
   ```bash
   mkdir ~/.dotfiles/mytopic
   ```

2. Add files:
   - `rc.sh` - Shared shell config (auto-loaded in both bash and zsh)
   - `rc.zsh` - ZSH-specific config (optional)
   - `rc.bash` - Bash-specific config (optional)
   - `mytopic.symlink` - File to symlink
   - `install.py` - Installation script (optional)

3. Re-run installer:
   ```bash
   ~/.dotfiles/script/install.py
   ```

4. List it in the main [README](../README.md#topics). Details go in a `README.md` in
   the topic's directory.

## File naming

- `*.symlink` - Files symlinked to home directory or XDG directories
- `path.sh` / `path.zsh` / `path.bash` - Loaded first, for PATH configuration
- `rc.sh` / `rc.zsh` / `rc.bash` - Loaded next: environment, functions, aliases
- `completion.sh` / `completion.zsh` / `completion.bash` - Loaded last

  In each phase `.sh` is shared by bash and zsh and loads first, then the
  shell's own `.zsh` / `.bash`. Only these names are sourced: any other
  shell file in a topic root fails `check.py`, and scripts that are run
  rather than sourced live in a subdirectory such as `bin/`.
- `install.py` - Topic-specific installation script
- `dependencies.txt` - Other topics that must install first, one per line
- `platforms.txt` - Platforms this topic supports, one per line: `macos`,
  `linux`, or `linux-desktop` for a Linux with a graphical session of its
  own (everything but WSL). Absent means every platform, which is the
  usual case

Loading order: shared and shell-specific `path.*` files first, ordinary shared
and shell-specific files second, then shared and shell-specific `completion.*`
files.

## Packages and platforms

Topic installers should not branch on the platform themselves. Call
`ensure_package()` from `script/helpers.py` with a package name per
platform, and let it pick the manager:

```python
ensure_package("GitHub CLI", brew="gh", apt="gh", command="gh")
ensure_package("topgrade", brew="topgrade", mise="topgrade", command="topgrade")
ensure_package("Ghostty", brew="ghostty", cask=True, apt="ghostty",
               command="ghostty", optional=True)
```

`command=` (or `macos_app=`) is the presence probe. `apt=` is for what
Debian and Ubuntu package well; `mise=` names a tool in the mise
registry (or a `github:owner/repo` release) and is the fallback wherever
no native name is given, which on Ubuntu is most developer CLIs.
`snap=` (plus `snap_classic=True` for classic confinement) is Debian and
Ubuntu's choice for a desktop app with no apt package but a snap from its
own vendor; Zed is the one user. `optional=True` turns "no package for this platform" and "the install
failed" into warnings, which is how the topics for software with no
aarch64 Linux build — Ghostty, Zed, Vivaldi, Quarto — avoid failing the
whole run.

npm command-line tools are installed through mise; see
[mise/README.md](../mise/README.md).

Work that is genuinely platform-shaped, rather than just a different
package name, is the exception and does test `IS_MACOS` / `IS_LINUX` /
`IS_WSL`: the mise GUI PATH hook (a LaunchAgent vs. a systemd
`environment.d` drop-in), the 1Password SSH agent socket and its WSL
bridge, and the docker engine.

A whole topic that only belongs on one platform says so in a
`platforms.txt` instead; a desktop topic lists `linux-desktop` rather
than `linux` so it stays off WSL. `script/install.py` skips the others
and drops any dependency on a skipped topic.

## XDG directories

This setup follows the XDG Base Directory specification:

| Variable | Default | Purpose |
|----------|---------|---------|
| XDG_CONFIG_HOME | ~/.config | Configuration files |
| XDG_DATA_HOME | ~/.local/share | Data files |
| XDG_CACHE_HOME | ~/.cache | Cache files |
| XDG_STATE_HOME | ~/.local/state | State files (logs, history) |

All tools are configured to respect these directories:
- ZSH history: `~/.local/state/zsh/history`
- Bash history: `~/.local/state/bash/history`
- Python history: `~/.local/state/python/history`
- Git config: `~/.config/git/config`
- mise installs/shims: `~/.local/share/mise/`
