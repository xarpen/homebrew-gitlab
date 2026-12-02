"""Optional instance-local Caddy proxy: private HTTP or domain HTTPS."""
import argparse
import ipaddress
import http.client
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
HTTPS_PORT = 8443


def endpoint(address, port, *, allow_http80=False):
    ip = ipaddress.IPv4Address(address)
    if not any(ip in network for network in PRIVATE_LANS):
        raise ValueError('LAN address must be an RFC1918 IPv4 address')
    if type(port) is not int or not (1024 <= port <= 65535 or (allow_http80 and port == 80)):
        raise ValueError('Choose a TCP port from 1024-65535 (or 80 for domain HTTP)')
    return {'address': str(ip), 'port': port}


def domain_endpoint(address, port, domain, https_port=HTTPS_PORT, alias=None, alias_tls=False):
    state = endpoint(address, port, allow_http80=True)
    if not isinstance(domain, str):
        raise ValueError('Expected a public DNS hostname')
    domain = domain.lower()
    labels = domain.split('.')
    if (len(domain) > 253 or len(labels) < 2
            or any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label)
                   for label in labels)
            or not re.search('[a-z]', labels[-1])
            or labels[-1] in {'localhost', 'local', 'home', 'internal', 'test', 'invalid', 'example', 'onion'}
            or domain.endswith('.home.arpa')):
        raise ValueError('Expected a public DNS hostname without scheme, port or wildcard')
    if type(https_port) is not int or not (https_port == 443 or 1024 <= https_port <= 65535):
        raise ValueError('Choose HTTPS port 443 or a TCP port from 1024-65535')
    if port == https_port:
        raise ValueError('HTTP and HTTPS listeners must use different ports')
    state['domain'] = domain
    # Retain the original three-field representation and byte-identical
    # Caddyfile for instances using the default ports without an alias.
    if https_port != HTTPS_PORT:
        state['https_port'] = https_port
    if alias is not None:
        if not isinstance(alias, str):
            raise ValueError('Expected a local .home or .home.arpa hostname')
        alias = alias.lower()
        labels = alias.split('.')
        if (len(alias) > 253 or
                not (alias.endswith('.home') or alias.endswith('.home.arpa')) or
                any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label)
                    for label in labels)):
            raise ValueError('Expected a local .home or .home.arpa hostname')
        state['alias'] = alias
    if type(alias_tls) is not bool or (alias_tls and alias is None):
        raise ValueError('Local TLS requires a local alias')
    if alias_tls:
        state['alias_tls'] = True
    return state


def tls_port(state):
    return state.get('https_port', HTTPS_PORT)


def listeners(state):
    result = {(state['address'], state['port'])}
    if 'domain' in state:
        result.add((state['address'], tls_port(state)))
    return result


def lan_address():
    route = subprocess.check_output(['/sbin/route', '-n', 'get', 'default'], text=True)
    match = re.search(r'(?m)^\s*interface:\s+(\w+)\s*$', route)
    if not match or not re.fullmatch(r'en\d+', match.group(1)):
        raise ValueError('No Ethernet/Wi-Fi default route; use --address explicitly')
    return subprocess.check_output(['/usr/sbin/ipconfig', 'getifaddr', match.group(1)],
                                   text=True).strip()


def url(state):
    if 'domain' in state:
        return 'https://' + state['domain']
    return 'http://{address}:{port}'.format(**state)


