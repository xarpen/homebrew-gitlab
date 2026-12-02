import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from lan_proxy import (caddyfile, domain_endpoint, endpoint, https_ready, listeners,
                       proxy_ready, read_state, render_gitlab_yaml, url)

ROOT = Path(__file__).resolve().parents[1]


class LanProxyTests(unittest.TestCase):
    def test_private_endpoint(self):
        state = endpoint('192.168.8.100', 8080)
        self.assertEqual(url(state), 'http://192.168.8.100:8080')
        for address in ('127.0.0.1', '0.0.0.0', '8.8.8.8', '100.64.0.1', '::1'):
            with self.assertRaises(ValueError):
                endpoint(address, 8080)
        for port in (80, 0, 65536, '8080', True):
            with self.assertRaises(ValueError):
                endpoint('10.0.0.1', port)

    def test_probe_uses_public_sign_in_not_monitoring_endpoint(self):
        state = endpoint('192.168.8.100', 8080)
        with patch('lan_proxy.urllib.request.build_opener') as opener:
            response = opener.return_value.open.return_value.__enter__.return_value
            response.status = 200
            response.geturl.return_value = url(state) + '/users/sign_in'
            self.assertTrue(proxy_ready(state))
            opener.return_value.open.assert_called_once_with(
                url(state) + '/users/sign_in', timeout=3)
            response.geturl.return_value = 'http://127.0.0.1:8929/users/sign_in'
            self.assertFalse(proxy_ready(state))

    def test_domain_config(self):
        state = domain_endpoint('192.168.8.100', 8080, 'Example.COM')
        self.assertEqual(url(state), 'https://example.com')
        self.assertEqual(listeners(state), {('192.168.8.100', 8080), ('192.168.8.100', 8443)})
        text = caddyfile(state)
        for line in ('http_port 8080', 'https_port 8443', 'default_bind 192.168.8.100',
                     'example.com {', 'http://example.com {', 'redir https://example.com{uri} permanent',
                     'reverse_proxy 127.0.0.1:8929', 'admin off'):
            self.assertIn(line, text)
        self.assertNotIn('auto_https off', text)
        for domain in ('https://example.com', 'example.com:443', '*.example.com',
                       '127.0.0.1', 'localhost', 'host.local', 'a..com', 'x.com\nadmin off'):
            with self.assertRaises(ValueError):
                domain_endpoint('192.168.8.100', 8080, domain)
        with self.assertRaises(ValueError):
            domain_endpoint('192.168.8.100', 8443, 'example.com')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'lan.json').write_text(json.dumps(state))
            (root / 'Caddyfile').write_text(text)
            self.assertEqual(read_state(root), state)

    def test_standard_ports_and_local_alias(self):
        address = '192.168.8.100'
        state = domain_endpoint(address, 80, 'example.com', 443, 'GitLab.Home')
        self.assertEqual(state, {'address': address, 'port': 80, 'domain': 'example.com',
                                 'https_port': 443, 'alias': 'gitlab.home'})
        self.assertEqual(url(state), 'https://example.com')
        self.assertEqual(listeners(state), {(address, 80), (address, 443)})
        text = caddyfile(state)
        self.assertIn('http_port 80\n', text)
        self.assertIn('https_port 443\n', text)
        self.assertIn('http://example.com, http://gitlab.home, http://192.168.8.100 {', text)
        self.assertIn('redir https://example.com{uri} permanent', text)
        for alias in ('https://gitlab.home', '*.home', 'gitlab.home:80', 'gitlab.com',
                      'gitlab..home', 'gitlab.home\nadmin off'):
            with self.assertRaises(ValueError):
                domain_endpoint(address, 80, 'example.com', 443, alias)
        for port in (0, 80, 65536, True, '443'):
            with self.assertRaises(ValueError):
                domain_endpoint(address, 80, 'example.com', port, 'gitlab.home')
        with self.assertRaises(ValueError):
            domain_endpoint(address, 8080, 'gitlab.home')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'lan.json').write_text(json.dumps(state))
            (root / 'Caddyfile').write_text(text)
            self.assertEqual(read_state(root), state)
        with patch('lan_proxy.subprocess.run') as run:
            run.return_value.returncode = 0
            run.return_value.stdout = '200'
            self.assertTrue(https_ready(state))
            self.assertIn('example.com:443:192.168.8.100:443', run.call_args.args[0])

    def test_local_tls_alias(self):
        state = domain_endpoint('192.168.8.100', 8080, 'example.com', 8443,
                                'gitlab.home', True)
        text = caddyfile(state)
        self.assertIn('skip_install_trust', text)
        self.assertIn('gitlab.home {\n\ttls internal', text)
        self.assertIn('@private remote_ip private_ranges', text)
        self.assertIn('respond 403', text)
        self.assertIn('http://gitlab.home {\n\tredir https://gitlab.home{uri}', text)
        self.assertIn('example.com {\n\treverse_proxy', text)
        self.assertEqual(url(state), 'https://example.com')
        with self.assertRaises(ValueError):
            domain_endpoint('192.168.8.100', 8080, 'example.com', alias_tls=True)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'lan.json').write_text(json.dumps(state))
            (root / 'Caddyfile').write_text(text)
            self.assertEqual(read_state(root), state)

    def test_domain_ready_before_certificate(self):
        state = domain_endpoint('192.168.8.100', 8080, 'example.com')
        with patch('lan_proxy.http.client.HTTPConnection') as connection, \
             patch('lan_proxy.tcp_open', return_value=True):
            response = connection.return_value.getresponse.return_value.__enter__.return_value
            response.status = 308
            response.getheader.return_value = 'https://example.com/users/sign_in'
            self.assertTrue(proxy_ready(state))
            connection.return_value.request.assert_called_once_with(
                'GET', '/users/sign_in', headers={'Host': 'example.com'})
            response.getheader.return_value = 'https://example.com:8443/users/sign_in'
            self.assertFalse(proxy_ready(state))
        with patch('lan_proxy.subprocess.run') as run:
            run.return_value.returncode = 0
            run.return_value.stdout = '200'
            self.assertTrue(https_ready(state))
            args = run.call_args.args[0]
            self.assertIn('example.com:443:192.168.8.100:8443', args)
            self.assertNotIn('--insecure', args)
            run.return_value.returncode = 60
            self.assertFalse(https_ready(state))

    def test_config_and_state(self):
        state = endpoint('172.16.5.10', 8080)
        text = caddyfile(state)
        self.assertIn('bind 172.16.5.10', text)
        self.assertIn('reverse_proxy 127.0.0.1:8929', text)
        self.assertIn('admin off', text)
        self.assertIn('auto_https off', text)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertIsNone(read_state(root))
            (root / 'lan.json').write_text(json.dumps(state))
            (root / 'Caddyfile').write_text(text)
            self.assertEqual(read_state(root), state)
            (root / 'Caddyfile').write_text('changed')
            with self.assertRaisesRegex(ValueError, 'differs'):
                read_state(root)

    def test_yaml_preserves_other_settings(self):
        original = b'''production:
  gitlab:
    host: 127.0.0.1
    port: 8929
    https: false
    allowed_hosts: [localhost, example.test]
    action_cable_allowed_origins: [http://example.test]
  repositories:
    storages:
      default:
        gitaly_address: unix:/private/run/gitaly.sock
'''
        instance = Mock()
        instance.runtime_env.return_value = dict(os.environ)
        instance.app = str(ROOT)
        updated = render_gitlab_yaml(instance, ROOT / 'configure_lan.rb', original,
                                     endpoint('192.168.8.100', 8080))
        value = json.loads(subprocess.check_output(
            ['ruby', '-ryaml', '-rjson', '-e', 'puts JSON.dump(YAML.safe_load(STDIN.read))'],
            input=updated))['production']
        self.assertEqual(value['gitlab']['host'], '192.168.8.100')
        self.assertEqual(value['gitlab']['port'], 8080)
        self.assertFalse(value['gitlab']['https'])
        self.assertIn('example.test', value['gitlab']['allowed_hosts'])
        self.assertIn('127.0.0.1', value['gitlab']['allowed_hosts'])
        self.assertIn('192.168.8.100', value['gitlab']['allowed_hosts'])
        self.assertIn('http://192.168.8.100:8080', value['gitlab']['action_cable_allowed_origins'])
        self.assertEqual(value['repositories']['storages']['default']['gitaly_address'],
                         'unix:/private/run/gitaly.sock')
        https = render_gitlab_yaml(instance, ROOT / 'configure_lan.rb', updated,
                                   domain_endpoint('192.168.8.100', 80, 'example.com', 443, 'gitlab.home'))
        secure = json.loads(subprocess.check_output(
            ['ruby', '-ryaml', '-rjson', '-e', 'puts JSON.dump(YAML.safe_load(STDIN.read))'],
            input=https))['production']
        self.assertEqual(secure['gitlab']['host'], 'example.com')
        self.assertEqual(secure['gitlab']['port'], 443)
        self.assertTrue(secure['gitlab']['https'])
        self.assertIn('example.com', secure['gitlab']['allowed_hosts'])
        self.assertIn('https://example.com', secure['gitlab']['action_cable_allowed_origins'])
        self.assertEqual(secure['repositories'], value['repositories'])
        local_tls = render_gitlab_yaml(instance, ROOT / 'configure_lan.rb', https,
                                      domain_endpoint('192.168.8.100', 8080, 'example.com', 8443,
                                                      'gitlab.home', True))
        local = json.loads(subprocess.check_output(
            ['ruby', '-ryaml', '-rjson', '-e', 'puts JSON.dump(YAML.safe_load(STDIN.read))'],
            input=local_tls))['production']
        self.assertEqual(local['gitlab']['host'], 'example.com')
        self.assertIn('gitlab.home', local['gitlab']['allowed_hosts'])
        self.assertIn('https://gitlab.home', local['gitlab']['action_cable_allowed_origins'])


if __name__ == '__main__':
    unittest.main()
