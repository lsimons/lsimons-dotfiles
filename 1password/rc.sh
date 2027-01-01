# Let the 1Password desktop app approve `op` requests when this shell is
# used from this machine. Over SSH, or in a Rex terminal used from another
# machine, the app's dialog would open on a screen nobody is looking at,
# so `op` keeps using session tokens (`eval $(op signin)`) there.
#
# Checked on every call, not at shell startup: a Rex terminal can outlive
# the app that opened it and be picked up from another machine. An
# OP_BIOMETRIC_UNLOCK_ENABLED that is already set wins.
#
# Only defined where the desktop app is installed; elsewhere (servers,
# WSL with its op.exe wrapper) `op` is left alone.
if [ -d /Applications/1Password.app ] || command -v 1password > /dev/null 2>&1; then
  op() {
    if [ -z "${OP_BIOMETRIC_UNLOCK_ENABLED:-}" ] \
      && python3 "$HOME/.dotfiles/rex/session_is_local.py"; then
      OP_BIOMETRIC_UNLOCK_ENABLED=true command op "$@"
    else
      command op "$@"
    fi
  }
fi
