#!/usr/bin/env python3
"""Installation script for the OpenSSH server.

Opt-in per machine through `remoteAccess.sshd` in
`machines/<hostname>.json`. On an enabled machine it:

* writes the machine's `ssh.keys` entries with `auth: true` into a
  marked block of `~/.ssh/authorized_keys` — the same 1Password-held
  keys the other enrolled machines authenticate with, so no key
  material is copied around. The block is rewritten from the config on
  every run, so a key removed from the config or set to `auth: false`
  stops working. Lines outside the block (another device, a one-off
  ssh-copy-id) are kept, except a copy of a key the machine config
  knows about: that key's access is the config's to decide;
* drops a hardening snippet into `/etc/ssh/sshd_config.d/` that turns
  off password and root logins — but only once `authorized_keys` has at
  least one key, because doing it earlier would lock the machine out.
  The snippet is written before the server is installed or started,
  checked with `sshd -t` once the server has started, and after the
  (re)load `sshd -T` must report it in effect; if any of that fails the
  server is stopped, not left running with password logins;
* installs and enables the OpenSSH server;
* opens port 22 in ufw, restricted to `remoteAccess.allowFrom` when
  set, and deletes any earlier port-22 rule this topic added (a wider
  allowFrom from before).

When `remoteAccess.sshd` is turned off on a machine this topic set up
(the hardening snippet is the sign of that), the server is stopped and
disabled, this topic's ufw rules are deleted and the managed
authorized_keys block is emptied. The snippet stays: keys-only is still
the right setting if the server is ever started by hand.

On macOS only the authorized_keys and hardening steps run. Whether the
server is on is Remote Login in System Settings (General > Sharing):
this topic reports that switch and never changes it, and it leaves the
macOS firewall alone.
"""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'script'))
from helpers import (
    IS_ARCH,
    IS_DEBIAN,
    IS_MACOS,
    SSH_CONFIG_DIR,
    chmod,
    dry,
    ensure_package,
    error,
    get_machine_ssh_config,
    get_remote_access_config,
    info,
    is_dry_run,
    make_dir,
    parse_dry_run,
    run_cmd,
    success,
    sudo_write_file,
    systemctl_disable,
    systemctl_enable,
    ufw_allow,
    ufw_remove_stale,
    warn,
)

AUTHORIZED_KEYS = SSH_CONFIG_DIR / "authorized_keys"
BLOCK_BEGIN = "# BEGIN lsimons-dotfiles (sshd/install.py rewrites this block from machines/<hostname>.json)"
BLOCK_END = "# END lsimons-dotfiles"
# Matched by prefix, so a later rewording of BLOCK_BEGIN still finds an
# old block.
_BEGIN_PREFIX = "# BEGIN lsimons-dotfiles"
_END_PREFIX = "# END lsimons-dotfiles"
_KEY_TYPE = re.compile(r"^(ssh-|ecdsa-|sk-)")

HARDENING_PATH = Path("/etc/ssh/sshd_config.d/10-lsimons-dotfiles.conf")
HARDENING = """\
# Managed by lsimons-dotfiles (sshd/install.py). Keys only: the machine's
# authorized_keys is generated from machines/<hostname>.json.
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no
"""
# What `sshd -T` must print once HARDENING is in effect. It is not when
# the main sshd_config lacks `Include /etc/ssh/sshd_config.d/*.conf`
# (an unmerged .pacnew, a hand-edited file) or sets these first.
EXPECTED_SETTINGS = {
    "passwordauthentication": "no",
    "kbdinteractiveauthentication": "no",
    "permitrootlogin": "no",
}

# Arch calls the unit sshd, Debian and Ubuntu call it ssh. Ubuntu 22.10+
# also has ssh.socket, which listens on 22 by itself.
UNIT = "sshd" if IS_ARCH else "ssh"
SOCKET_UNIT = "ssh.socket"

UFW_COMMENT = "ssh"


def config_public_keys():
    """(authorized, known): the machine config's keys that may log in
    here, and every key it lists, `auth: false` ones included."""
    ssh_config = get_machine_ssh_config() or {}
    keys = [key for key in ssh_config.get("keys", []) if key.get("public_key")]
    authorized = [key["public_key"].strip() for key in keys if key.get("auth")]
    known = [key["public_key"].strip() for key in keys]
    return authorized, known


def authorized_public_keys():
    """Public keys from the machine config that may log in here."""
    return config_public_keys()[0]


def key_identity(line):
    """(type, base64 blob) of an authorized_keys line, or None.

    Options before the key and the comment after it are ignored, so the
    same key with another comment is still recognised.
    """
    tokens = line.split()
    for index, token in enumerate(tokens[:-1]):
        if _KEY_TYPE.match(token):
            return token, tokens[index + 1]
    return None


