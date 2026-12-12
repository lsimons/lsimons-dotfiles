#!/usr/bin/env python3
"""Generate per-repository coding-agent config from mise tasks and overrides.

For each directory given on the command line (or, if none, every sibling of
the repositories root that has a .mise.toml or Claude override), write:

* .claude/settings.json "allow" permissions for each mise task plus Claude
  overrides
* .opencode/opencode.json "ask" permissions for each mise task
* .codex/rules/mise.rules is no longer generated; an existing one is backed
  up and removed (see `build_codex_rules`)

Claude overrides live in overrides/claude/<repo-name>.json. Their
allow/deny/ask lists are merged with generated permissions and deduplicated.

The goal is to whitelist the specific task-runner invocations that exist in
each repo today, instead of blanket-approving `mise run` / `mise tasks run`.
Task names that are not plain identifiers (see `TASK_NAME_RE`) are skipped
with a warning, because a name such as `*` would widen the pattern into a
blanket `mise run`.

Ownership of each generated path is "regenerate always, never destroy
without a backup": there is no ownership marker and no merge with
hand-edited content. Before writing or removing a generated path, anything
already there (a file or a symlink) is backed up via this repo's existing
`helpers.backup_file` convention. See `write_generated` for details.

Every generated path must stay inside the repository: a symlink anywhere
between the repository and the generated file makes this script refuse to
touch that file, so a repository cannot redirect the write into the owner's
global agent configuration (for example `.claude -> ~/.claude`).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "script"))
from helpers import backup_file, is_dry_run, set_dry_run, warn

# A task name becomes part of a permission pattern, where `*` and spaces are
# meaningful, so only plain identifiers are accepted.
TASK_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9:._-]*")


class UnsafeTargetError(Exception):
    """A generated path would be written through a symlink or outside the repo."""


def parse_tasks(mise_toml: Path) -> list[str]:
    """Return the safe task names declared in a .mise.toml file.

    Names that do not fully match `TASK_NAME_RE` are skipped with a warning.
    A `tasks` value that is not a table yields no tasks.
    """
    with open(mise_toml, "rb") as f:
        config = tomllib.load(f)
    tasks = config.get("tasks", {})
    if not isinstance(tasks, dict):
        warn(f"{mise_toml}: 'tasks' is not a table; generating no task rules")
        return []
    safe: list[str] = []
    for name in tasks:
        if TASK_NAME_RE.fullmatch(name):
            safe.append(name)
        else:
            warn(f"{mise_toml}: skipping task with unsafe name {name!r}")
    return safe


def dedupe(seq: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in seq:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def build_claude_settings(tasks: list[str], override: dict | None) -> dict:
    allow = [f"Bash(mise run {t})" for t in tasks] + [
        f"Bash(mise run {t} *)" for t in tasks
    ]
    deny: list[str] = []
    ask: list[str] = []
    if override:
        perms = override.get("permissions", {})
        allow += list(perms.get("allow", []))
        deny += list(perms.get("deny", []))
        ask += list(perms.get("ask", []))

    perms_out: dict[str, list[str]] = {}
    if allow:
        perms_out["allow"] = dedupe(allow)
    if deny:
        perms_out["deny"] = dedupe(deny)
    if ask:
        perms_out["ask"] = dedupe(ask)
    return {"permissions": perms_out}


def build_codex_rules(tasks: list[str]) -> str:
    """Return Codex prefix rules for the given mise task names: none.

    A Codex `allow` rule runs the command *outside* the sandbox without a
    prompt, and the sandboxed agent can edit the task body in .mise.toml, so
    an allow rule would turn an in-sandbox edit into unsandboxed execution.
    Codex has no "allow, but inside the sandbox" decision. With no rule,
    `mise run <task>` runs inside the workspace-write sandbox without a
    prompt (approval_policy = "on-request"), which is the intended
    behaviour. Returning nothing also makes `sync_repo` back up and remove
    any mise.rules an earlier version generated.
    """
    del tasks  # deliberately unused; see the docstring
    return ""


def build_opencode_config(tasks: list[str]) -> dict:
    """Return OpenCode bash permissions for the given mise task names.

    OpenCode has no sandbox and a task body is repository-controlled code,
    so each task is "ask" rather than "allow".
    """
    bash = {
        command: "ask"
        for task in tasks
        for command in (f"mise run {task}", f"mise run {task} *")
    }
    return {
        "$schema": "https://opencode.ai/config.json",
        "permission": {"bash": bash},
    }


DOTFILES_REPO = Path(__file__).resolve().parents[1]


def check_target(repo: Path, target: Path) -> None:
    """Raise `UnsafeTargetError` unless `target` is a plain path inside `repo`.

    `repo` must already be resolved. No existing directory between the
    repository and `target` may be a symlink (a symlinked `.claude`,
    `.codex`, `.codex/rules` or `.opencode` would redirect the write into
    the owner's global agent config), and the parent must resolve inside
    the repository. A symlink at `target` itself is allowed here:
    `write_generated` backs it up and replaces it with a plain file.
    """
    try:
        relative = target.relative_to(repo)
    except ValueError:
        raise UnsafeTargetError(f"{target} is not inside {repo}") from None
    if not relative.parts or ".." in relative.parts:
        raise UnsafeTargetError(f"{target} is not a file inside {repo}")
    current = repo
    for part in relative.parts[:-1]:
        current = current / part
        if current.is_symlink():
            raise UnsafeTargetError(f"{current} is a symlink")
        if current.exists() and not current.is_dir():
            raise UnsafeTargetError(f"{current} is not a directory")
    if target.parent.exists() and not target.parent.resolve().is_relative_to(repo):
        raise UnsafeTargetError(f"{target.parent} resolves outside {repo}")


def _write_atomically(repo: Path, target: Path, rendered: str) -> None:
    """Write `rendered` to `target` without following any symlink.

    Each directory below `repo` is opened (or created) relative to its
    parent with O_NOFOLLOW, so a symlink swapped in after `check_target`
    makes this fail rather than write elsewhere. The content goes to an
    exclusively created temporary file that is then renamed over `target`.
    """
    relative = target.relative_to(repo)
    dir_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(repo, dir_flags)
    try:
        for part in relative.parts[:-1]:
            try:
                os.mkdir(part, 0o755, dir_fd=fd)
            except FileExistsError:
                pass
            next_fd = os.open(part, dir_flags, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        name = relative.parts[-1]
        tmp_name = f".{name}.tmp-{os.getpid()}"
        tmp_fd = os.open(
            tmp_name,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o644,
            dir_fd=fd,
        )
        try:
            with os.fdopen(tmp_fd, "w") as f:
                f.write(rendered)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_name, name, src_dir_fd=fd, dst_dir_fd=fd)
        except BaseException:
            try:
                os.unlink(tmp_name, dir_fd=fd)
            except FileNotFoundError:
                pass
            raise
    finally:
        os.close(fd)


def write_generated(repo: Path, target: Path, rendered: str) -> None:
    """Write or remove one generated config file.

    This is "regenerate always, never destroy without a backup": there is no
    ownership marker and no attempt to merge unmanaged content. Instead,
    anything already at `target` — a hand-maintained file *or* a symlink —
    is backed up first, using this repo's existing backup convention
    (`helpers.backup_file`, which moves it under
    `~/.dotfiles-backup/<timestamp>/...`, preserving its relative location
    and never clobbering a previous run's backup).

    A symlink at `target` is always backed up and replaced with a plain
    file, even if the generated content happens to match what it currently
    resolves to — we never write through an existing symlink, since that
    could silently redirect the write outside this repo. A regular file is
    only backed up when its content actually differs from what would be
    generated.

    `target` must be inside the resolved `repo` with no symlinked directory
    in between (see `check_target`); otherwise this raises
    `UnsafeTargetError` before backing up, writing or removing anything.

    When there is nothing to generate, any existing file or symlink is
    backed up and then removed, rather than being deleted outright.

    Dry-run mode is read from `helpers.is_dry_run()` (set once, in `main`,
    via `helpers.set_dry_run`) rather than a separate parameter here, so
    there is a single source of truth: `backup_file` reports what it would
    back up and this function reports what it would write or remove,
    without touching the filesystem.
    """
    check_target(repo, target)
    dry_run = is_dry_run()
    is_symlink = target.is_symlink()
    exists = is_symlink or target.exists()

    if not rendered:
        if exists:
            backup_file(target)
            print(f"{'would remove' if dry_run else 'removed'}:   {target}")
        return

    if exists and not is_symlink:
        existing = target.read_text()
        if existing == rendered:
            print(f"unchanged: {target}")
            return

    if exists:
        backup_file(target)

    if dry_run:
        print(f"--- {target} ---")
        print(rendered, end="")
        return

    _write_atomically(repo, target, rendered)
    print(f"wrote:     {target}")


def sync_repo(repo: Path, claude_overrides_dir: Path) -> bool:
    repo = repo.resolve()
    # This repository maintains its native agent config by hand.
    if repo == DOTFILES_REPO:
        return False

    mise_toml = repo / ".mise.toml"
    override_file = claude_overrides_dir / f"{repo.name}.json"

    if not mise_toml.exists() and not override_file.exists():
        return False

    tasks = parse_tasks(mise_toml) if mise_toml.exists() else []
    override = json.loads(override_file.read_text()) if override_file.exists() else None

    claude_settings = build_claude_settings(tasks, override)
    claude_rendered = (
        json.dumps(claude_settings, indent=2) + "\n"
        if claude_settings["permissions"]
        else ""
    )
    opencode_rendered = (
        json.dumps(build_opencode_config(tasks), indent=2) + "\n" if tasks else ""
    )
    outputs = [
        (repo / ".claude" / "settings.json", claude_rendered),
        (repo / ".codex" / "rules" / "mise.rules", build_codex_rules(tasks)),
        (repo / ".opencode" / "opencode.json", opencode_rendered),
    ]
    for target, rendered in outputs:
        try:
            write_generated(repo, target, rendered)
        except UnsafeTargetError as exc:
            warn(f"refusing to touch {target}: {exc}")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--repos-dir",
        type=Path,
        default=Path.home() / "git" / "lsimons",
        help="Directory containing sibling repos (default: ~/git/lsimons)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print what would be written without changing any files",
    )
    parser.add_argument(
        "repos",
        nargs="*",
        type=Path,
        help=(
            "Specific repo paths to sync; default is every sibling with a "
            ".mise.toml or override"
        ),
    )
    args = parser.parse_args()
    set_dry_run(args.dry_run)

    claude_overrides_dir = Path(__file__).resolve().parent / "overrides" / "claude"

    if args.repos:
        candidates = [p.resolve() for p in args.repos]
    else:
        if not args.repos_dir.is_dir():
            print(f"No such directory: {args.repos_dir}", file=sys.stderr)
            return 1
        candidates = sorted(p for p in args.repos_dir.iterdir() if p.is_dir())

    touched = 0
    for repo in candidates:
        if sync_repo(repo, claude_overrides_dir):
            touched += 1

    if touched == 0:
        print("No repositories had a .mise.toml or matching override.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
