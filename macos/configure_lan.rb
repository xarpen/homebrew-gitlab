# frozen_string_literal: true

require 'yaml'
require 'ipaddr'

address, port = ARGV
abort 'Expected a private IPv4 address and unprivileged port' unless address && port
ip = IPAddr.new(address)
networks = %w[10.0.0.0/8 172.16.0.0/12 192.168.0.0/16].map { |n| IPAddr.new(n) }
port = Integer(port)
abort 'Invalid LAN endpoint' unless ip.ipv4? && networks.any? { |n| n.include?(ip) } && (1024..65535).cover?(port)

config = YAML.safe_load($stdin.read, aliases: true)
gitlab = config.fetch('production').fetch('gitlab')
# This operation intentionally selects HTTP for a trusted LAN, not public HTTPS.
gitlab['host'] = address
gitlab['port'] = port
gitlab['https'] = false
gitlab['allowed_hosts'] = (Array(gitlab['allowed_hosts']) + ['127.0.0.1', 'localhost', address]).uniq
if gitlab['action_cable_allowed_origins']
  gitlab['action_cable_allowed_origins'] =
    (Array(gitlab['action_cable_allowed_origins']) + ["http://#{address}:#{port}"]).uniq
end
# Internal Shell, Gitaly and Workhorse addresses remain on loopback.
$stdout.write(YAML.dump(config))
