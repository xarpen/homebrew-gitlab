"""Persistent, instance-local configuration for the commits/files API."""
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile

from native_source import git_environment, load_lock

KEY = b'GITLAB_COMMITS_MAX_REQUEST_SIZE_BYTES'
MARKER = b'# homebrew-gitlab: managed commits API request size\n'
RATE_MARKER = b'# homebrew-gitlab: managed large-file API rates\n'
RATE_KEYS = (
    b'GITLAB_LARGE_BLOB_THRESHOLD_BYTES',
    b'GITLAB_LARGE_BLOB_REQUESTS_PER_MINUTE',
    b'GITLAB_LARGE_COMMIT_THRESHOLD_BYTES',
    b'GITLAB_LARGE_COMMIT_REQUESTS_PER_30_SECONDS',
)
MIB = 1024 * 1024
MAX_REQUEST_MIB = 1536
PROFILES = {
    'default': (10 * MIB, 5, 20 * MIB, 3),
    'ai': (1000 * MIB, 300, 1000 * MIB, 60),
}
PATCH_NAME = '001-configurable-large-file-api-rates.patch'
PATCH_TARGETS = (
    'lib/api/helpers/blob_helpers.rb',
    'app/uploaders/repositories/commits_uploader.rb',
    'lib/gitlab/application_rate_limiter/labkit_adapter/supported_rate_limits.rb',
)


def set_limit(root, mib):
    if not isinstance(mib, int) or not 1 <= mib <= MAX_REQUEST_MIB:
        raise ValueError(f'API request limit must be between 1 and {MAX_REQUEST_MIB} MiB')
    return _set_values(root, MARKER, {KEY: mib * MIB})


def set_rate_profile(root, profile):
    if profile not in PROFILES:
        raise ValueError('Unknown API rate profile')
    return _set_values(root, RATE_MARKER, dict(zip(RATE_KEYS, PROFILES[profile])))


def _set_values(root, marker, values):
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
    block = marker + b''.join(
        b'ENV["' + key + b'"] = "' + str(value).encode('ascii') + b'"\n'
        for key, value in values.items()
    )
    pattern = re.compile(rb'^' + re.escape(marker) + b''.join(
        rb'ENV\["' + re.escape(key) + rb'"\] = "[0-9]+"\n'
        for key in values
    ), re.M)
    matches = list(pattern.finditer(original))
    remainder = pattern.sub(b'', original)
    if len(matches) > 1 or any(key in remainder for key in values) or marker in remainder:
        raise ValueError('Unmanaged or ambiguous API limit in Puma configuration; review it manually')
    if matches:
        updated = pattern.sub(lambda _: block, original)
    else:
        # Preserve magic comments without splitting a previously managed block.
        lines = original.splitlines(keepends=True)
        index = 0
        while index < len(lines) and lines[index] not in (MARKER, RATE_MARKER) and (
                not lines[index].strip() or lines[index].lstrip().startswith(b'#')):
            index += 1
        prefix = b''.join(lines[:index])
        if prefix and not prefix.endswith(b'\n'):
            prefix += b'\n'
        updated = prefix + block + b''.join(lines[index:])
    if updated == original:
        return False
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


def apply_rate_patch(root, package):
    """Apply the packaged source patch to a stopped, matching instance, once."""
    root, package = Path(root), Path(package)
    pinned = load_lock(package)
    retained = load_lock(root / 'installer')
    if retained['commit'] != pinned['commit'] or retained['version'] != pinned['version']:
        raise ValueError('API rate patch is for a different GitLab release; refusing to apply')
    app = root / 'app'
    for relative in ('VERSION', 'REVISION', *PATCH_TARGETS):
        path = app / relative
        if path.resolve() != path or not stat.S_ISREG(path.lstat().st_mode) or path.stat().st_uid != os.getuid():
            raise ValueError('Unexpected upstream source path: ' + str(path))
    if ((app / 'VERSION').read_text().strip() != pinned['version']
            or (app / 'REVISION').read_text().strip() != pinned['commit']):
        raise ValueError('GitLab source revision does not match the API rate patch')
    patch = package / 'patches' / PATCH_NAME
    if not patch.is_file() or patch.is_symlink():
        raise ValueError('Missing packaged API rate patch')
    args = ['git', '-C', str(app), 'apply']
    env = git_environment()
    def run(options):
        return subprocess.run(args + options + ['--', str(patch)], env=env,
                              capture_output=True, text=True)
    # Newly staged instances already contain this patch.
    if run(['--reverse', '--check']).returncode == 0:
        return False
    check = run(['--check'])
    if check.returncode:
        raise ValueError('API rate patch does not apply cleanly: ' + check.stderr.strip())
    applied = run([])
    if applied.returncode:
        raise ValueError('Could not apply API rate patch: ' + applied.stderr.strip())
    return True
