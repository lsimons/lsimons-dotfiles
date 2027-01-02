#!/usr/bin/env python3
"""Validation checks for lsimons-dotfiles.

Safe to run — does not modify anything. Used by CI and for local
verification before pushing.

Checks, in order:

  1. Compile every Python file in memory (without creating ``__pycache__``)
  2. Ruff linting for every Python file
  3. ShellCheck over every ``.sh`` and ``.bash`` file
  4. Shell layout: no shell file in a topic root other than the names
     zshrc/bashrc source (``path``, ``rc``, ``completion``)
  5. actionlint over the GitHub Actions workflows
  6. JSON validity and machine configuration validation (fixture and private overlay)
  7. Standard-library unit tests
  8. Installer dry-run: ``python3 script/install.py --dry-run``
     (exercises every topic installer with dry-run propagated)

Every external tool used here is exact-pinned in ``.mise.toml``, so
``mise run check`` provisions all of them. Running this script bare,
without those tools on PATH, fails loudly rather than skipping silently.

Exits non-zero if any check fails.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_DIR = REPO_ROOT / 'script'
# Same location as helpers.PRIVATE_ROOT; check.py stays import-free of helpers.
PRIVATE_ROOT = Path(
    os.environ.get('DOTFILES_PRIVATE_ROOT') or REPO_ROOT.parent / 'lsimons-dotfiles-private'
)
# A neutral stand-in for the private overlay, holding only machine
# profiles. The install dry run uses it (CI has no overlay, and a dry run
# should not depend on the real one), and check_machine_configs() validates
# it so it cannot drift from the schema. Nothing outside check.py and the
# tests reads it: the installer only uses it when DOTFILES_PRIVATE_ROOT
# points here.
FIXTURE_PRIVATE_ROOT = REPO_ROOT / 'tests' / 'fixtures' / 'private-overlay'
FIXTURE_HOSTNAME = 'ci'


# Directories to skip when walking the repo for Python / JSON files.
SKIP_DIRS = {'.git', '.system', 'node_modules', '__pycache__', '.venv', 'venv'}


def _walk_files(suffix: str) -> list[Path]:
    results: list[Path] = []
    for path in REPO_ROOT.rglob(f'*{suffix}'):
        if any(part in SKIP_DIRS for part in path.relative_to(REPO_ROOT).parts):
            continue
        results.append(path)
    return sorted(results)


def check_py_compile() -> bool:
    """Compile every Python source file without writing bytecode caches."""
    targets = _walk_files('.py')

    print(f'[check] py_compile: {len(targets)} files')
    failed: list[str] = []
    for target in targets:
        try:
            source = target.read_bytes()
            compile(source, str(target), 'exec')
        except (OSError, SyntaxError) as exc:
            failed.append(f'{target.relative_to(REPO_ROOT)}: {exc}')

    if failed:
        print('[FAIL] py_compile errors:')
        for entry in failed:
            print(f'  - {entry}')
        return False
    print('[ok]   py_compile')
    return True


def check_ruff() -> bool:
    """Run ruff on every Python source file."""
    targets = _walk_files('.py')
    print(f'[check] ruff: {len(targets)} files')

    cmd = ['ruff', 'check', *[str(t) for t in targets]]
    try:
        subprocess.run(cmd, check=True)
    except FileNotFoundError:
        print('[FAIL] ruff not on PATH; run checks with `mise run check`')
        return False
    except subprocess.CalledProcessError:
        print('[FAIL] ruff reported issues')
        return False
    print('[ok]   ruff')
    return True


def check_shellcheck() -> bool:
    """Run ShellCheck over the topic shell configuration.

    Scoped to ``.sh``, ``.bash`` and ``*.sh.symlink`` deliberately:

    * ``.zsh`` files are excluded because ShellCheck has no zsh dialect
      and cannot check them at all.
    * Most of ``*.symlink`` is excluded because **it is not shell**:
      those files are JSON, TOML and ghostty config, and pointing a
      shell linter at them produces parse errors rather than findings.
      The ``.sh.symlink`` naming convention marks the ones that *are*
      shell, and those are checked.
    * The two shell entry points ``bash/bashrc.symlink`` and
      ``bash/bash_profile.symlink`` are the remaining exception. They
      source their topic files through a computed path, which is
      SC1090/SC1091 by construction — real, but not fixable, so gating
      on them would only teach us to ignore the check.

    ``.sh`` files are sourced by both bash and zsh, so they are checked
    as bash: of the two real target shells it is the stricter one that
    ShellCheck can actually model. POSIX ``-s sh`` would be wrong here —
    it rejects ``local``, which both target shells support.
    """
    targets = sorted(
        _walk_files('.sh') + _walk_files('.bash') + _walk_files('.sh.symlink')
    )
    print(f'[check] shellcheck: {len(targets)} files')
    if not targets:
        print('[ok]   shellcheck (no shell files)')
        return True

    cmd = ['shellcheck', '--shell=bash', *[str(t) for t in targets]]
    try:
        subprocess.run(cmd, check=True, cwd=REPO_ROOT)
    except FileNotFoundError:
        print('[FAIL] shellcheck not on PATH; run checks with `mise run check`')
        return False
    except subprocess.CalledProcessError:
        print('[FAIL] shellcheck reported issues')
        return False
    print('[ok]   shellcheck')
    return True


# The only shell files zshrc/bashrc source from a topic root, by phase.
SOURCED_SHELL_FILES = {
    f'{phase}.{ext}' for phase in ('path', 'rc', 'completion') for ext in ('sh', 'zsh', 'bash')
}


def stray_shell_files(root: Path) -> list[str]:
    """Return shell files in a topic root that zshrc/bashrc will not source.

    Such a file is either a misnamed config file, which silently stops
    loading, or a script that belongs in a subdirectory such as ``bin/``.
    Under the old loader, which sourced every ``<topic>/*.sh``, the second
    kind replaced each new shell when it ended in ``exec``.
    """
    stray: list[str] = []
    for ext in ('sh', 'zsh', 'bash'):
        for path in root.glob(f'*/*.{ext}'):
            topic = path.parent.name
            if topic.startswith('.') or topic in SKIP_DIRS:
                continue
            if path.name not in SOURCED_SHELL_FILES:
                stray.append(str(path.relative_to(root)))
    return sorted(stray)


