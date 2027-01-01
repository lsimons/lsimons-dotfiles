#!/usr/bin/env python3
"""Exit 0 when this shell is used from this machine, 1 when from another.

For anything that opens a dialog on this machine's screen, such as
1Password's approval prompt (`1password/rc.sh`). In a Rex terminal the
Rex app's location decides, as it does for `zed` (see zed_remote.py);
otherwise SSH_CONNECTION does. When Rex cannot tell, it says why and
counts as remote: a dialog nobody can see is worse than a sign-in.
"""

import os
import sys

from zed_remote import RexError, remote_client, ssh_client_address


def session_is_local():
    block_id = os.environ.get("REX_BLOCK")
    if block_id:
        return remote_client(block_id) is None
    return ssh_client_address() is None


def main():
    try:
        return 0 if session_is_local() else 1
    except RexError as exc:
        print(f"session_is_local: {exc}; assuming a remote session", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
