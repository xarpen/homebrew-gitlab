#!/usr/bin/env python3
"""Repair only the known lipo argument-order bug in an uninitialized instance."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile

from native_source import runtime_files

OLD = "self.command([\"lipo\", \"-verify_arch\", \"x86_64\", binary], \"binaries\")"
FIXED = "self.command([\"lipo\", binary, \"-verify_arch\", \"x86_64\"], \"binaries\")"
DAMAGED = 'self.command(["lipo", binary], "binaries")'


def digest(root, replacement):
    h = hashlib.sha256()
    for relative in runtime_files(root):
        name = relative.as_posix().encode()
        data = replacement if relative.as_posix() == 'macos/gitlab-native' else (root / relative).read_bytes()
        h.update(len(name).to_bytes(8, 'big') + name)
        h.update(len(data).to_bytes(8, 'big') + data)
    return h.hexdigest()


def replace_file(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        tmp = Path(handle.name)
        try:
            os.fchmod(handle.fileno(), stat.S_IMODE(path.stat().st_mode))
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
            os.replace(tmp, path)
        finally:
            if tmp.exists():
                tmp.unlink()


def repair(root):
    root = Path(root).expanduser().absolute()
    if root.resolve() != root or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
        raise ValueError('Expected an owned private instance directory')
    if os.getuid() == 0:
        raise ValueError('Never use sudo')
    with (root / '.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if any((root / name).exists() for name in ('.init-attempted', '.initialized', 'data/postgres')):
            raise ValueError('Repair is restricted to instances before database initialization')
        meta = root / 'instance.json'
        installer = root / 'installer'
        script = installer / 'macos/gitlab-native'
        if meta.is_symlink() or script.is_symlink() or installer.is_symlink():
            raise ValueError('Unexpected symlink')
        info = json.loads(meta.read_text())
        if info.get('uid') != os.getuid() or info.get('root') != str(root):
            raise ValueError('Instance owner/path mismatch')
        pin = json.loads((installer / 'macos/upstream.json').read_text())
        if info.get('upstream_commit') != pin.get('commit') or (root / 'app/REVISION').read_text().strip() != pin.get('commit'):
            raise ValueError('Upstream pin mismatch')
        current = script.read_text()
        matches = [v for v in (OLD, DAMAGED, FIXED) if current.count(v) == 1]
        if len(matches) != 1:
            raise ValueError('Unexpected installer code')
        original = current.replace(matches[0], OLD, 1).encode()
        corrected = current.replace(matches[0], FIXED, 1).encode()
        old_digest = digest(installer, original)
        new_digest = digest(installer, corrected)
        if info.get('revision') not in (old_digest, new_digest):
            raise ValueError('Other installer changes detected; refusing to change fingerprint')
        replace_file(script, corrected)
        info['revision'] = new_digest
        replace_file(meta, (json.dumps(info, indent=2) + '\n').encode())
        print('Repaired lipo check; source and build data retained.')
        print('Resume using: ' + str(script) + ' --instance ' + str(root) + ' resume')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('instance')
    try:
        repair(parser.parse_args().instance)
    except (OSError, ValueError) as error:
        parser.exit(1, 'ERROR: ' + str(error) + '\n')