def check_shell_layout() -> bool:
    """Fail on shell files in a topic root that the shells will not source."""
    stray = stray_shell_files(REPO_ROOT)
    print('[check] shell layout: topic roots hold only path/rc/completion shell files')
    if stray:
        print('[FAIL] shell files the shells will not source:')
        for entry in stray:
            print(f'  - {entry}: rename to rc.*, or move a script into a subdirectory (bin/)')
        return False
    print('[ok]   shell layout')
    return True


def check_actionlint() -> bool:
    """Lint the GitHub Actions workflows with actionlint.

    actionlint delegates ``run:`` block linting to ShellCheck and
    **silently skips it, still exiting 0, when ShellCheck is not on
    PATH**. Verified in both directions: a ``run:`` block with an
    unquoted expansion reports SC2086 with shellcheck present, and
    nothing at all under ``actionlint -shellcheck=``.

    Relying on ``CHECKS`` order to guarantee shellcheck is present is not
    enough — ``--only actionlint`` and ``--skip shellcheck`` both bypass
    it. So this check resolves shellcheck itself and refuses to report a
    pass it cannot back up.
    """
    workflows = REPO_ROOT / '.github' / 'workflows'
    if not workflows.is_dir():
        print('[ok]   actionlint (no workflows)')
        return True
    print('[check] actionlint: .github/workflows')

    shellcheck = shutil.which('shellcheck')
    if shellcheck is None:
        print(
            '[FAIL] shellcheck not on PATH; actionlint would skip every `run:` '
            'block and still exit 0. Run checks with `mise run check`.'
        )
        return False

    try:
        # Passed explicitly rather than left to PATH lookup, so the
        # binary checked above is provably the one actionlint uses.
        subprocess.run(
            ['actionlint', f'-shellcheck={shellcheck}'], check=True, cwd=REPO_ROOT
        )
    except FileNotFoundError:
        print('[FAIL] actionlint not on PATH; run checks with `mise run check`')
        return False
    except subprocess.CalledProcessError:
        print('[FAIL] actionlint reported issues')
        return False
    print('[ok]   actionlint')
    return True


