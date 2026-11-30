#!/usr/bin/env python3
"""One-time repair of a private legacy instance stopped before GitLab DB creation."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import stat
import subprocess

from native_source import load_lock
from repair_shell import digest, replace_file

# Exact changes only. The original installer fingerprint must still match.
CHANGES = [
    [
        "        return {\"Label\": self.full_label(name), \"ProgramArguments\": argv,\n                \"WorkingDirectory\": str(self.app), \"EnvironmentVariables\": {k: env[k] for k in keys},",
        "        service_env = {k: env[k] for k in keys}\n        if name == \"postgres\":\n            # macOS libintl can start threads when no locale is set.\n            # The private cluster was initialized with --locale=C.\n            service_env.update(LANG=\"C\", LC_ALL=\"C\")\n        return {\"Label\": self.full_label(name), \"ProgramArguments\": argv,\n                \"WorkingDirectory\": str(self.app), \"EnvironmentVariables\": service_env,"
    ],
    [
        "        return subprocess.run([\"pg_isready\", \"-h\", str(self.run_dir), \"-p\", DB_PORT],\n                              env=self.runtime_env(), stdout=subprocess.DEVNULL,\n                              stderr=subprocess.DEVNULL).returncode == 0",
        "        return subprocess.run([\"pg_isready\", \"-h\", str(self.run_dir), \"-p\", DB_PORT,\n                               \"-U\", self.user, \"-d\", \"postgres\", \"-t\", \"1\"],\n                              env=self.runtime_env(), stdout=subprocess.DEVNULL,\n                              stderr=subprocess.DEVNULL).returncode == 0"
    ],
    [
        "    def init(self):\n        self.require_current_revision()\n        require(all(self.marked(\"built-\" + s) for s in STAGES), \"Complete build first.\")\n        self.ensure_no_jobs()\n        require(not self.marked(\"init-attempted\") and not (self.data / \"postgres\").exists(),\n                \"Database initialization already attempted. Refusing to reset any existing data.\")\n        self.mark(\"init-attempted\")\n        self.command(initdb_args(self.data, self.user), \"init\")\n        try:\n            self.start_backend()\n            args = [\"-h\", self.run_dir, \"-p\", DB_PORT, \"-U\", self.user]\n            # Upstream gitlab:setup resets the database; install extensions in\n            # template1 of this private cluster so they survive recreation.\n            for extension in (\"pg_trgm\", \"btree_gist\", \"plpgsql\"):\n                self.command([\"psql\", *args, \"-d\", \"template1\", \"-v\", \"ON_ERROR_STOP=1\",\n                              \"-c\", \"CREATE EXTENSION IF NOT EXISTS \" + extension], \"init\")\n            self.command([\"createdb\", *args, \"gitlabhq_production\"], \"init\")\n            password = secrets.token_urlsafe(24)\n            private_write(self.root / \"initial-root-password\", password + \"\\n\")\n            # gitlab:setup resets the DB. It must NEVER run against an existing instance.\n            self.rake(\"gitlab:setup\", \"init\", {\"force\": \"yes\", \"GITLAB_ROOT_PASSWORD\": password})\n            self.mark(\"initialized\")\n        finally:\n            self.stop()\n        print(\"Initial root password file: \" + str(self.root / \"initial-root-password\"))\n",
        "    def verify_empty_cluster(self):\n        # Connect to our Unix socket only; never reset an existing application DB.\n        args = [\"psql\", \"-X\", \"--no-password\", \"-h\", self.run_dir, \"-p\", DB_PORT,\n                \"-U\", self.user, \"-d\", \"postgres\", \"-v\", \"ON_ERROR_STOP=1\", \"-At\"]\n        env = self.runtime_env()\n        actual = capture([*args, \"-c\", \"SHOW data_directory\"], env)\n        require(Path(actual).resolve() == (self.data / \"postgres\").resolve(),\n                \"Unexpected PostgreSQL data directory.\")\n        require(not capture([*args, \"-c\", \"SHOW listen_addresses\"], env),\n                \"PostgreSQL must not listen on TCP.\")\n        databases = capture([*args, \"-c\", \"SELECT datname FROM pg_database ORDER BY datname\"], env)\n        require(set(databases.splitlines()) == {\"postgres\", \"template0\", \"template1\"},\n                \"Cluster contains additional databases. Refusing to run gitlab:setup.\")\n\n    def init(self):\n        self.require_current_revision()\n        require(all(self.marked(\"built-\" + s) for s in STAGES), \"Complete build first.\")\n        self.ensure_no_jobs()\n        require(not self.marked(\"initialized\") and not self.marked(\"setup-attempted\") and\n                not (self.root / \"initial-root-password\").exists(),\n                \"GitLab database setup already attempted. Refusing to reset existing data.\")\n        if not self.marked(\"pg-cluster-created\"):\n            require(not self.marked(\"init-attempted\") and not (self.data / \"postgres\").exists(),\n                    \"Cluster initialization incomplete or from an older installer. Refusing to overwrite.\")\n            self.mark(\"init-attempted\")\n            self.command(initdb_args(self.data, self.user), \"init\", extra={\"LC_ALL\": \"C\", \"LANG\": \"C\"})\n            self.mark(\"pg-cluster-created\")\n        require(self.marked(\"init-attempted\") and\n                (self.data / \"postgres/PG_VERSION\").read_text().strip() == \"17\",\n                \"Expected the private PostgreSQL 17 cluster.\")\n        try:\n            self.start_backend()\n            self.verify_empty_cluster()\n            args = [\"-h\", self.run_dir, \"-p\", DB_PORT, \"-U\", self.user]\n            # Upstream gitlab:setup resets the database; install extensions in\n            # template1 of this private cluster so they survive recreation.\n            for extension in (\"pg_trgm\", \"btree_gist\", \"plpgsql\"):\n                self.command([\"psql\", *args, \"-d\", \"template1\", \"-v\", \"ON_ERROR_STOP=1\",\n                              \"-c\", \"CREATE EXTENSION IF NOT EXISTS \" + extension], \"init\")\n            # Everything before this marker may be retried, but never retry\n            # createdb or the destructive GitLab setup task automatically.\n            self.mark(\"setup-attempted\")\n            self.command([\"createdb\", *args, \"gitlabhq_production\"], \"init\")\n            password = secrets.token_urlsafe(24)\n            private_write(self.root / \"initial-root-password\", password + \"\\n\")\n            self.rake(\"gitlab:setup\", \"init\", {\"force\": \"yes\", \"GITLAB_ROOT_PASSWORD\": password})\n            self.mark(\"initialized\")\n        finally:\n            self.stop()\n        print(\"Initial root password file: \" + str(self.root / \"initial-root-password\"))\n"
    ]
]


def revisions(current):
    original, corrected = current, current
    for old, new in CHANGES:
        if current.count(old) == 1 and current.count(new) == 0:
            corrected = corrected.replace(old, new, 1)
        elif current.count(old) == 0 and current.count(new) == 1:
            original = original.replace(new, old, 1)
        else:
            raise ValueError('Unexpected installer code; no changes made')
    compile(corrected, 'gitlab-native', 'exec')
    return original.encode(), corrected.encode()


def verify_init_log(text):
    commands = [line for line in text.splitlines() if line.startswith('+ ')]
    if len(commands) != 1 or not commands[0].startswith('+ initdb '):
        raise ValueError('Expected exactly one initdb command and no GitLab setup commands')
    if 'Success. You can now start the database server using:' not in text:
        raise ValueError('initdb success not recorded')


def require_private(path, directory=False):
    info = path.lstat()
    good_type = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    if not good_type or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError('Expected owned private path: ' + path.name)


def repair(root):
    if platform.system() != 'Darwin' or os.getuid() == 0:
        raise ValueError('Run as the normal user on macOS, never sudo')
    root = Path(root).expanduser().absolute()
    if root.resolve() != root:
        raise ValueError('Instance path contains a symlink')
    require_private(root, directory=True)
    lock_path = root / '.lock'
    require_private(lock_path)
    with lock_path.open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        domain = 'gui/' + str(os.getuid())
        subprocess.run(['/bin/launchctl', 'print', domain], check=True,
                       stdout=subprocess.DEVNULL)
        label = 'org.gitlab.native.' + hashlib.sha256(str(root).encode()).hexdigest()[:16]
        for service in ('postgres', 'redis', 'gitaly', 'puma', 'sidekiq', 'workhorse'):
            job = subprocess.run(['/bin/launchctl', 'print', domain + '/' + label + '.' + service],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if job.returncode == 0:
                raise ValueError('Stop the instance first: ' + service)
        for name in ('.initialized', '.setup-attempted', '.assets', 'initial-root-password',
                     'data/postgres/postmaster.pid'):
            path = root / name
            if path.exists() or path.is_symlink():
                raise ValueError('Refusing repair after setup or while PostgreSQL is active: ' + name)
        for name in ('init-attempted', 'built-workhorse', 'built-shell', 'built-gitaly',
                     'built-gems', 'built-yarn'):
            require_private(root / ('.' + name))
        for name in ('data', 'data/postgres', 'logs', 'installer', 'installer/macos', 'app'):
            require_private(root / name, directory=True)
        pg = root / 'data/postgres'
        require_private(pg / 'PG_VERSION')
        if (pg / 'PG_VERSION').read_text().strip() != '17' or not (pg / 'global/pg_control').is_file():
            raise ValueError('Incomplete PostgreSQL 17 cluster')
        require_private(root / 'logs/init.log')
        verify_init_log((root / 'logs/init.log').read_text())
        meta = root / 'instance.json'
        installer = root / 'installer'
        script = installer / 'macos/gitlab-native'
        require_private(meta)
        # The retained executable is commonly 0755 inside the private directory.
        if script.is_symlink() or not script.is_file() or script.stat().st_uid != os.getuid():
            raise ValueError('Unexpected retained installer executable')
        info = json.loads(meta.read_text())
        pin = load_lock(installer)
        if (info.get('uid') != os.getuid() or info.get('root') != str(root)
                or info.get('upstream_commit') != pin['commit']
                or (root / 'app/REVISION').read_text().strip() != pin['commit']):
            raise ValueError('Instance owner/path or upstream mismatch')
        original, corrected = revisions(script.read_text())
        old_digest, new_digest = digest(installer, original), digest(installer, corrected)
        if info.get('revision') not in (old_digest, new_digest):
            raise ValueError('Unrelated installer changes detected; no repair performed')
        replace_file(script, corrected)
        info['revision'] = new_digest
        replace_file(meta, (json.dumps(info, indent=2) + '\n').encode())
        marker = root / '.pg-cluster-created'
        if not marker.exists():
            fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'w') as stream:
                stream.write('ok\n')
        else:
            require_private(marker)
        print('Repaired PostgreSQL locale and pre-setup checkpoint.')
        print('Resume using the retained installer. It will verify the private cluster before setup.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('instance')
    try:
        repair(parser.parse_args().instance)
    except (OSError, ValueError, subprocess.SubprocessError, SyntaxError) as error:
        parser.exit(1, 'ERROR: ' + str(error) + '\n')