def render_authorized_keys(existing, authorized, known):
    """The new authorized_keys text: `authorized` in the managed block,
    every other line of `existing` kept as it was.

    A line outside the block that holds a key from `known` (the machine
    config's keys) is dropped: if the config still authorizes the key it
    is in the block, and if it does not, it must not log in. With no
    `authorized` keys there is no block. Raises ValueError for a block
    with no end marker rather than guess where it stops.
    """
    known_ids = {key_identity(key) for key in known} - {None}
    outside = []
    in_block = False
    for line in existing.splitlines():
        stripped = line.strip()
        if stripped.startswith(_BEGIN_PREFIX):
            if in_block:
                raise ValueError("nested BEGIN lsimons-dotfiles marker")
            in_block = True
            continue
        if stripped.startswith(_END_PREFIX):
            if not in_block:
                raise ValueError("END lsimons-dotfiles marker without a BEGIN")
            in_block = False
            continue
        if in_block:
            continue
        if not stripped.startswith("#") and key_identity(stripped) in known_ids:
            continue
        outside.append(line)
    if in_block:
        raise ValueError("BEGIN lsimons-dotfiles marker without an END")

    lines = list(outside)
    if authorized:
        lines += [BLOCK_BEGIN, *authorized, BLOCK_END]
    return "".join(line + "\n" for line in lines)


def count_keys(text):
    return sum(
        1 for line in text.splitlines() if line.strip() and not line.strip().startswith("#")
    )


def install_authorized_keys(authorized, known):
    """Rewrite the managed block of authorized_keys from the machine config.

    Returns the number of keys authorized_keys holds afterwards (inside
    and outside the block), or None when the file could not be parsed.
    """
    existing = AUTHORIZED_KEYS.read_text() if AUTHORIZED_KEYS.exists() else ""
    try:
        content = render_authorized_keys(existing, authorized, known)
    except ValueError as exc:
        error(f"{AUTHORIZED_KEYS}: {exc}; fix the markers by hand and re-run")
        return None
    key_count = count_keys(content)
    if content == existing:
        success(f"{AUTHORIZED_KEYS} already matches the machine config")
        return key_count

    if is_dry_run():
        dry(f"would rewrite the lsimons-dotfiles block of {AUTHORIZED_KEYS} ({len(authorized)} key(s))")
        return key_count

    make_dir(SSH_CONFIG_DIR, mode=0o700)
    # Write a sibling and rename it over, so sshd never reads a
    # half-written file.
    tmp = AUTHORIZED_KEYS.with_name(AUTHORIZED_KEYS.name + ".lsimons-dotfiles.tmp")
    tmp.write_text(content)
    chmod(tmp, 0o600)
    tmp.replace(AUTHORIZED_KEYS)
    success(f"Wrote {AUTHORIZED_KEYS}: {len(authorized)} machine-config key(s), {key_count} in all")
    return key_count


def has_managed_block():
    try:
        text = AUTHORIZED_KEYS.read_text()
    except OSError:
        return False
    return any(line.strip().startswith(_BEGIN_PREFIX) for line in text.splitlines())


def install_server():
    return ensure_package("OpenSSH server", pacman="openssh", apt="openssh-server", command="sshd")


def write_hardening(key_count):
    """Write the keys-only snippet, once there is a key to log in with.

    Returns (ok, changed).
    """
    if key_count == 0:
        warn("No authorized_keys yet; leaving password authentication enabled")
        warn("Mark a key `auth: true` in the machine config, or add one by hand, and re-run")
        return True, False
    changed = sudo_write_file(HARDENING_PATH, HARDENING)
    if not HARDENING_PATH.exists() and not is_dry_run():
        error(f"{HARDENING_PATH} was not written; password login is still enabled")
        return False, changed
    return True, changed


def hardening_gaps(sshd_t_output):
    """Settings from EXPECTED_SETTINGS that `sshd -T` output does not show.

    Returns "name=value" strings (value "unset" when absent); empty when
    the hardening is in effect.
    """
    effective = {}
    for line in sshd_t_output.splitlines():
        name, _, value = line.strip().partition(" ")
        if name:
            effective[name.lower()] = value.strip().lower()
    return [
        f"{name}={effective.get(name, 'unset')}"
        for name, wanted in EXPECTED_SETTINGS.items()
        if effective.get(name) != wanted
    ]


def check_config():
    """`sshd -t`: the full config, snippet included, parses."""
    if is_dry_run():
        dry("would run: sudo sshd -t")
        return True
    result = run_cmd(["sudo", "sshd", "-t"], check=False, capture_output=True)
    if result.returncode != 0:
        error(f"sshd -t rejected the configuration: {(result.stderr or '').strip()}")
        return False
    return True


def verify_hardening():
    """`sshd -T` reports password, keyboard-interactive and root login off.

    On macOS, `sshd -T` cannot run before Remote Login has ever made
    host keys; that is reported, not failed, since no server is running
    to accept a password either.
    """
    if is_dry_run():
        dry("would run: sudo sshd -T and check the hardening is in effect")
        return True
    result = run_cmd(["sudo", "sshd", "-T"], check=False, capture_output=True)
    if result.returncode != 0:
        detail = (result.stderr or "").strip()
        if IS_MACOS:
            warn(f"Could not check the effective sshd settings (sshd -T: {detail})")
            return True
        error(f"sshd -T failed: {detail}")
        return False
    gaps = hardening_gaps(result.stdout or "")
    if gaps:
        error(f"{HARDENING_PATH} is not in effect: sshd -T shows {', '.join(gaps)}")
        error("Check that /etc/ssh/sshd_config has `Include /etc/ssh/sshd_config.d/*.conf` "
              "before any of these settings (an unmerged .pacnew is a common cause)")
        return False
    success("sshd -T confirms password, keyboard-interactive and root login are off")
    return True


