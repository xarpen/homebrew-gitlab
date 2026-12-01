"""Optional, instance-local Caddy HTTP proxy for trusted IPv4 LANs."""
import argparse
import ipaddress
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import socket
import stat
import subprocess
import tempfile
import urllib.request
import urllib.error

PRIVATE_LANS = tuple(ipaddress.ip_network(n) for n in
                     ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))
WEB = ('workhorse', 'sidekiq', 'puma')
STATE = 'lan.json'
CONFIG = 'Caddyfile'


def endpoint(address, port):
    ip = ipaddress.IPv4Address(address)
    if not any(ip in network for network in PRIVATE_LANS):
        raise ValueError('LAN address must be an RFC1918 IPv4 address')
    if type(port) is not int or not 1024 <= port <= 65535:
        raise ValueError('Choose an unprivileged TCP port (1024-65535)')
    return {'address': str(ip), 'port': port}


def lan_address():
    route = subprocess.check_output(['/sbin/route', '-n', 'get', 'default'], text=True)
    match = re.search(r'(?m)^\s*interface:\s+(\w+)\s*$', route)
    if not match or not re.fullmatch(r'en\d+', match.group(1)):
        raise ValueError('No Ethernet/Wi-Fi default route; use --address explicitly')
    return subprocess.check_output(['/usr/sbin/ipconfig', 'getifaddr', match.group(1)],
                                   text=True).strip()


def url(state):
    return 'http://{address}:{port}'.format(**state)


def caddyfile(state):
    return ('{\n\tadmin off\n\tauto_https off\n}\n\n'
            + url(state) + ' {\n\tbind ' + state['address']
            + '\n\treverse_proxy 127.0.0.1:8929\n}\n')


