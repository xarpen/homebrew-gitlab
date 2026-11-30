# frozen_string_literal: true
require 'tmpdir'
require 'fileutils'
require 'yaml'
require 'etc'
require 'rbconfig'
require 'open3'
require 'base64'

# Pass a repository root to test its actual shipped templates, or run the
# self-contained fixture to exercise the generator independently of GitLab.
source = ARGV[0]
script = File.expand_path('../configure.rb', __dir__)
script = File.expand_path('configure.rb', __dir__) unless File.file?(script)

def assert(condition, message)
  raise message unless condition
end

Dir.mktmpdir('gl-native-config-') do |root|
  app = File.join(root, 'app')
  config = File.join(app, 'config')
  FileUtils.mkdir_p(config)
  if source
    %w[gitlab.yml.example puma.rb.example secrets.yml.example].each do |file|
      FileUtils.cp(File.join(source, 'config', file), config)
    end
  else
    File.write(File.join(config, 'gitlab.yml.example'), <<~YAML)
      production: &base
        gitlab: {host: localhost, port: 80}
        gitlab_shell: {path: /home/git/gitlab-shell/}
        repositories:
          storages:
            default: {gitaly_address: 'unix:/home/git/gitlab/tmp/sockets/private/gitaly.socket'}
        git: {bin_path: /usr/bin/git}
        backup: {path: tmp/backups}
        shared:
          # Only a commented example path; YAML parses this as nil.
        uploads: {object_store: {enabled: false}}
        artifacts: {enabled: true}
        lfs: {enabled: true}
        packages: {enabled: true}
        pages: {enabled: false}
        registry:
        gitlab_kas:
      staging:
        <<: *base
    YAML
    File.write(File.join(config, 'puma.rb.example'), "bind 'unix:///home/git/gitlab/tmp/sockets/gitlab.socket'\nworkers 3\nthreads 1, 16\n")
    File.write(File.join(config, 'secrets.yml.example'), "production:\n  # db_key_base:\n")
  end
  user = Etc.getpwuid(Process.uid).name
  args = [RbConfig.ruby, script, root, user, '/usr/bin/git', '8929']
  out, err, status = Open3.capture3(*args)
  assert(status.success?, "configuration failed: #{out}#{err}")
  prod = YAML.safe_load_file(File.join(config, 'gitlab.yml'), aliases: true).fetch('production')
  assert(prod.dig('gitlab', 'host') == '127.0.0.1', 'unexpected listener')
  assert(prod.dig('shared', 'path') == File.join(root, 'data/shared'), 'nil shared mapping not handled')
  assert(prod.dig('gitlab_shell', 'authorized_keys_file') == File.join(root, 'home/.ssh/authorized_keys'), 'unsafe SSH path')
  uploads = File.join(root, 'data/public/uploads')
  public_uploads = File.join(app, 'public/uploads')
  assert(prod.dig('uploads', 'storage_path') == File.join(root, 'data/public'), 'unexpected uploads storage')
  assert(File.symlink?(public_uploads) && File.realpath(public_uploads) == File.realpath(uploads), 'uploads link must target private storage')
  assert((File.stat(public_uploads).mode & 0o777) == 0o700, 'uploads permissions')
  assert((File.stat(File.join(public_uploads, 'tmp')).mode & 0o777) == 0o700, 'tmp uploads permissions')
  db = YAML.safe_load_file(File.join(config, 'database.yml')).fetch('production')
  assert(db.dig('main', 'host') == File.join(root, 'run'), 'unsafe PostgreSQL host')
  assert(db.dig('ci', 'database_tasks') == false, 'CI database setup must be disabled')
  assert(File.read(File.join(root, 'workhorse.toml')).include?("unix://#{root}/run/redis.sock"), 'bad Workhorse Redis URI')
  assert(File.read(File.join(config, 'puma.rb')).include?("unix://#{root}/run/puma.sock"), 'bad Puma socket')
  secret = File.join(app, '.gitlab_workhorse_secret')
  assert(Base64.strict_decode64(File.read(secret).strip).bytesize == 32, 'invalid Workhorse secret')
  assert((File.stat(secret).mode & 0o777) == 0o600, 'secret permissions')
  before = File.read(secret)
  _, _, again = Open3.capture3(*args)
  assert(!again.success?, 'configuration must refuse to overwrite existing files')
  assert(File.read(secret) == before, 'secret unexpectedly changed')
  puts 'Configuration generation, isolation, secret permissions and overwrite guard passed.'
end
