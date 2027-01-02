# Power (`power`)

A machine used remotely must not suspend: a sleeping box drops off the
tailnet and nothing can wake it from another machine. The `power/`
topic turns sleep off per machine:

```json
{
  "power": {
    "sleep": false
  }
}
```

- `sleep: false` writes `/etc/systemd/sleep.conf.d/10-lsimons-dotfiles.conf`
  with `AllowSuspend=no`, `AllowHibernation=no`,
  `AllowSuspendThenHibernate=no` and `AllowHybridSleep=no`. logind then
  reports suspend as unavailable, so GNOME hides it and never suspends on
  idle (the login screen included), and `systemctl suspend` refuses.
  This replaces masking `sleep.target` and friends by hand.
- `true`, or no key, removes that drop-in if an earlier run wrote it.
  Masks set by hand are left alone; undo them with
  `sudo systemctl unmask sleep.target suspend.target hibernate.target hybrid-sleep.target`.
