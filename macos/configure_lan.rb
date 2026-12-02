# frozen_string_literal: true

require 'yaml'
require 'ipaddr'

address, port, domain = ARGV
abort 'Expected a private IPv4 address and HTTP listener port' unless address && port
ip = IPAddr.new(address)
networks = %w[10.0.0.0/8 172.16.0.0/12 192.168.0.0/16].map { |n| IPAddr.new(n) }
port = Integer(port)
abort 'Invalid LAN endpoint' unless ip.ipv4? && networks.any? { |n| n.include?(ip) } && ((1024..65535).cover?(port) || (domain && port == 80))

config = YAML.safe_load($stdin.read, aliases: true)
gitlab = config.fetch('production').fetch('gitlab')
if domain
  labels = domain.split('.', -1)
  abort 'Invalid public hostname' unless domain.length <= 253 && labels.length >= 2 &&
    labels.all? { |label| label.match?(/\A[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\z/) } &&
    labels.last.match?(/[a-z]/) &&
    !%w[localhost local home internal test invalid example onion].include?(labels.last) &&
    !domain.end_with?('.home.arpa')
end
host = domain || address
scheme = domain ? 'https' : 'http'
public_port = domain ? 443 : port
gitlab['host'] = host
gitlab['port'] = public_port
gitlab['https'] = !domain.nil?
gitlab['protocol'] = scheme if gitlab.key?('protocol')
gitlab['allowed_hosts'] = (Array(gitlab['allowed_hosts']) + ['127.0.0.1', 'localhost', host]).uniq
if gitlab['action_cable_allowed_origins']
  origin = domain ? "https://#{domain}" : "http://#{address}:#{port}"
  gitlab['action_cable_allowed_origins'] =
    (Array(gitlab['action_cable_allowed_origins']) + [origin]).uniq
end
# Internal Shell, Gitaly and Workhorse addresses remain on loopback.
$stdout.write(YAML.dump(config))
