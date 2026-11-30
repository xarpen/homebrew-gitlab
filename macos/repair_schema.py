#!/usr/bin/env python3
"""Recover only a fresh GitLab schema import that failed with lock-table exhaustion."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile

from native_source import load_lock
from repair_postgres import require_private
from repair_shell import digest, replace_file

OLD = "                         \"-p\", DB_PORT, \"-c\", \"unix_socket_permissions=0700\"],"
FIXED = "                         \"-p\", DB_PORT, \"-c\", \"unix_socket_permissions=0700\",\n                         \"-c\", \"max_locks_per_transaction=512\"],"
STATE = ('.init-attempted', '.pg-cluster-created', '.setup-attempted',
         'initial-root-password', 'logs/init.log', 'data/postgres')


def verify_failed_log(text):
    commands = [line for line in text.splitlines() if line.startswith('+ ')]
    if not commands or commands[-1] != '+ bundle exec rake gitlab:setup':
        raise ValueError('Last initialization command was not gitlab:setup')
    output = text.rsplit('+ bundle exec rake gitlab:setup', 1)[1]
    if not (re.search(r'structure\.sql:\d+: ERROR:\s+out of shared memory', output)
            and 'max_locks_per_transaction' in output and '--single-transaction' in output
            and 'Tasks: TOP => db:reset => db:setup => db:schema:load' in output):
        raise ValueError('Expected the specific failed single-transaction SQL schema import')


def patched_code(current):
    if current.count(OLD) == 1 and current.count(FIXED) == 0:
        original, corrected = current, current.replace(OLD, FIXED, 1)
    elif current.count(OLD) == 0 and current.count(FIXED) == 1:
        original, corrected = current.replace(FIXED, OLD, 1), current
    else:
        raise ValueError('Unexpected PostgreSQL service command; no changes made')
    compile(corrected, 'gitlab-native', 'exec')
    return original.encode(), corrected.encode()


def archive_attempt(root):
    # Rename on the same filesystem. Never delete the failed cluster or password.
    backup = Path(tempfile.mkdtemp(prefix='failed-schema-', dir=root))
    moved = []
    try:
        # Move the database last: interruption earlier cannot expose a partial
        # reset to init(), which also checks whether data/postgres exists.
        for name in STATE:
            target = backup / name
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            (root / name).rename(target)
            moved.append(name)
    except BaseException:
        for name in reversed(moved):
            (backup / name).rename(root / name)
        raise
    return backup


def repair(root):
    if platform.system() != 'Darwin' or os.getuid() == 0:
        raise ValueError('Run as the normal user on macOS, never sudo')
    root = Path(root).expanduser().absolute()
    if root.resolve() != root:
        raise ValueError('Instance path contains a symlink')
    require_private(root, directory=True)
    require_private(root / '.lock')
    with (root / '.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for name in ('.initialized', '.assets', 'data/postgres/postmaster.pid'):
            path = root / name
            if path.exists() or path.is_symlink():
                raise ValueError('Refusing recovery after initialization or while PostgreSQL is active: ' + name)
        for name in ('data', 'data/postgres', 'logs', 'installer', 'installer/macos', 'app'):
            require_private(root / name, directory=True)
        for name in (*STATE[:-1], 'instance.json', 'data/postgres/PG_VERSION',
                     '.built-workhorse', '.built-shell', '.built-gitaly', '.built-gems', '.built-yarn'):
            require_private(root / name)
        pg = root / 'data/postgres'
        if (pg / 'PG_VERSION').read_text().strip() != '17':
            raise ValueError('Expected the private PostgreSQL 17 cluster')
        if any((pg / 'pg_tblspc').iterdir()):
            raise ValueError('External PostgreSQL tablespaces are not supported by this recovery')
        domain = 'gui/' + str(os.getuid())
        subprocess.run(['/bin/launchctl', 'print', domain], check=True, stdout=subprocess.DEVNULL)
        label = 'org.gitlab.native.' + hashlib.sha256(str(root).encode()).hexdigest()[:16]
        for service in ('postgres', 'redis', 'gitaly', 'puma', 'sidekiq', 'workhorse'):
            proc = subprocess.run(['/bin/launchctl', 'print', domain + '/' + label + '.' + service],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if proc.returncode == 0:
                raise ValueError('Stop the instance first: ' + service)
        brew = shutil.which('brew')
        if not brew:
            raise ValueError('Homebrew must be on PATH')
        prefix = Path(subprocess.check_output([brew, '--prefix', 'postgresql@17'], text=True).strip())
        env = dict(os.environ, LC_ALL='C', LANG='C')
        proc = subprocess.run([str(prefix / 'bin/pg_ctl'), '-D', str(pg), 'status'],
                              env=env, capture_output=True, text=True)
        if proc.returncode != 3:
            raise ValueError('Cannot confirm PostgreSQL is stopped')
        control = subprocess.check_output([str(prefix / 'bin/pg_controldata'), str(pg)],
                                          env=env, text=True)
        if not re.search(r'(?m)^Database cluster state:\s+shut down\s*$', control):
            raise ValueError('PostgreSQL cluster was not cleanly shut down')
        verify_failed_log((root / 'logs/init.log').read_text())
        installer = root / 'installer'
        script = installer / 'macos/gitlab-native'
        if script.is_symlink() or not script.is_file() or script.stat().st_uid != os.getuid():
            raise ValueError('Unexpected retained installer executable')
        meta = root / 'instance.json'
        info = json.loads(meta.read_text())
        pin = load_lock(installer)
        if (info.get('uid') != os.getuid() or info.get('root') != str(root)
                or info.get('upstream_commit') != pin['commit']
                or info.get('version') != pin['version']
                or (root / 'app/REVISION').read_text().strip() != pin['commit']):
            raise ValueError('Instance owner/path or upstream mismatch')
        original, corrected = patched_code(script.read_text())
        old_digest, new_digest = digest(installer, original), digest(installer, corrected)
        if info.get('revision') not in (old_digest, new_digest):
            raise ValueError('Unrelated installer changes detected; no repair performed')
        replace_file(script, corrected)
        info['revision'] = new_digest
        replace_file(meta, (json.dumps(info, indent=2) + '\n').encode())
        backup = archive_attempt(root)
        print('PostgreSQL max_locks_per_transaction=512.')
        print('Previous cluster, init log and password preserved in: ' + str(backup))
        print('All source and build artifacts retained. Resume with the retained installer.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('instance')
    try:
        repair(parser.parse_args().instance)
    except (OSError, ValueError, subprocess.SubprocessError, SyntaxError) as error:
        parser.exit(1, 'ERROR: ' + str(error) + '\n')
