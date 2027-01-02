# mise

## npm command-line tools

Command-line tools from npm (ccusage, openspec, pi,
agent-browser) are mise npm-backend tools rather than `npm install -g`
packages. Install one with `install_npm_tool("npm:<package>@<version>")`,
which runs `mise use -g` and removes any copy an earlier `npm install -g`
left behind:

```python
install_npm_tool("npm:ccusage@20")
install_npm_tool("npm:@fission-ai/openspec@2")
```

The version is a prefix on purpose: a major, or major.minor below 1.0.
mise applies the `mise` topic's 7-day `minimum_release_age` to a prefix
and to the tool's dependencies, but not to an exact version. Keep the
spec a string literal in the installer: a Renovate custom manager in
`renovate.json` finds it there and moves the prefix to the next major.
mise's npm tools do not live under one node version, so a node upgrade
no longer strands them, and topgrade's `mise` step upgrades them within
their prefixes.

## Lockfile of global tools

Global mise tools (these npm tools, node, python, fnox, ...) are also
checksum-locked in `~/.config/mise/mise.lock`. mise only creates a global
lockfile through `mise lock --global`, so `mise_use()` in
`script/helpers.py` runs `mise lock --global --platform <this machine>`
when the file is missing. After that mise keeps it current itself: every
`mise use -g`, `mise install` and `mise upgrade` (topgrade's `mise` step)
rewrites it. The lock keeps locked versions that still match their
request, and a version it picks for a prefix still has to pass the 7-day
`minimum_release_age`. `locked = true` is not set, so a tool missing from
the lockfile still installs (and is then added). The file is per machine
and not in this repository.
