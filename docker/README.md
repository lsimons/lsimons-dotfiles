# Docker

Rancher Desktop on macOS; the docker engine, compose and buildx on Linux.

## Rancher Desktop (`docker`)

```json
{
  "docker": {
    "vmMemoryGB": 4,
    "vmCPUs": 2,
    "kubernetes": false
  }
}
```

On macOS the `docker/` topic sizes Rancher Desktop's VM from these and
gives every Mac the same fixed settings: the moby engine (the docker CLI
needs it), no autostart, manual PATH management and no updater (Homebrew
and these dotfiles own both), no telemetry, and VZ with virtiofs.
`kubernetes` defaults to `false`; memory and CPUs are left alone when
unset. The whole `docker` key is optional.

A Rancher Desktop that has never been opened is started once with
`rdctl start --no-modal-dialogs --wait` and all of these settings, which
skips its first-run dialog and creates `~/.rd/bin` with the docker CLI.
After that the installer uses `rdctl set`, and only for settings that
differ. `rdctl set` only reaches a running Rancher Desktop; a stopped one
is left stopped and the installer prints the command instead. Linux has
no VM and ignores this key.
