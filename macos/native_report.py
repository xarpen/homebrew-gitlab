"""Small read-only support report; deliberately excludes configuration and log contents."""
import json
import os
from pathlib import Path
import re
import shutil
import stat

STAGES = ('workhorse', 'shell', 'gitaly', 'gems', 'yarn')
MARKERS = tuple('built-' + stage for stage in STAGES) + ('init-attempted', 'pg-cluster-created', 'setup-attempted', 'initialized', 'assets')
SERVICES = ('postgres', 'redis', 'gitaly', 'puma', 'sidekiq', 'workhorse')
LOGS = ('configure', 'workhorse', 'shell', 'gitaly', 'binaries', 'gems', 'yarn', 'init', 'assets', 'check', 'backup')


def is_private_directory(path, uid):
    info = path.lstat()
    return stat.S_ISDIR(info.st_mode) and info.st_uid == uid and not (info.st_mode & 0o077)


def regular_file(path):
    try:
        info = path.lstat()
        return info if stat.S_ISREG(info.st_mode) else None
    except FileNotFoundError:
        return None


def safe_version(value):
    return value if isinstance(value, str) and re.fullmatch(r'\d+\.\d+\.\d+', value) else None


def safe_revision(value):
    return value if isinstance(value, str) and re.fullmatch(r'[a-f0-9]{64}', value) else None


def instance_report(root, uid=None):
    root = Path(root)
    uid = os.getuid() if uid is None else uid
    result = {'prepared': False, 'version': None, 'revision': None, 'stages': {}, 'log_sizes_bytes': {}}
    result['free_disk_gib'] = shutil.disk_usage(root.parent).free // (1024 ** 3)
    if not root.exists() and not root.is_symlink():
        return result
    if not is_private_directory(root, uid):
        raise RuntimeError('Instance directory is not private or is not owned by the current user')
    metadata = root / 'instance.json'
    info = regular_file(metadata)
    if info and info.st_size <= 16384:
        try:
            data = json.loads(metadata.read_text(encoding='utf-8'))
        except (ValueError, UnicodeError):
            data = None
        if isinstance(data, dict) and data.get('uid') == uid and data.get('root') == str(root):
            result['version'] = safe_version(data.get('version'))
            result['revision'] = safe_revision(data.get('revision'))
            result['prepared'] = bool(result['version'] and result['revision'])
    result['stages'] = {name: bool(regular_file(root / ('.' + name))) for name in MARKERS}
    logs = root / 'logs'
    if logs.exists() and is_private_directory(logs, uid):
        filenames = [name + '.log' for name in LOGS]
        filenames += [name + stream for name in SERVICES for stream in ('.stdout.log', '.stderr.log')]
        for name in filenames:
            info = regular_file(logs / name)
            if info:
                result['log_sizes_bytes'][name] = info.st_size
    return result