def _machine_error(errors, source, path, message):
    errors.append(f'{source}:{path}: {message}')


def _check_sbx_secrets(errors, source, secrets):
    """claude.sbxSecrets: service name to op:// reference, never a value.

    github: "gh" and gitlab: "glab" use the host's own login instead.
    """
    path = '$.claude.sbxSecrets'
    if not isinstance(secrets, dict):
        _machine_error(errors, source, path, 'must be an object')
        return
    for service, value in secrets.items():
        ref = value.get('ref') if isinstance(value, dict) else value
        extra = set(value) - {'ref', 'account'} if isinstance(value, dict) else set()
        account = value.get('account', '') if isinstance(value, dict) else ''
        if service == 'gitlab':
            if value != 'glab':
                _machine_error(errors, source, f'{path}.{service}', 'must be "glab"')
        elif service not in ('github', 'openai'):
            _machine_error(errors, source, f'{path}.{service}', 'unknown key')
        elif service == 'github' and value == 'gh':
            continue
        elif extra or not isinstance(account, str):
            _machine_error(errors, source, f'{path}.{service}', 'takes only ref and account')
        elif not isinstance(ref, str) or not ref.startswith('op://'):
            _machine_error(errors, source, f'{path}.{service}', 'must be an op:// reference')


def validate_machine_data(data, source, *, require_git=False) -> list[str]:
    """Validate one machine override and return human-readable errors."""
    errors: list[str] = []
    if not isinstance(data, dict):
        return [f'{source}: root must be an object']

    def object_at(value, path, allowed):
        if not isinstance(value, dict):
            _machine_error(errors, source, path, 'must be an object')
            return False
        for key in value.keys() - allowed:
            _machine_error(errors, source, f'{path}.{key}', 'unknown key')
        return True

    object_at(
        data,
        '$',
        {
            'topics', 'git', 'ssh', 'claude', 'opencode', 'docker', 'providers', 'remoteAccess',
            'power',
        },
    )
    if require_git and 'git' not in data:
        _machine_error(errors, source, '$.git', 'required key missing')

    if 'topics' in data:
        topics = data['topics']
        if not isinstance(topics, list):
            _machine_error(errors, source, '$.topics', 'must be an array')
        else:
            seen = set()
            for index, topic in enumerate(topics):
                path = f'$.topics[{index}]'
                if not isinstance(topic, str):
                    _machine_error(errors, source, path, 'must be a string')
                elif not (REPO_ROOT / topic / 'install.py').is_file():
                    _machine_error(
                        errors, source, path, f'{topic!r} is not a topic with an install.py'
                    )
                elif topic in seen:
                    _machine_error(errors, source, path, f'duplicate topic {topic!r}')
                else:
                    seen.add(topic)

    if 'git' in data and object_at(data['git'], '$.git', {'user', 'sign', 'gitlabHosts'}):
        git = data['git']
        if 'sign' in git and type(git['sign']) is not bool:
            _machine_error(errors, source, '$.git.sign', 'must be a boolean')
        if 'gitlabHosts' in git:
            hosts = git['gitlabHosts']
            if not isinstance(hosts, list):
                _machine_error(errors, source, '$.git.gitlabHosts', 'must be a list')
            else:
                for index, host in enumerate(hosts):
                    path = f'$.git.gitlabHosts[{index}]'
                    if not isinstance(host, str) or not host:
                        _machine_error(errors, source, path, 'must be a non-empty string')
                    elif '/' in host or '://' in host:
                        _machine_error(
                            errors, source, path, 'must be a bare hostname, not a URL'
                        )
        if require_git and 'user' not in git:
            _machine_error(errors, source, '$.git.user', 'required key missing')
        if 'user' in git and object_at(
            git['user'], '$.git.user', {'name', 'email', 'signingkey'}
        ):
            user = git['user']
            if require_git:
                for key in ('name', 'email', 'signingkey'):
                    if key not in user:
                        _machine_error(
                            errors, source, f'$.git.user.{key}', 'required key missing'
                        )
            for key in ('name', 'email'):
                if key in user and not isinstance(user[key], str):
                    _machine_error(errors, source, f'$.git.user.{key}', 'must be a string')
            if 'signingkey' in user and not isinstance(user['signingkey'], (str, type(None))):
                _machine_error(
                    errors, source, '$.git.user.signingkey', 'must be a string or null'
                )

    if 'claude' in data and object_at(
        data['claude'], '$.claude', {'removeDenyRules', 'docker', 'dockerByDefault', 'sbx', 'sbxSecrets'}
    ):
        for key in ('removeDenyRules', 'docker', 'dockerByDefault', 'sbx'):
            if key in data['claude'] and type(data['claude'][key]) is not bool:
                _machine_error(errors, source, f'$.claude.{key}', 'must be a boolean')
        if 'sbxSecrets' in data['claude']:
            _check_sbx_secrets(errors, source, data['claude']['sbxSecrets'])
        if data['claude'].get('dockerByDefault') is True and data['claude'].get('docker') is not True:
            _machine_error(
                errors, source, '$.claude.dockerByDefault', 'requires $.claude.docker to be true'
            )

    if 'opencode' in data and object_at(data['opencode'], '$.opencode', {'sbx'}):
        sbx = data['opencode'].get('sbx', False)
        if type(sbx) is not bool:
            _machine_error(errors, source, '$.opencode.sbx', 'must be a boolean')

    if 'docker' in data and object_at(
        data['docker'], '$.docker', {'vmMemoryGB', 'vmCPUs', 'kubernetes'}
    ):
        for key in ('vmMemoryGB', 'vmCPUs'):
            value = data['docker'].get(key)
            if key in data['docker'] and (type(value) is not int or value <= 0):
                _machine_error(errors, source, f'$.docker.{key}', 'must be a positive integer')
        if 'kubernetes' in data['docker'] and type(data['docker']['kubernetes']) is not bool:
            _machine_error(errors, source, '$.docker.kubernetes', 'must be a boolean')

    if (
        'power' in data
        and object_at(data['power'], '$.power', {'sleep'})
        and 'sleep' in data['power']
        and type(data['power']['sleep']) is not bool
    ):
        _machine_error(errors, source, '$.power.sleep', 'must be a boolean')

    if 'ssh' in data and object_at(data['ssh'], '$.ssh', {'aiKey', 'keys'}):
        ssh = data['ssh']
        if 'aiKey' in ssh and not isinstance(ssh['aiKey'], str):
            _machine_error(errors, source, '$.ssh.aiKey', 'must be a string')
        if 'keys' in ssh:
            if not isinstance(ssh['keys'], list):
                _machine_error(errors, source, '$.ssh.keys', 'must be an array')
            else:
                key_fields = {
                    'name': str,
                    'fingerprint': str,
                    'public_key': str,
                    'op_vault': str,
                    'op_account': str,
                    'auth': bool,
                    'sign': bool,
                }
                for index, key_data in enumerate(ssh['keys']):
                    path = f'$.ssh.keys[{index}]'
                    if not object_at(key_data, path, set(key_fields)):
                        continue
                    for key, expected_type in key_fields.items():
                        if key not in key_data:
                            _machine_error(errors, source, f'{path}.{key}', 'required key missing')
                        elif type(key_data[key]) is not expected_type:
                            _machine_error(
                                errors,
                                source,
                                f'{path}.{key}',
                                f'must be a {expected_type.__name__}',
                            )

    if 'providers' in data and object_at(
        data['providers'], '$.providers', {'litellm'}
    ):
        providers = data['providers']
        credential_fields = {'op_account': str, 'op_ref': str}
        for provider in providers:
            path = f'$.providers.{provider}'
            entry = providers[provider]
            if not object_at(entry, path, set(credential_fields)):
                continue
            for key, expected_type in credential_fields.items():
                if key not in entry:
                    _machine_error(errors, source, f'{path}.{key}', 'required key missing')
                elif type(entry[key]) is not expected_type:
                    _machine_error(
                        errors, source, f'{path}.{key}', f'must be a {expected_type.__name__}'
                    )
    if 'remoteAccess' in data and object_at(
        data['remoteAccess'],
        '$.remoteAccess',
        {'allowFrom', 'rex', 'sshd'},
    ):
        remote = data['remoteAccess']
        for key, expected_type in (
            ('allowFrom', str),
            ('rex', bool),
            ('sshd', bool),
        ):
            if key in remote and type(remote[key]) is not expected_type:
                _machine_error(
                    errors,
                    source,
                    f'$.remoteAccess.{key}',
                    f'must be a {expected_type.__name__}',
                )
    return errors