def caddyfile(state):
    if 'domain' in state:
        # Explicit HTTP site ensures the redirect listener inherits the LAN bind.
        # The internal ports are NAT targets, not part of the canonical URL.
        http_sites = 'http://' + state['domain']
        if 'alias' in state:
            http_sites += ', http://' + state['alias'] + ', http://' + state['address']
        if state.get('alias_tls'):
            # Only the local name uses the private CA. Never install trust automatically.
            http_sites = 'http://' + state['domain'] + ', http://' + state['address']
            local_site = ('\n' + state['alias'] + ' {\n\ttls internal\n'
                          '\t@private remote_ip private_ranges\n'
                          '\thandle @private {\n\t\treverse_proxy 127.0.0.1:8929\n\t}\n'
                          '\thandle {\n\t\trespond 403\n\t}\n}\n\n'
                          + 'http://' + state['alias'] + ' {\n\tredir https://'
                          + state['alias'] + '{uri} permanent\n}\n')
        else:
            local_site = ''
        return ('{\n\tadmin off\n\thttp_port ' + str(state['port'])
                + '\n\thttps_port ' + str(tls_port(state))
                + ('\n\tskip_install_trust' if state.get('alias_tls') else '')
                + '\n\tdefault_bind ' + state['address']
                + '\n\tservers {\n\t\tprotocols h1 h2\n\t}\n}\n\n'
                + state['domain'] + ' {\n\treverse_proxy 127.0.0.1:8929\n}\n\n'
                + http_sites + ' {\n\tredir '
                + url(state) + '{uri} permanent\n}\n' + local_site)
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
    if not isinstance(state, dict):
        raise ValueError('Invalid proxy configuration')
    if set(state) == {'address', 'port'}:
        state = endpoint(state['address'], state['port'])
    elif {'address', 'port', 'domain'} <= set(state) <= {
            'address', 'port', 'domain', 'https_port', 'alias', 'alias_tls'}:
        if 'alias' in state and state['alias'] is None:
            raise ValueError('Invalid proxy alias')
        state = domain_endpoint(state['address'], state['port'], state['domain'],
                                state.get('https_port', HTTPS_PORT), state.get('alias'),
                                state.get('alias_tls', False))
    else:
        raise ValueError('Invalid proxy configuration')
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
    if 'domain' in state:
        # Check HTTP locally without following redirects through public DNS/NAT.
        # ACME issuance can be pending until the router forwards both ports.
        conn = http.client.HTTPConnection(state['address'], state['port'], timeout=3)
        try:
            conn.request('GET', '/users/sign_in', headers={'Host': state['domain']})
            with conn.getresponse() as response:
                return (response.status in (301, 308)
                        and response.getheader('Location') == url(state) + '/users/sign_in'
                        and tcp_open(tls_port(state), state['address']))
        finally:
            conn.close()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    # The upstream monitoring endpoint is restricted to loopback clients.
    # Backend readiness has already been checked directly by the retained runtime.
    # Verify the public web entry point without expanding the monitoring allowlist.
    with opener.open(url(state) + '/users/sign_in', timeout=3) as response:
        return response.status == 200 and response.geturl().startswith(url(state) + '/')


def https_ready(state):
    """Check real TLS and the sign-in page locally, preserving public Host/SNI."""
    domain = state['domain']
    result = subprocess.run(
        ['/usr/bin/curl', '-q', '--noproxy', '*', '--max-time', '5',
         '--connect-to', f"{domain}:443:{state['address']}:{tls_port(state)}",
         '--silent', '--show-error', '--output', '/dev/null',
         '--write-out', '%{http_code}', url(state) + '/users/sign_in'],
        capture_output=True, text=True)
    return result.returncode == 0 and result.stdout == '200'


def alias_ca(root):
    return root / 'home/Library/Application Support/Caddy/pki/authorities/local/root.crt'