def reload_server():
    if is_dry_run():
        dry(f"would run: sudo systemctl reload {UNIT}")
        return True
    result = run_cmd(["sudo", "systemctl", "reload", UNIT], check=False, capture_output=True)
    if result.returncode != 0:
        error(f"Failed to reload {UNIT}: {(result.stderr or '').strip()}")
        return False
    success(f"{UNIT} reloaded")
    return True


def unit_on(unit):
    """Whether a systemd unit is enabled or running. Needs no sudo; a
    unit that does not exist is neither."""
    for state in ("is-enabled", "is-active"):
        result = run_cmd(["systemctl", state, "--quiet", unit], check=False, capture_output=True)
        if result.returncode == 0:
            return True
    return False


def stop_server():
    """Stop and disable the SSH server (and Ubuntu's ssh.socket).

    Established sessions survive: systemd leaves per-connection sshd
    processes alone. Returns True when nothing is left listening.
    """
    ok = True
    for unit in ([SOCKET_UNIT] if IS_DEBIAN else []) + [UNIT]:
        if unit_on(unit) and not systemctl_disable(unit):
            ok = False
    return ok


def fail_closed(reason):
    error(f"{reason}; stopping {UNIT} rather than leave it accepting passwords")
    stop_server()
    return 1


def harden_macos(key_count):
    ok, _ = write_hardening(key_count)
    if not ok:
        return False
    if key_count == 0:
        return True
    # launchd starts one sshd per connection, so there is no daemon
    # to reload: the next login reads the new snippet.
    return verify_hardening()


def remote_login_enabled():
    """Whether macOS Remote Login is on. Read-only, needs no sudo."""
    result = run_cmd(
        ["launchctl", "print", "system/com.openssh.sshd"], check=False, capture_output=True
    )
    return result.returncode == 0


def configure_macos(authorized, known):
    """Authorize the machine-config keys and turn off password login.

    Remote Login itself is left to the user.
    """
    info("Authorizing SSH keys (Remote Login itself stays a System Settings choice)...")
    key_count = install_authorized_keys(authorized, known)
    if key_count is None:
        return 1
    if not harden_macos(key_count):
        return 1
    if remote_login_enabled():
        success("Remote Login is on")
    else:
        warn("Remote Login is off, so the authorized keys are unused for now")
        warn("Turn it on in System Settings > General > Sharing to accept SSH logins")
    return 0


def configure_linux(remote, authorized, known):
    info("Installing the OpenSSH server...")
    key_count = install_authorized_keys(authorized, known)
    if key_count is None:
        return 1

    # The snippet goes in before the package: Debian starts the server
    # as part of installing it.
    hardening_ok, hardening_changed = write_hardening(key_count)
    if not hardening_ok:
        return fail_closed("Hardening could not be written")
    if not install_server():
        return 1
    # sshd -t needs host keys and /run/sshd, which first exist once the
    # unit has started; the snippet is already in place by then.
    if not systemctl_enable(UNIT):
        return 1
    if not check_config():
        return fail_closed("The sshd configuration is invalid")
    if hardening_changed and not reload_server():
        return fail_closed(f"{UNIT} did not reload the hardening")
    if key_count and not verify_hardening():
        return fail_closed("Password login is not off")

    allow_from = remote.get("allowFrom")
    if not ufw_allow(22, "tcp", UFW_COMMENT, from_cidr=allow_from):
        return 1
    if not ufw_remove_stale(22, "tcp", UFW_COMMENT, from_cidr=allow_from):
        return 1
    return 0


def teardown(known):
    """Undo what an earlier enabled run set up, now that the flag is off."""
    ok = True
    if has_managed_block():
        info("remoteAccess.sshd is off; removing the machine-config keys from authorized_keys")
        ok = install_authorized_keys([], known) is not None
    if IS_MACOS or not HARDENING_PATH.exists():
        return ok
    info(f"remoteAccess.sshd is off; stopping {UNIT} and closing port 22 again")
    ok = stop_server() and ok
    ok = ufw_remove_stale(22, "tcp", UFW_COMMENT, wanted=False) and ok
    return ok


def main():
    parse_dry_run()

    remote = get_remote_access_config()
    authorized, known = config_public_keys()
    if not remote.get("sshd"):
        info("remoteAccess.sshd is not enabled for this machine; skipping the SSH server")
        return 0 if teardown(known) else 1

    if IS_MACOS:
        return configure_macos(authorized, known)

    if not (IS_ARCH or IS_DEBIAN):
        error("The SSH server is only set up for Arch and Debian/Ubuntu here")
        return 1

    return configure_linux(remote, authorized, known)


if __name__ == '__main__':
    sys.exit(main())
