"""Pure helpers for the experimental native installer."""
import os
from pathlib import Path
import re


# Never inherit DATABASE_URL, REDIS_URL, RAILS_ENV, Git config, etc.
# Network proxy / CA settings are allowed only for build downloads.
DOWNLOAD_ENV = frozenset({
    'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY',
    'http_proxy', 'https_proxy', 'all_proxy', 'no_proxy',
    'SSL_CERT_FILE', 'SSL_CERT_DIR', 'CURL_CA_BUNDLE',
})
BASE_ENV = frozenset({'HOME', 'USER', 'LOGNAME', 'LANG', 'LC_ALL', 'LC_CTYPE', 'TERM', 'TMPDIR'})


def clean_build_env(environ):
    return {key: value for key, value in environ.items() if key in BASE_ENV | DOWNLOAD_ENV}


def socket_path_fits(root):
    # Darwin sockaddr_un.sun_path is 104 bytes, including the terminating NUL.
    return len(os.fsencode(Path(root) / 'run/.s.PGSQL.15432')) < 104


def compatible_revision(metadata, current):
    return bool(re.fullmatch(r'[0-9a-f]{64}', current) and metadata.get('revision') == current)


def initdb_args(data, user):
    return ['initdb', '-D', Path(data) / 'postgres', '--encoding=UTF8', '--locale=C',
            '--auth-local=peer', '--auth-host=reject', '--username=' + user]