def show_endpoint(state, root=None):
    if 'domain' in state:
        print('GitLab HTTPS URL: ' + url(state))
        print('Router TCP forwarding: 80 -> {}:{}, 443 -> {}:{}'.format(
            state['address'], state['port'], state['address'], tls_port(state)))
        if 'alias' in state:
            suffix = '' if state['port'] == 80 else ':' + str(state['port'])
            print('HTTP shortcuts (redirect only): http://' + state['alias'] + suffix
                  + ', http://' + state['address'] + suffix)
        if state.get('alias_tls'):
            print('Local HTTPS alias: https://' + state['alias'])
            if root is not None:
                print('Local CA certificate (public certificate only): ' + str(alias_ca(root)))
            print('Trust the local CA on each client before using the alias; no trust was installed.')
        print('Local trusted HTTPS probe: ' + ('OK' if https_ready(state) else
              'pending or unverified; check ACME/DNS/forwarding and caddy.stderr.log'))
        print('External reachability is not verified by this local probe.')
    else:
        print('LAN GitLab: ' + url(state))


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
            last_probe = 'HTTP response or listener did not match the configured proxy'
            return result
        except (OSError, http.client.HTTPException, urllib.error.URLError) as error:
            last_probe = str(error)
            return False

    try:
        instance.wait_for('Caddy proxy readiness', ready, 45)
    except RuntimeError as error:
        stop_proxy(instance)
        raise RuntimeError(str(error) + '; last LAN probe: ' + last_probe) from error
    except BaseException:
        stop_proxy(instance)
        raise
    show_endpoint(state, instance.root)


def status_proxy(instance):
    state = read_state(instance.root)
    if state:
        print('caddy: ' + instance.job_state('caddy'))
        if instance.job_state('caddy') == 'running':
            show_endpoint(state, instance.root)
        else:
            print('Configured URL: ' + url(state))


def render_gitlab_yaml(instance, script, original, state):
    ruby = shutil.which('ruby', path=instance.runtime_env()['PATH'])
    if not ruby:
        raise RuntimeError('Ruby is required to configure GitLab')
    args = [ruby, str(script), state['address'], str(state['port'])]
    if 'domain' in state:
        args.append(state['domain'])
        if state.get('alias_tls'):
            args.append(state['alias'])
    return subprocess.check_output(args, input=original, env=instance.runtime_env(), cwd=instance.app)


def tcp_open(port, address='127.0.0.1'):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client:
        client.settimeout(0.5)
        return client.connect_ex((address, port)) == 0


def puma_open(instance):
    try:
        return instance.socket_ready('puma.sock')
    except OSError:
        return False


def configure(instance, saved, args, run_saved):
    parser = argparse.ArgumentParser(prog='gitlab configure')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--lan', action='store_true', help='Enable HTTP on a trusted private LAN')
    mode.add_argument('--domain', help='Public DNS hostname for automatic HTTPS')
    parser.add_argument('--address', help='LAN IPv4 address (default: Ethernet/Wi-Fi default route)')
    parser.add_argument('--port', type=int, default=8080, help='Local HTTP listener (default 8080)')
    parser.add_argument('--https-port', type=int, help='Local HTTPS listener (default 8443; domain mode)')
    parser.add_argument('--alias', help='HTTP shortcut in .home or .home.arpa (domain mode)')
    parser.add_argument('--alias-tls', action='store_true', help='Serve the local alias with Caddy internal TLS')
    opts = parser.parse_args(args)
    if opts.alias_tls and not opts.alias:
        parser.error('--alias-tls requires --alias')
    if opts.lan and (opts.https_port is not None or opts.alias is not None or opts.alias_tls):
        parser.error('--https-port and --alias require --domain')
    address = opts.address or lan_address()
    state = (domain_endpoint(address, opts.port, opts.domain,
                             HTTPS_PORT if opts.https_port is None else opts.https_port,
                             opts.alias, opts.alias_tls) if opts.domain is not None
             else endpoint(address, opts.port))
    root = instance.root
    with instance.lock():
        if not instance.marked('initialized') or not instance.marked('assets'):
            raise ValueError('Complete GitLab installation before configuring LAN access')
        previous = read_state(root)
        # Check this address actually belongs to the Mac; don't bind all interfaces.
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind((state['address'], 0))
        # When switching LAN to HTTPS, our own running Caddy may already own
        # the HTTP listener. Only exempt endpoints belonging to that service.
        occupied = listeners(previous) if previous and instance.loaded('caddy') else set()
        for address, port in sorted(listeners(state) - occupied):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                try:
                    probe.bind((address, port))
                except OSError as error:
                    raise RuntimeError(f'Cannot bind {address}:{port}; no configuration changed: {error}') from error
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
