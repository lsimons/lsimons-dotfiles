#!/usr/bin/env bash
# git sign [--no-push] [<base>]
#
# Re-sign every commit on the current branch since it forked from <base>
# (default: origin/main), verify the signatures, then push.
# Meant for the host: claude-docker sessions commit unsigned by design.
# ~/.local/bin/git-sign links here, which makes it `git sign`; see
# claude-docker/install.py.
#
# The repository was written by a claude-docker session, so nothing in it
# may decide what runs on the host or where the push goes:
# - every git call runs with hooks and core.fsmonitor turned off and no
#   pager (hostgit below);
# - repo-local config (.git/config, config.worktree, anything they include)
#   that could run a program, pick the signing key or program, or redirect
#   the push makes the script refuse (check_local_config);
# - the push goes to origin's same-named branch by explicit refspec, so
#   push.default, remote.*.push and branch.*.merge can't send it elsewhere.
# claude-docker already mounts .git/config read-only in the container; these
# checks cover .git/hooks, refs, nested repositories and a workspace whose
# .git/config it could not overlay, all of which the container can write.
set -euo pipefail

# --no-pager: core.pager and pager.* would run a program for `git log`.
# -c settings reach git's child processes (GIT_CONFIG_PARAMETERS), so the
# rebase's checkouts and a push's subprocesses get them too.
hostgit() {
  git --no-pager -c core.hooksPath=/dev/null -c core.fsmonitor=false "$@"
}

# Repo-local keys that run a program, choose the signing key or program, or
# change where a push goes or how it connects. Matched case-insensitively
# against `git config --list` output, which lowercases section and key names.
UNSAFE_LOCAL_KEYS='^(core\.(fsmonitor|hookspath|sshcommand|pager|editor|askpass|gitproxy|alternaterefscommand|worktree)|sequence\.editor|pager\.|alias\.|gpg\.|user\.signingkey|commit\.gpgsign|include\.|includeif\.|url\.|remote\.[^=]*\.(pushurl|push|receivepack|uploadpack|proxy|vcs)|credential\.|http\.|protocol\.|filter\.|merge\.[^=]*\.driver|diff\.[^=]*\.(command|textconv)|ssh\.)'

# sbx gives a claude-sbx or opencode-sbx clone a remote "sandbox-<name>" whose uploadpack runs
# sbx. Accept exactly that command, for that sandbox and the sbx on PATH. The
# value is read on its own: in `git config --list` output, one with a newline
# in it would show only its innocent first line.
is_sbx_uploadpack() {
  local name="$1" value sbx prefix suffix socket
  [[ "$name" =~ ^[A-Za-z0-9-]+$ ]] || return 1
  sbx=$(command -v sbx) || return 1
  value=$(hostgit config --get-all "remote.sandbox-$name.uploadpack") || return 1
  prefix="env -u DOCKER_SANDBOXES_APP_NAME DOCKER_SANDBOXES_API='"
  suffix="' '$sbx' upload-pack '$name'"
  [[ "$value" == "$prefix"*"$suffix" ]] || return 1
  socket="${value#"$prefix"}"
  socket="${socket%"$suffix"}"
  [[ "$socket" == /* && "$socket" != *"'"* ]]
}

check_local_config() {
  local found line name unsafe=""
  found=$(hostgit config --list --show-scope \
    | awk -F '\t' '$1 == "local" || $1 == "worktree" { print $2 }' \
    | grep -iE "$UNSAFE_LOCAL_KEYS" || true)
  while IFS= read -r line; do
    [ -n "$line" ] || continue
    if [[ "$line" == remote.sandbox-*.uploadpack=* ]]; then
      name="${line#remote.sandbox-}"
      if is_sbx_uploadpack "${name%%.uploadpack=*}"; then
        continue
      fi
    fi
    unsafe+="${unsafe:+$'\n'}$line"
  done <<<"$found"
  if [ -n "$unsafe" ]; then
    echo "git sign: refusing: repository config sets keys that could run code or redirect the push:" >&2
    printf '  %s\n' "$unsafe" >&2
    echo "git sign: a claude-docker session may have written them; check .git/config and remove them on the host" >&2
    exit 1
  fi
}

# origin's own URL, not `git remote get-url`: url.*.insteadOf from the
# global config is the owner's, and get-url would hide what the repo says.
check_origin_url() {
  local url
  if ! url=$(hostgit config --get remote.origin.url); then
    echo "git sign: no remote named origin" >&2
    exit 1
  fi
  case "$url" in
    https://* | ssh://* | [A-Za-z0-9]*@[A-Za-z0-9]*:*) ;;
    *)
      echo "git sign: refusing to push to origin $url: expected an https://, ssh:// or user@host: URL" >&2
      exit 1
      ;;
  esac
  echo "git sign: origin is $url"
}

push=1
if [ "${1:-}" = "--no-push" ]; then
  push=0
  shift
fi
base_ref="${1:-origin/main}"

check_local_config

branch=$(hostgit symbolic-ref --short HEAD)
# The push below goes to refs/heads/$branch on origin, so this guards the
# destination, not just the local name.
if [ "$branch" = "main" ] || [ "$branch" = "master" ] || [ "$branch" = "${base_ref#origin/}" ]; then
  echo "git sign: refusing to rewrite $branch" >&2
  exit 1
fi

# Without this, signed commits report %G? = N, same as unsigned ones.
# check_local_config has refused a repo-local gpg.*, so this is the owner's.
if [ -z "$(hostgit config --get gpg.ssh.allowedSignersFile)" ]; then
  echo "git sign: gpg.ssh.allowedSignersFile is not set; signatures can't be verified" >&2
  exit 1
fi

if [ "$push" = "1" ]; then
  check_origin_url
fi

# No fetch on purpose: fetching would move origin/<branch> and weaken
# --force-with-lease below.
fork_point=$(hostgit merge-base HEAD "$base_ref")
if [ -z "$(hostgit rev-list "$fork_point..HEAD")" ]; then
  echo "git sign: no commits on $branch since $base_ref"
  exit 0
fi

# Replay onto the fork point, not $base_ref, so the base never moves and
# nothing can conflict. -f is required: without it git sees the branch as
# up to date and signs nothing.
if ! hostgit rebase --force-rebase --gpg-sign "$fork_point"; then
  echo "git sign: rebase failed; run 'git rebase --abort' to get back" >&2
  exit 1
fi

hostgit log --format='%h %G? %GS %s' "$fork_point..HEAD"
# Captured first rather than piped: with pipefail, grep -q exiting early
# can SIGPIPE git log, fail the pipeline, and so skip this check.
statuses=$(hostgit log --format='%G?' "$fork_point..HEAD")
if grep -qv '^G$' <<<"$statuses"; then
  echo "git sign: some commits lack a good signature (see above); not pushing" >&2
  exit 1
fi

if [ "$push" = "0" ]; then
  exit 0
fi
# An explicit destination: the lease and --force-if-includes check it
# against refs/remotes/origin/$branch, and a new branch gets its upstream.
set_upstream=()
if ! hostgit rev-parse --abbrev-ref --symbolic-full-name '@{upstream}' >/dev/null 2>&1; then
  set_upstream=(--set-upstream)
fi
hostgit push ${set_upstream[@]+"${set_upstream[@]}"} \
  --force-with-lease="refs/heads/$branch" --force-if-includes \
  origin "HEAD:refs/heads/$branch"
