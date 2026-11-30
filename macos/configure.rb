# frozen_string_literal: true

# Adapt the shipped example configuration, not a parallel implementation.
require 'yaml'
require 'json'
require 'fileutils'
require 'securerandom'
require 'etc'

root, user, git, port = ARGV
abort 'usage: configure.rb INSTANCE USER GIT HTTP_PORT' unless port
app = File.join(root, 'app')
run = File.join(root, 'run')
home = File.join(root, 'home')
state = File.join(root, 'data')
url = "http://127.0.0.1:#{port}"

def write_new(path, text)
  File.open(path, File::WRONLY | File::CREAT | File::EXCL, 0o600) { |f| f.write(text) }
end

def example(app, name)
  YAML.safe_load_file(File.join(app, 'config', "#{name}.example"), aliases: true).fetch('production')
end

def yaml_file(app, name, production)
  write_new(File.join(app, 'config', name), YAML.dump('production' => production))
end

config = example(app, 'gitlab.yml')
config.fetch('gitlab').merge!(
  'host' => '127.0.0.1', 'port' => Integer(port), 'https' => false,
  'user' => user, 'user_home' => home, 'ssh_user' => user,
  'email_enabled' => false, 'allowed_hosts' => ['127.0.0.1', 'localhost']
)
config.fetch('gitlab_shell').merge!(
  'path' => File.join(root, 'shell'),
  'authorized_keys_file' => File.join(home, '.ssh', 'authorized_keys'),
  'secret_file' => File.join(app, '.gitlab_shell_secret'),
  'owner_group' => Etc.getgrgid(Etc.getpwnam(user).gid).name
)
config.fetch('repositories').fetch('storages').fetch('default')['gitaly_address'] = "unix:#{run}/gitaly.sock"
config.fetch('git')['bin_path'] = git
config.fetch('backup')['path'] = File.join(state, 'backups')
config.fetch('backup')['gitaly_backup_path'] = File.join(root, 'gitaly', '_build', 'bin', 'gitaly-backup')
(config['shared'] ||= {})['path'] = File.join(state, 'shared')
config.fetch('uploads')['storage_path'] = File.join(state, 'public')
config.fetch('artifacts')['path'] = File.join(state, 'shared', 'artifacts')
config.fetch('lfs')['storage_path'] = File.join(state, 'shared', 'lfs-objects')
config.fetch('packages')['storage_path'] = File.join(state, 'shared', 'packages')
%w[pages registry gitlab_kas].each { |key| (config[key] ||= {})['enabled'] = false }
yaml_file(app, 'gitlab.yml', config)

db = { 'adapter' => 'postgresql', 'encoding' => 'unicode', 'database' => 'gitlabhq_production',
       'username' => user, 'host' => run, 'port' => 15432 }
yaml_file(app, 'database.yml', 'main' => db, 'ci' => db.merge('database_tasks' => false))
redis = "unix:#{run}/redis.sock"
yaml_file(app, 'resque.yml', { 'url' => redis })
# redis.yml uses per-store mappings; resque.yml is the fallback.
yaml_file(app, 'redis.yml', { 'workhorse' => { 'url' => redis } })
yaml_file(app, 'cable.yml', { 'adapter' => 'redis', 'url' => redis, 'channel_prefix' => 'gitlab_production' })

# Preserve upstream Puma lifecycle hooks and logging; just adapt paths and size.
puma = File.read(File.join(app, 'config', 'puma.rb.example'))
puma = puma.gsub('/home/git/gitlab', app)
puma = puma.sub(/^workers 3$/, 'workers 2')
puma = puma.sub('set_puma_worker_count(3)', 'set_puma_worker_count(2)')
puma = puma.sub(/^threads 1, 16$/, 'threads 1, 8')
# The socket must be short enough for Darwin's sockaddr_un.
puma = puma.sub("unix://#{app}/tmp/sockets/gitlab.socket", "unix://#{run}/puma.sock")
write_new(File.join(app, 'config', 'puma.rb'), puma)

# GitLab generates its Rails secrets on first initialization.
write_new(File.join(app, 'config', 'secrets.yml'), File.read(File.join(app, 'config', 'secrets.yml.example')))
write_new(File.join(app, '.gitlab_shell_secret'), SecureRandom.hex(32) + "\n")
write_new(File.join(app, '.gitlab_workhorse_secret'), SecureRandom.base64(32) + "\n")

FileUtils.mkdir_p(File.join(home, '.ssh'), mode: 0o700)
uploads = File.join(state, 'public', 'uploads')
FileUtils.mkdir_p(File.join(uploads, 'tmp'), mode: 0o700)
File.chmod(0o700, uploads, File.join(uploads, 'tmp'))
# GitLab's upstream diagnostic resolves Rails.root/public/uploads even when
# uploads.storage_path points elsewhere. Keep a single directory, not two.
FileUtils.mkdir_p(File.join(app, 'public'))
File.symlink('../../data/public/uploads', File.join(app, 'public', 'uploads'))
%w[log tmp/pids tmp/sockets/private builds].each { |p| FileUtils.mkdir_p(File.join(app, p)) }

# Gitaly's generator in lib/gitlab/setup_helper.rb uses these local settings.
quote = ->(s) { JSON.generate(s) }
gitaly = [
  "socket_path = #{quote.call("#{run}/gitaly.sock")}",
  "runtime_dir = #{quote.call("#{run}/gitaly")}",
  "bin_dir = #{quote.call("#{root}/gitaly/_build/bin")}",
  "",
  "[[storage]]",
  'name = "default"',
  "path = #{quote.call("#{state}/repositories")}",
  "",
  "[gitlab-shell]",
  "dir = #{quote.call("#{root}/shell")}",
  "",
  "[gitlab]",
  "url = #{quote.call(url)}",
  "",
  "[logging]",
  "dir = #{quote.call("#{root}/logs")}",
  ""
].join("\n")
write_new(File.join(root, 'gitaly.toml'), gitaly)
shell = { 'user' => user, 'gitlab_url' => "#{url}/",
          'auth_file' => File.join(home, '.ssh', 'authorized_keys'),
          'secret_file' => File.join(app, '.gitlab_shell_secret'),
          'log_file' => File.join(root, 'logs', 'gitlab-shell.log'),
          'log_level' => 'INFO', 'audit_usernames' => false }
write_new(File.join(root, 'shell.yml'), YAML.dump(shell))
write_new(File.join(root, 'workhorse.toml'), "[redis]\nURL = #{quote.call("unix://#{run}/redis.sock")}\n")
write_new(File.join(root, 'redis.conf'), [
  'port 0', "unixsocket #{run}/redis.sock", 'unixsocketperm 700',
  "dir #{state}/redis", 'daemonize no', 'appendonly yes', 'protected-mode yes', ''
].join("\n"))
