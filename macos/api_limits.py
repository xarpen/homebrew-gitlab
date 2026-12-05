"""Persistent, instance-local configuration for the commits/files API."""
import os
from pathlib import Path
import re
import stat
import tempfile

KEY = b'GITLAB_COMMITS_MAX_REQUEST_SIZE_BYTES'
MARKER = b'# homebrew-gitlab: managed commits API request size\n'
BLOCK = re.compile(rb'^' + re.escape(MARKER) + rb'ENV\["' + KEY + rb'"\] = "[0-9]+"\n', re.M)


def set_limit(root, mib):
    if not isinstance(mib, int) or not 1 <= mib <= 1024:
        raise ValueError('API request limit must be between 1 and 1024 MiB')
    root = Path(root)
    path = root / 'app/config/puma.rb'
    for directory in (root / 'app', path.parent):
        info = directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
            raise ValueError('Unexpected instance configuration directory: ' + str(directory))
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
        raise ValueError('Expected an owned, regular Puma configuration file')
    original = path.read_bytes()
    block = MARKER + b'ENV["' + KEY + b'"] = "' + str(mib * 1024 * 1024).encode('ascii') + b'"\n'
    matches = list(BLOCK.finditer(original))
    remainder = BLOCK.sub(b'', original)
    if len(matches) > 1 or KEY in remainder or MARKER in remainder:
        raise ValueError('Unmanaged or ambiguous API limit in Puma configuration; review it manually')
    if matches:
        updated = BLOCK.sub(lambda _: block, original)
    else:
        # Preserve shebang and Ruby magic comments; set ENV before app boot.
        lines = original.splitlines(keepends=True)
        index = 0
        while index < len(lines) and (not lines[index].strip() or lines[index].lstrip().startswith(b'#')):
            index += 1
        prefix = b''.join(lines[:index])
        if prefix and not prefix.endswith(b'\n'):
            prefix += b'\n'
        updated = prefix + block + b''.join(lines[index:])
    if updated == original:
        return False
    # Write beside the original and atomically replace it only when complete.
    fd, name = tempfile.mkstemp(prefix='.puma-api-limit-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as output:
            os.fchmod(output.fileno(), stat.S_IMODE(info.st_mode))
            output.write(updated)
            output.flush()
            os.fsync(output.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)
    return True
