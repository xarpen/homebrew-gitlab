# GitLab for macOS

Native GitLab Community Edition source installer for Intel Macs running macOS Sequoia 15. No Docker, virtual machines, or downstream GitLab fork.

**Experimental.** GitLab 19.6.2 has been built, initialized and started successfully on an Intel Mac. The built-in checks for GitLab Shell, Gitaly, Sidekiq and database migrations passed. Repository operations, repeatable installation, restart reliability and backup restoration still need end-to-end validation. Use a private test instance, not production data.

## Install

Requires Intel Homebrew, Xcode Command Line Tools, macOS 15 and ample free disk space (80 GB recommended).

```sh
brew install --HEAD xarpen/gitlab/gitlab
brew bundle --no-upgrade --file="$(brew --prefix xarpen/gitlab/gitlab)/libexec/macos/Brewfile"
gitlab doctor
gitlab install
```

Run from a logged-in macOS GUI session. The formula installs the source installer; the last command downloads the pinned GitLab sources, builds the components, initializes PostgreSQL, compiles the frontend and starts the services.

Open http://127.0.0.1:8929 and sign in as `root`. The initial password is in `~/.gitlab/initial-root-password`; keep it private.

Homebrew's `gitlab-gem` also installs a `gitlab` command and conflicts with this formula. If necessary, unlink it with `brew unlink gitlab-gem` before installing. It is a separate API client, not this server.

## Optional LAN access

For a new Homebrew installation, request the optional Caddy dependency:

```sh
brew install --HEAD --with-caddy xarpen/gitlab/gitlab
```

For an existing installation, update the installer as below and run:

```sh
brew install caddy
gitlab configure --lan
```

This detects the private IPv4 address of the default Ethernet/Wi-Fi interface, updates the canonical GitLab URL and allowed hosts, and generates an instance-local Caddyfile. It reloads the web services without rebuilding GitLab or stopping the database when it is running. It starts the existing server if it was stopped. The previous configuration is retained in a private `lan-backup-*` directory.

Open the printed LAN URL (HTTP on port 8080 by default). To choose an address or port explicitly, use `gitlab configure --lan --address 192.168.8.100 --port 8080` with the Mac's actual address. Reserve a stable IP in your router. Workhorse remains on 127.0.0.1:8929; Caddy binds only the selected IPv4 address. The Caddy admin API and automatic HTTPS are disabled for this HTTP-only configuration. Caddy is managed by the instance launcher alongside the other services, not by `brew services`. Use the installed `gitlab` command for start, stop, restart and status.

HTTP exposes credentials and traffic to the local network. Use only on a trusted LAN, do not forward this port from the internet, and do not use it for production. Public HTTPS and disabling/reverting managed LAN configuration are not yet automated. If a setup fails after configuration is written, inspect the service logs and the saved configuration backup before making further changes.

## Manage

```sh
gitlab status
gitlab start
gitlab stop
gitlab restart
gitlab check
gitlab backup
```

Use `gitlab resume` to continue a failed installation. Completed build stages are retained; database setup will not automatically reset existing data.

New instances use `~/.gitlab`. Existing `~/.gitlab-native` installations are detected automatically and use their original saved installer after fingerprint verification. If both paths exist, explicitly select one, e.g. `gitlab --instance ~/.gitlab-native status`. Do not rename an existing instance directory: its configuration contains absolute paths.

Logs are in the instance's `logs/` directory. Use `gitlab report` for a metadata-only support report. Redact logs before sharing and never share passwords, configuration secrets, or private data.

## Update the installer

```sh
brew update
brew upgrade --fetch-HEAD xarpen/gitlab/gitlab
gitlab version
```

The formula was renamed from `gitlab-native` to `gitlab`; Homebrew's rename metadata handles package migration. The old command remains a compatibility alias. Updating the formula does not upgrade or rebuild an existing GitLab server.

Use `gitlab plan-upgrade 19.6.2` to inspect the advisory upgrade path. In-place application upgrades and backup restoration are not supported yet. Verify the official upgrade documentation before any migration.

## Development

```sh
git clone https://github.com/xarpen/homebrew-gitlab.git
cd homebrew-gitlab
./macos/verify.sh
./gitlab --help
```

`Formula/gitlab.rb` packages the launcher and installer. `gitlab` selects the instance; `macos/gitlab` manages its build and services. `macos/upstream.json` pins GitLab FOSS, Gitaly and GitLab Shell to exact release commits. Sources are fetched from GitLab.com and verified before applying the optional patch series. The installer has a separate SHA-256 fingerprint. Update source pins, cached upgrade paths and relevant tests together, without rebasing GitLab history.

For staged installation use `gitlab prepare`, `gitlab build` (or `--component workhorse|shell|gitaly|gems|yarn`), `gitlab init`, `gitlab assets` and `gitlab start`. For a separate test use a short, nonexistent path with `--instance` on every command and stop the other instance before using port 8929.

The preflight requires patched Ruby 3.4.12+ (3.4), Go 1.26.10+ or 1.27.3+, Node 22.23+ (22), Git 2.51+, Yarn 1.22.x and PostgreSQL 17. Do not bypass these checks if compatible Intel Homebrew dependencies are unavailable.

Portable CI tests source pins, configuration, fingerprints, recovery, and launcher compatibility. Optional jobs exercise actual upstream templates, Workhorse compilation and Homebrew packaging.

## Platform notes

- PostgreSQL listens only on a private Unix socket; Workhorse listens only on loopback. Optional Caddy LAN access is explicitly enabled.
- User LaunchAgents require a logged-in GUI session. Upstream systemd/SysV diagnostics are not applicable on macOS.
- GitLab Shell is built without CGO/GSSAPI; Kerberos authentication is unavailable. System SSH is not configured.
- PostgreSQL uses `LC_ALL=C` and `max_locks_per_transaction=512` for the large schema import.
- No production LaunchDaemons, TLS, KAS, Pages or container registry.
- Historical, narrowly scoped recovery scripts in `macos/repair_*.py` are for older failed installations only. Never run them on a functioning instance or manually remove initialization markers.

See the [upstream self-compiled installation guide](https://docs.gitlab.com/install/self_compiled/) and [previous experimental port](https://github.com/xarpen/gitlab-macos).