def _deep_merge(base, override):
    result = base.copy()
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def _machine_label(path: Path) -> str:
    """Name a machine file relative to the repository it lives in."""
    if path.is_relative_to(PRIVATE_ROOT):
        return f'private:{path.relative_to(PRIVATE_ROOT)}'
    if path.is_relative_to(REPO_ROOT):
        return str(path.relative_to(REPO_ROOT))
    return str(path)


def validate_machines_dir(machines_dir: Path) -> list[str]:
    """Validate one machines/ directory: every profile merged over default.json.

    Mirrors helpers.get_machine_config(), which merges
    machines/<hostname>.json over machines/default.json.
    """
    default_path = machines_dir / 'default.json'
    try:
        default = json.loads(default_path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        return [f'{_machine_label(default_path)}: {exc}']

    errors = validate_machine_data(default, _machine_label(default_path), require_git=True)
    for path in sorted(machines_dir.glob('*.json')):
        label = _machine_label(path)
        if path == default_path:
            data = default
        else:
            try:
                data = json.loads(path.read_text())
            except (OSError, json.JSONDecodeError) as exc:
                # The general JSON check only walks this repository.
                errors.append(f'{label}: {exc}')
                continue
            errors.extend(validate_machine_data(data, label))

        merged = _deep_merge(default, data)
        merged_git = merged.get('git')
        merged_git = merged_git if isinstance(merged_git, dict) else {}
        merged_user = merged_git.get('user')
        merged_user = merged_user if isinstance(merged_user, dict) else {}
        merged_ssh = merged.get('ssh')
        merged_ssh = merged_ssh if isinstance(merged_ssh, dict) else {}
        merged_keys = merged_ssh.get('keys')
        merged_keys = merged_keys if isinstance(merged_keys, list) else []
        keys_by_name = {}
        for key in merged_keys:
            if not isinstance(key, dict) or not isinstance(key.get('name'), str):
                continue
            key_name = key['name']
            if key_name in keys_by_name:
                _machine_error(
                    errors,
                    label,
                    '$.ssh.keys',
                    f'duplicate SSH key name {key_name!r}',
                )
            else:
                keys_by_name[key_name] = key
        references = {
            '$.git.user.signingkey': merged_user.get('signingkey'),
            '$.ssh.aiKey': merged_ssh.get('aiKey'),
        }
        for ref_path, key_name in references.items():
            if not isinstance(key_name, str):
                continue
            if key_name not in keys_by_name:
                _machine_error(
                    errors,
                    label,
                    ref_path,
                    f'references unknown SSH key {key_name!r}',
                )
            elif keys_by_name[key_name].get('sign') is not True:
                _machine_error(
                    errors,
                    label,
                    ref_path,
                    f'references SSH key {key_name!r} that is not enabled for signing',
                )
    return errors


def check_machine_configs() -> list[str]:
    """Validate machine profiles: the CI fixture, and the private overlay's.

    Machine profiles live only in the private overlay (PRIVATE_ROOT/machines),
    so a machines/ directory in this repository is an error: the installer
    ignores it, and its presence means a profile was put in the wrong place.
    """
    errors: list[str] = []
    if (REPO_ROOT / 'machines').exists():
        errors.append(
            'machines/: machine profiles live only in the private overlay '
            f'({PRIVATE_ROOT / "machines"}); move them there'
        )

    errors.extend(validate_machines_dir(FIXTURE_PRIVATE_ROOT / 'machines'))
    private_machines = PRIVATE_ROOT / 'machines'
    if private_machines.resolve() == (FIXTURE_PRIVATE_ROOT / 'machines').resolve():
        pass  # DOTFILES_PRIVATE_ROOT points at the fixture; validated above.
    elif private_machines.is_dir():
        errors.extend(validate_machines_dir(private_machines))
    else:
        print(f'[info] no private overlay machines at {private_machines}; validated the fixture only')
    return errors


def check_json() -> bool:
    """Validate every JSON file and all machine configuration semantics."""
    targets = _walk_files('.json')
    print(f'[check] json: {len(targets)} files')
    failed: list[str] = []
    for target in targets:
        try:
            with open(target, encoding='utf-8') as f:
                json.load(f)
        except json.JSONDecodeError as exc:
            failed.append(f'{target.relative_to(REPO_ROOT)}: {exc}')
        except OSError as exc:
            failed.append(f'{target.relative_to(REPO_ROOT)}: {exc}')

    failed.extend(check_machine_configs())

    if failed:
        print('[FAIL] JSON parse errors:')
        for entry in failed:
            print(f'  - {entry}')
        return False
    print('[ok]   json')
    return True


def check_tests() -> bool:
    """Run the repository's standard-library unittest suite."""
    print('[check] tests: unittest discover')
    try:
        subprocess.run(
            [sys.executable, '-B', '-m', 'unittest', 'discover', '-s', 'tests'],
            check=True,
            cwd=REPO_ROOT,
        )
    except subprocess.CalledProcessError:
        print('[FAIL] unit tests failed')
        return False
    print('[ok]   tests')
    return True


def check_install_dry_run() -> bool:
    """Run `script/install.py --dry-run` to exercise every topic installer."""
    install_py = SCRIPT_DIR / 'install.py'
    print('[check] install.py --dry-run')
    with tempfile.TemporaryDirectory() as temp_dir:
        home = Path(temp_dir) / 'home'
        env = os.environ.copy()
        env.update(
            {
                'HOME': str(home),
                'XDG_CONFIG_HOME': str(home / '.config'),
                'XDG_DATA_HOME': str(home / '.local/share'),
                'XDG_CACHE_HOME': str(home / '.cache'),
                'XDG_STATE_HOME': str(home / '.local/state'),
                # Machine profiles live only in the private overlay,
                # which CI does not have, and installers fail fast on an
                # unenrolled hostname (see get_machine_config()). Use the
                # fixture overlay and its enrolled hostname, so the dry
                # run behaves the same here and in CI.
                'DOTFILES_PRIVATE_ROOT': str(FIXTURE_PRIVATE_ROOT),
                'DOTFILES_MACHINE_HOSTNAME': FIXTURE_HOSTNAME,
            }
        )
        try:
            subprocess.run(
                [sys.executable, str(install_py), '--dry-run'],
                check=True,
                cwd=REPO_ROOT,
                env=env,
            )
        except subprocess.CalledProcessError:
            print('[FAIL] install.py --dry-run returned non-zero')
            return False
        if home.exists():
            print('[FAIL] install.py --dry-run modified its temporary home')
            return False
    print('[ok]   install.py --dry-run')
    return True


CHECKS = {
    'py_compile': check_py_compile,
    'ruff': check_ruff,
    'shellcheck': check_shellcheck,
    'shell-layout': check_shell_layout,
    'actionlint': check_actionlint,
    'json': check_json,
    'tests': check_tests,
    'install': check_install_dry_run,
}


def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        '--only',
        choices=list(CHECKS),
        action='append',
        help='Run only the selected check(s). Repeatable.',
    )
    parser.add_argument(
        '--skip',
        choices=list(CHECKS),
        action='append',
        default=[],
        help='Skip the selected check(s). Repeatable.',
    )
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    names = args.only if args.only else list(CHECKS)
    names = [n for n in names if n not in args.skip]

    print(f'[check] repo: {REPO_ROOT}')
    print(f'[check] running: {", ".join(names)}')
    print()

    failures: list[str] = []
    for name in names:
        if not CHECKS[name]():
            failures.append(name)
        print()

    if failures:
        print(f'[FAIL] checks failed: {", ".join(failures)}')
        return 1
    print('[ok]   all checks passed')
    return 0


if __name__ == '__main__':
    sys.exit(main())
