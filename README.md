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

HTTP exposes credentials and traffic to the local network. Use only on a trusted LAN, do not forward this port from the internet, and do not use it for production. Use the domain configuration below for HTTPS. Switching back with `gitlab configure --lan` restores an HTTP-only proxy; remove public forwarding rules first. If a setup fails after configuration is written, inspect the service logs and the saved configuration backup before making further changes.

## Experimental domain HTTPS

Prefer a VPN or private tunnel until the native port has passed full integration and security testing. If you choose public access, first install current security updates, disable public sign-ups, use strong unique passwords and MFA, isolate the server network, and verify backups. Do not enable router remote administration.

```sh
gitlab configure --domain gitlab.example.com
gitlab status
```

Use your own public DNS or DDNS hostname. The command sets the canonical URL to HTTPS on port 443 and replaces the previous LAN HTTP proxy with a domain-only Caddy configuration. Caddy runs without root on the Mac's selected LAN IPv4 address, on HTTP port 8080 and HTTPS port 8443. Reserve that address in DHCP. For automatic certificate issuance, public DNS must point at your router's public IP and the router must forward TCP 80 to the Mac's port 8080 and TCP 443 to port 8443. Do not forward Workhorse, database, SSH, or management ports. An existing WAN IPv6 record also needs a working, appropriately restricted IPv6 deployment; remove stale AAAA records.

Startup checks the local HTTP redirect and HTTPS listener without waiting for ACME issuance. `gitlab status` separately attempts a trusted TLS/sign-in check directly against the LAN address, with the public hostname and port preserved. A pending check does not prove external reachability. Inspect `logs/caddy.stderr.log` if certificate issuance fails. Test the canonical HTTPS URL from a separate network, such as a mobile phone with Wi-Fi off. LAN use of the canonical URL requires working NAT loopback or equivalent routing to the translated HTTPS port. No plain HTTP GitLab access is provided in domain mode.

### Direct LAN HTTPS and a short HTTP alias

On macOS systems where binding the standard ports without root is permitted, use:

```sh
gitlab configure --domain gitlab.example.com --port 80 --https-port 443 --alias gitlab.home
```

The installer checks that both new listeners can be bound before changing the configuration. If binding fails, retain the previous ports; do not run the installer as root. The default ports remain 8080 and 8443 for backwards compatibility.

Set router TCP forwarding to 80 -> 80 and 443 -> 443 on the server's reserved LAN IPv4 address. Allow TCP 80 and 443 from trusted client networks to the server. In local DNS, resolve both the canonical public hostname and `gitlab.home` to that private address. Keep public DNS pointing to the public IP. Local clients then reach Caddy directly using the existing trusted certificate and canonical hostname, with no NAT reflection required. The alias and plain HTTP IP address are redirect-only; use `http://gitlab.home`, not `https://gitlab.home`. The alias does not receive a certificate and GitLab's canonical URL and internal service endpoints remain unchanged. The recommended standards-based local DNS suffix is `.home.arpa`; `--alias gitlab.home.arpa` is also supported. Leave the old router forwarding and DNS settings in place until the new listener configuration succeeds.

### Optional local HTTPS alias

```sh
gitlab configure --domain gitlab.example.com --port 8080 --https-port 8443 --alias gitlab.home --alias-tls
```

The alias now serves GitLab using Caddy's internal CA, independently of the public certificate. HTTP requests for the alias redirect to its own HTTPS URL. The alias HTTPS site accepts private source addresses only; do not rely on this as a replacement for router ACLs (source NAT can change the apparent source). No CA is installed automatically. The public certificate and canonical GitLab URL are unchanged; GitLab may still emit canonical-domain links or redirects. This is experimental dual-host access, not a second canonical GitLab URL.

Use existing destination-IP-restricted local port translation, or a direct connection on the configured HTTPS port for testing. Do not create unrestricted LAN DNAT rules. Local DNS must map the alias to the server LAN IP. No router changes are needed if these settings already work.

Copy only the public root certificate from the server, never its private keys:

```
~/.gitlab/home/Library/Application Support/Caddy/pki/authorities/local/root.crt
```

Verify the certificate fingerprint on the server and client with `openssl x509 -in root.crt -noout -fingerprint -sha256` using the actual file path. On a client, Git can trust the certificate specifically for the alias using `git config --global http.https://gitlab.home/.sslCAInfo /absolute/path/to/root.crt` (requires a Git TLS backend supporting CA files). Alternatively import the verified root into the client's trust store. Never disable TLS verification. Trusting a root system-wide allows it to authenticate other names as well; keep the CA private keys protected. Browser trust is separate on some clients.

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

### Configure the commits and repository files API request size

For a private instance used with large repositories or AI tools, opt in to a larger request body limit:

```sh
gitlab configure --api-max-request-mib 1024
gitlab restart
```

This sets GitLab's `GITLAB_COMMITS_MAX_REQUEST_SIZE_BYTES` in the instance-local Puma configuration, without changing the retained installer fingerprint, rebuilding GitLab, or modifying repository data. It works with existing instances after updating the Homebrew launcher. The setting persists across service restarts; the command is idempotent. Use the same command with `300` to return to the upstream default size and restart again. The supported range is 1–1024 MiB.

This is a request size, not a raw file size: JSON or Base64 encoding adds overhead. The separate large-request rate limits and external connector limits are unchanged. Large concurrent uploads can exhaust RAM or temporary storage; prefer Git pushes for very large files. See [GitLab's commits and files API limits](https://docs.gitlab.com/administration/instance_limits/#commits-and-files-api-limits).

### Configure large-file API rate limits

GitLab separately throttles large blob/file reads and large commit/file writes. The included source patch preserves upstream defaults unless the optional AI profile is configured.

```sh
gitlab stop
gitlab configure --api-rate-profile ai
gitlab configure --api-max-request-mib 1024
gitlab start
```

| Limit | Default | AI |
| --- | --- | --- |
| Large blob threshold | 10 MiB | 1024 MiB |
| Large blob requests per minute (per project) | 5 | 300 |
| Large commit request threshold | 20 MiB | 1024 MiB |
| Large commit requests per 30 seconds (per user) | 3 | 60 |

The example sets a separate 1024 MiB (1 GiB) request body cap. Base64 and JSON overhead mean that a full 1 GiB binary asset cannot be written in a single Base64-encoded API request under this cap. Concurrent requests and JSON parsing can consume several times the file size in memory. Keep general API rate limits enabled for untrusted clients; requests below the large-file thresholds are not subject to these special throttles. Prefer Git LFS and ordinary Git pushes for large binary assets, such as Unity HDRP textures.

New installations stage the patch automatically; existing installations need the updated Homebrew launcher and must be stopped. The launcher checks that the retained source pin and installed VERSION/REVISION match the package, then checks that the patch applies cleanly (or is already applied) before changing source files. It does not change the retained installer or repository data. A mismatch is an error, not an invitation to force-apply the patch.

To restore upstream rate values, stop GitLab, run `gitlab configure --api-rate-profile default`, and start it again. The maximum request size is configured separately. The AI profile increases the project-wide large-blob quota, including requests from unauthenticated clients where public repositories permit access. Retain general rate limits for untrusted traffic and monitor memory and storage; this profile is intended for trusted private servers. External connector limits are unaffected.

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