def owned_file(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
        raise ValueError('Expected owned regular file: ' + str(path))
    return path.read_bytes()


def read_state(root):
    path = root / STATE
    if not path.exists() and not path.is_symlink():
        return None
    state = json.loads(owned_file(path))
    if not isinstance(state, dict) or set(state) != {'address', 'port'}:
        raise ValueError('Invalid LAN configuration')
    state = endpoint(state['address'], state['port'])
    if owned_file(root / CONFIG).decode() != caddyfile(state):
        raise ValueError('Caddyfile differs from managed LAN configuration')
    return state


def write_atomic(path, content):
    fd, temp = tempfile.mkstemp(prefix='.' + path.name + '-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(content)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def caddy_executable():
    executable = shutil.which('caddy')
    if not executable:
        raise RuntimeError('Install the optional proxy first: brew install caddy')
    return executable


def caddy_env(instance):
    # Do not inherit user proxies or use the shared Homebrew Caddy state.
    return {'PATH': '/usr/bin:/bin:/usr/sbin:/sbin',
            'HOME': str(instance.root / 'home')}


def validate_config(instance, state):
    with tempfile.TemporaryDirectory(prefix='caddy-check-', dir=instance.root) as tmp:
        config = Path(tmp) / CONFIG
        config.write_text(caddyfile(state))
        subprocess.run([caddy_executable(), 'validate', '--config', str(config),
                        '--adapter', 'caddyfile'], env=caddy_env(instance), check=True)


def stop_proxy(instance):
    if instance.loaded('caddy'):
        instance.stop_job('caddy')
        instance.wait_for('Caddy shutdown', lambda: not instance.loaded('caddy'), 30)


def proxy_ready(state):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    # The upstream monitoring endpoint is restricted to loopback clients.
    # Backend readiness has already been checked directly by the retained runtime.
    # Verify the public web entry point without expanding the monitoring allowlist.
    with opener.open(url(state) + '/users/sign_in', timeout=3) as response:
        return response.status == 200 and response.geturl().startswith(url(state) + '/')


def start_proxy(instance):
    state = read_state(instance.root)
    if state is None:
        return
    if not instance.loaded('caddy'):
        validate_config(instance, state)
        agent = {
            'Label': instance.full_label('caddy'),
            'ProgramArguments': [caddy_executable(), 'run', '--config',
                                 str(instance.root / CONFIG), '--adapter', 'caddyfile'],
            'WorkingDirectory': str(instance.root),
            'EnvironmentVariables': caddy_env(instance),
            'RunAtLoad': True, 'KeepAlive': True, 'ThrottleInterval': 10, 'Umask': 63,
            'StandardOutPath': str(instance.logs / 'caddy.stdout.log'),
            'StandardErrorPath': str(instance.logs / 'caddy.stderr.log'),
        }
        path = instance.root / 'agents/caddy.plist'
        write_atomic(path, plistlib.dumps(agent))
        subprocess.run(['/usr/bin/plutil', '-lint', str(path)], check=True)
        subprocess.run(['/bin/launchctl', 'bootstrap', instance.domain, str(path)], check=True)
    last_probe = 'not attempted'

    def ready():
        nonlocal last_probe
        job = instance.job_state('caddy')
        if job != 'running':
            last_probe = 'launchd state: ' + job
            return False
        try:
            result = proxy_ready(state)
            last_probe = 'HTTP response did not match the configured LAN URL'
            return result
        except (OSError, urllib.error.URLError) as error:
            last_probe = str(error)
            return False

    try:
        instance.wait_for('LAN proxy readiness', ready, 45)
    except RuntimeError as error:
        stop_proxy(instance)
        raise RuntimeError(str(error) + '; last LAN probe: ' + last_probe) from error
    except BaseException:
        stop_proxy(instance)
        raise
    print('LAN GitLab: ' + url(state))


def status_proxy(instance):
    state = read_state(instance.root)
    if state:
        print('caddy: ' + instance.job_state('caddy'))
        print('LAN URL: ' + url(state))


def render_gitlab_yaml(instance, script, original, state):
    ruby = shutil.which('ruby', path=instance.runtime_env()['PATH'])
    if not ruby:
        raise RuntimeError('Ruby is required to configure GitLab')
    return subprocess.check_output([ruby, str(script), state['address'], str(state['port'])],
                                   input=original, env=instance.runtime_env(), cwd=instance.app)


def tcp_open(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client:
        client.settimeout(0.5)
        return client.connect_ex(('127.0.0.1', port)) == 0


def puma_open(instance):
    try:
        return instance.socket_ready('puma.sock')
    except OSError:
        return False


def configure(instance, saved, args, run_saved):
    parser = argparse.ArgumentParser(prog='gitlab configure')
    parser.add_argument('--lan', action='store_true', required=True,
                        help='Enable HTTP on a trusted private LAN')
    parser.add_argument('--address', help='LAN IPv4 address (default: Ethernet/Wi-Fi default route)')
    parser.add_argument('--port', type=int, default=8080)
    opts = parser.parse_args(args)
    state = endpoint(opts.address or lan_address(), opts.port)
    root = instance.root
    with instance.lock():
        if not instance.marked('initialized') or not instance.marked('assets'):
            raise ValueError('Complete GitLab installation before configuring LAN access')
        previous = read_state(root)
        # Check this address actually belongs to the Mac; don't bind all interfaces.
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind((state['address'], 0))
        if previous != state:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                probe.bind((state['address'], state['port']))
        validate_config(instance, state)
        config = root / 'app/config/gitlab.yml'
        original = owned_file(config)
        updated = render_gitlab_yaml(instance, Path(__file__).with_name('configure_lan.rb'),
                                     original, state)
        paths = [config, root / CONFIG, root / STATE]
        old = {p: owned_file(p) if p.exists() or p.is_symlink() else None for p in paths}
        if previous is None and old[root / CONFIG] is not None:
            raise ValueError('An unmanaged Caddyfile exists; preserve or move it first')
        backup = Path(tempfile.mkdtemp(prefix='lan-backup-', dir=root))
        for p, data in old.items():
            if data is not None:
                write_atomic(backup / p.name, data)
        print('Previous configuration: ' + str(backup), flush=True)
        # Keep PostgreSQL, Redis and Gitaly running. Only Rails-facing services
        # need to reload the canonical URL. No database or build files are changed.
        stop_proxy(instance)
        for name in WEB:
            instance.stop_job(name)
        instance.wait_for('web service shutdown', lambda: not any(instance.loaded(s) for s in WEB)
                          and not tcp_open(8929) and not puma_open(instance))
        try:
            for p, data in zip(paths, (updated, caddyfile(state).encode(),
                                       (json.dumps(state, indent=2) + '\n').encode())):
                write_atomic(p, data)
        except BaseException:
            for p, data in old.items():
                if data is not None:
                    write_atomic(p, data)
                elif p.exists():
                    p.unlink()
            raise
    # The saved runtime retains its own fingerprint and obtains its own lock.
    # Its start command skips already loaded backend services.
    run_saved(saved, ['start'])
    with instance.lock():
        start_proxy(instance)
