#!/usr/bin/env bash
# claude-docker wrapper: runs the upstream run.sh against the personal child
# image (claude-docker/image) instead of the bare claude-code:local.
# ~/.local/bin/claude-docker links here; see claude-docker/install.py.
# Keep it out of the topic root: the shell rc files source <topic>/*.sh.
#
# Both defaults can be overridden from the environment, e.g.
# CLAUDE_DOCKER_IMAGE=claude-code:local to run the upstream image as-is.
set -euo pipefail

# run.sh comes from a checkout of upstream and runs here on the host, so
# only the pinned commit is run. Must match REPO_COMMIT in
# claude-docker/install.py; Renovate bumps both in one PR. Set
# CLAUDE_DOCKER_ALLOW_UNPINNED=1 to run another checkout on purpose (a
# feature branch being worked on, say).
# renovate: datasource=git-refs depName=schubergphilis/claude-docker packageName=https://github.com/schubergphilis/claude-docker currentValue=main
CLAUDE_DOCKER_COMMIT="cb333272b6ca523d76ffb5382b519e4218d3fc1f"

run_sh="${CLAUDE_DOCKER_RUN_SH:-$HOME/git/sbp/claude-docker/run.sh}"
export CLAUDE_DOCKER_IMAGE="${CLAUDE_DOCKER_IMAGE:-claude-code-lsimons:local}"

if [ "${CLAUDE_DOCKER_ALLOW_UNPINNED:-}" != "1" ]; then
  checkout="$(dirname "$run_sh")"
  head="$(git -C "$checkout" rev-parse HEAD 2>/dev/null || true)"
  if [ "$head" != "$CLAUDE_DOCKER_COMMIT" ]; then
    echo "claude-docker: $checkout is at ${head:-<not a git checkout>}," >&2
    echo "  not the pinned $CLAUDE_DOCKER_COMMIT." >&2
    echo "  Check out the pin, then rebuild both images (see claude-docker/install.py):" >&2
    echo "    git -C $checkout fetch origin $CLAUDE_DOCKER_COMMIT" >&2
    echo "    git -C $checkout checkout --detach $CLAUDE_DOCKER_COMMIT" >&2
    echo "  or set CLAUDE_DOCKER_ALLOW_UNPINNED=1 to run it anyway." >&2
    exit 1
  fi
  if [ -n "$(git -C "$checkout" status --porcelain --untracked-files=no 2>/dev/null)" ]; then
    echo "claude-docker: $checkout has local changes to tracked files; refusing to run it." >&2
    echo "  Set CLAUDE_DOCKER_ALLOW_UNPINNED=1 to run it anyway." >&2
    exit 1
  fi
fi

exec "$run_sh" "$@"
