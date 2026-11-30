"""Prepare the pinned upstream source with a small, separately managed tap."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from native_safety import clean_build_env

UPSTREAM = {
    'gitlab': 'https://gitlab.com/gitlab-org/gitlab-foss.git',
    'gitaly': 'https://gitlab.com/gitlab-org/gitaly.git',
    'shell': 'https://gitlab.com/gitlab-org/gitlab-shell.git',
}
REQUIRED = ('VERSION', 'Gemfile', 'Gemfile.lock', 'GITALY_SERVER_VERSION',
            'GITLAB_SHELL_VERSION', 'GITLAB_WORKHORSE_VERSION',
            'workhorse/Makefile', 'workhorse/VERSION',
            'config/gitlab.yml.example', 'config/upgrade_path.yml')
PRIVATE = ('config/gitlab.yml', 'config/database.yml', 'config/secrets.yml',
           '.gitlab_shell_secret', '.gitlab_workhorse_secret', 'vendor/bundle', 'node_modules')


def validate_ref(entry, url):
    if not isinstance(entry, dict):
        raise ValueError('Invalid source lock entry')
    version = entry.get('version', '')
    commit = entry.get('commit', '')
    if not isinstance(version, str) or not re.fullmatch(r'\d+\.\d+\.\d+', version):
        raise ValueError('Expected a stable source version')
    if entry.get('tag') != 'v' + version or entry.get('url') != url:
        raise ValueError('Unexpected source URL or tag')
    if not isinstance(commit, str) or not re.fullmatch(r'[0-9a-f]{40}', commit):
        raise ValueError('Expected a full upstream commit SHA')


def load_lock(root):
    lock = json.loads((Path(root) / 'macos/upstream.json').read_text(encoding='utf-8'))
    validate_ref(lock, UPSTREAM['gitlab'])
    components = lock.get('components')
    if not isinstance(components, dict) or set(components) != {'gitaly', 'shell'}:
        raise ValueError('Incomplete component pins')
    for name in ('gitaly', 'shell'):
        validate_ref(components[name], UPSTREAM[name])
    return lock


def runtime_files(root):
    """Hash and copy only our two directories, never the upstream tree or .git."""
    root = Path(root)
    files = []
    for folder in ('macos', 'patches'):
        base = root / folder
        if not base.is_dir() or base.is_symlink():
            raise ValueError('Missing or symlinked installer directory: ' + folder)
        for path in base.rglob('*'):
            relative = path.relative_to(root)
            if '__pycache__' in relative.parts or path.name == '.DS_Store' or path.suffix == '.pyc':
                continue
            if path.is_symlink():
                raise ValueError('Symlink in installer files: ' + str(relative))
            if path.is_file():
                files.append(relative)
            elif not path.is_dir():
                raise ValueError('Non-regular installer file: ' + str(relative))
    return sorted(files, key=lambda path: path.as_posix())


def installer_digest(root):
    root = Path(root)
    digest = hashlib.sha256()
    for relative in runtime_files(root):
        name = relative.as_posix().encode()
        data = (root / relative).read_bytes()
        digest.update(len(name).to_bytes(8, 'big') + name)
        digest.update(len(data).to_bytes(8, 'big') + data)
    return digest.hexdigest()


def copy_installer(source, destination, expected):
    if installer_digest(source) != expected:
        raise ValueError('Installer files changed before staging')
    for relative in runtime_files(source):
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists() or target.is_symlink():
            raise ValueError('Installer would overwrite upstream file: ' + str(relative))
        shutil.copy2(source / relative, target)
    if installer_digest(destination) != expected:
        raise ValueError('Staged installer fingerprint mismatch')


def git_environment(environ=None):
    env = clean_build_env(os.environ if environ is None else environ)
    env['PATH'] = (os.environ if environ is None else environ).get('PATH', os.defpath)
    env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
               GIT_TERMINAL_PROMPT='0', GIT_OPTIONAL_LOCKS='0')
    return env


def run_git(repo, args, env, **kwargs):
    return subprocess.run(['git', '-C', str(repo), *args], env=env, check=True, **kwargs)


def fetch_pinned(repo, url, tag, expected, env):
    """Fetch only the release tag; compare its peeled commit before using any files."""
    repo.mkdir(mode=0o700)
    run_git(repo, ['init', '--quiet'], env)
    run_git(repo, ['fetch', '--no-tags', '--depth=1', '--', url, 'refs/tags/' + tag], env)
    actual = run_git(repo, ['rev-parse', '--verify', 'FETCH_HEAD^{commit}'], env,
                     capture_output=True, text=True).stdout.strip()
    if actual != expected:
        raise ValueError('Fetched tag does not match the pinned upstream commit')
    return actual


def archive_commit(repo, commit, destination, env):
    with tempfile.TemporaryFile() as archive:
        run_git(repo, ['archive', '--format=tar', commit], env, stdout=archive)
        archive.seek(0)
        subprocess.run(['/usr/bin/tar', '-xf', '-', '-C', str(destination)],
                       stdin=archive, env=env, check=True)


def verify_upstream(root, lock, installer):
    missing = [name for name in REQUIRED if not (root / name).is_file()]
    if missing:
        raise ValueError('Incomplete upstream source: ' + ', '.join(missing))
    for name in REQUIRED:
        if not (root / name).resolve().is_relative_to(root.resolve()):
            raise ValueError('Upstream manifest escapes source directory: ' + name)
    if any((root / name).exists() or (root / name).is_symlink() for name in PRIVATE):
        raise ValueError('Unexpected configured or built files in upstream source')
    expected = {
        'VERSION': lock['version'],
        'workhorse/VERSION': lock['version'],
        'GITLAB_WORKHORSE_VERSION': lock['version'],
        'GITALY_SERVER_VERSION': lock['components']['gitaly']['version'],
        'GITLAB_SHELL_VERSION': lock['components']['shell']['version'],
    }
    for filename, version in expected.items():
        if (root / filename).read_text().strip() != version:
            raise ValueError('Upstream version mismatch: ' + filename)
    cached = (installer / 'macos/upstream_upgrade_path.yml').read_text().strip()
    if (root / 'config/upgrade_path.yml').read_text().strip() != cached:
        raise ValueError('Cached upgrade path differs from the pinned upstream release')


def patch_series(installer):
    folder = installer / 'patches'
    patches = []
    for line in (folder / 'series').read_text().splitlines():
        name = line.strip()
        if not name or name.startswith('#'):
            continue
        if not re.fullmatch(r'[A-Za-z0-9_.-]+\.patch', name) or name.startswith('.'):
            raise ValueError('Invalid patch name in series')
        patch = folder / name
        if patch.is_symlink() or not patch.is_file() or patch in patches:
            raise ValueError('Missing, repeated or symlinked patch: ' + name)
        patches.append(patch)
    return patches


def stage_source(installer, destination, expected=None, environ=None):
    installer = Path(installer).resolve(strict=True)
    destination = Path(destination).absolute()
    if destination != destination.resolve() or destination == installer or installer in destination.parents:
        raise ValueError('Stage outside the installer directory without symlinks')
    lock = load_lock(installer)
    expected = expected or installer_digest(installer)
    if installer_digest(installer) != expected:
        raise ValueError('Installer fingerprint changed')
    if destination.exists():
        if not destination.is_dir() or any(destination.iterdir()):
            raise ValueError('Destination must be empty')
    else:
        destination.mkdir(mode=0o700)
    env = git_environment(environ)
    with tempfile.TemporaryDirectory(prefix='gl-upstream-', dir=destination.parent) as temporary:
        repo = Path(temporary) / 'git'
        commit = fetch_pinned(repo, lock['url'], lock['tag'], lock['commit'], env)
        archive_commit(repo, commit, destination, env)
    verify_upstream(destination, lock, installer)
    for patch in patch_series(installer):
        run_git(destination, ['apply', '--check', '--', str(patch)], env)
        run_git(destination, ['apply', '--', str(patch)], env)
    verify_upstream(destination, lock, installer)
    if installer_digest(installer) != expected:
        raise ValueError('Installer changed while staging upstream')
    revision_file = destination / 'REVISION'
    if revision_file.is_symlink():
        raise ValueError('Unexpected symlink at upstream REVISION')
    revision_file.write_text(lock['commit'] + '\n')
    return lock


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination')
    args = parser.parse_args()
    try:
        lock = stage_source(Path(__file__).resolve().parent.parent, args.destination)
        print('Prepared GitLab ' + lock['version'] + ' at ' + lock['commit'])
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, 'ERROR: ' + str(error) + '\n')


if __name__ == '__main__':
    main()
