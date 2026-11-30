# homebrew-gitlab

Experimental native GitLab Community Edition source installer for Intel macOS Sequoia 15.x. No Docker, virtual machines or GitLab fork. This repository contains only the tap, source lock, macOS integration, tests and optional patches.

**Not production-ready.** Full native compilation, startup, Git operations and backup/restore have not been validated. This package installs the installer, not a compiled GitLab server. Use a disposable local instance only.

## Source and maintenance

The initial target is GitLab FOSS [v19.6.2](https://gitlab.com/gitlab-org/gitlab-foss/-/tags/v19.6.2).
`macos/upstream.json` pins the release tag and the exact peeled commit of GitLab, Gitaly and GitLab Shell. Preparation fetches GitLab directly from GitLab.com, validates the tag's commit and version manifests, and exports only that tree. GitLab history is not copied into this repo. Patches listed in `patches/series` are applied in order; currently the list is empty. Installer files have a separate SHA-256 fingerprint; a configured instance is not automatically migrated to new source.

Update the upstream lock, cached upgrade path and any necessary patches/tests in one ordinary commit. No downstream rebase of GitLab history is required. Keep the verified source pin and toolchain requirements synchronized.

## Install with Homebrew

Requires an Intel Mac running macOS 15, Xcode Command Line Tools, an Intel-compatible Homebrew, and ample free disk space (80 GB recommended for source, toolchain caches, gems and frontend).

```sh
brew tap xarpen/gitlab
brew install --HEAD xarpen/gitlab/gitlab-native
gitlab version
brew bundle --no-upgrade --file="$(brew --prefix gitlab-native)/libexec/macos/Brewfile"
gitlab doctor
```

The installed command is `gitlab`; `gitlab-native` remains a compatibility alias. The formula is still named `gitlab-native`, and existing instance directories and saved installer copies are unchanged.

Review the Brewfile and dependency failures. The preflight requires patched Ruby 3.4.12+ in the 3.4 series, Go 1.26.10+ or 1.27.3+ in their respective series, Node 22.23+ in the 22 series, Git 2.51+, Yarn 1.22.x, and PostgreSQL 17. The upstream release documentation describes these requirements. Intel Homebrew bottles and current versions may not be available; do not bypass security/toolchain checks.

From a logged-in GUI Terminal session:

```sh
gitlab install
```

This creates a fresh private test instance at `~/.gitlab-native`, fetches GitLab, builds components, installs gems and assets, initializes its own database and starts launchd user jobs. It never runs sudo, binds HTTP only to http://127.0.0.1:8929 and does not modify system SSH. Initial root password: `~/.gitlab-native/initial-root-password` (private; never share).

For staged testing (instead of install):

```sh
gitlab prepare
gitlab build --component workhorse
gitlab build --component shell
gitlab build --component gitaly
gitlab build --component gems
gitlab build --component yarn
gitlab init
gitlab assets
gitlab start
gitlab check
```

Use `gitlab resume` after a dependency or build failure with the same installer fingerprint. A failed database initialization deliberately blocks repeated reset attempts. Use a new test path, not an existing database. For each different source revision use a fresh nonexistent short directory, e.g. `gitlab --instance ~/.gl-test2 install`; use the same --instance option for all subsequent commands. Stop other instances before using port 8929.

`gitlab status`, `gitlab stop`, `gitlab report` (metadata only), and `gitlab backup` are available. Logs are in INSTANCE/logs. Review and redact logs before sharing. Do not share configuration secrets, initial passwords, database files or repository data. Backup restore has not been tested.

## Development and checks

```sh
git clone https://github.com/xarpen/homebrew-gitlab.git
cd homebrew-gitlab
brew bundle --no-upgrade --file=macos/Brewfile
./macos/verify.sh
./macos/gitlab-native doctor
./macos/gitlab-native install
```

The offline portable tests cover source-lock validation, local Git tag fetching, installer fingerprinting, configuration generation, upgrade planning and safety checks. GitHub Actions runs the portable suite on Ubuntu and Intel macOS 15. Manual workflow inputs additionally fetch and check actual upstream templates, build Workhorse, or verify the real Homebrew package. None of these alone certifies a working production server.

## Updates

```sh
brew update
brew upgrade --fetch-HEAD xarpen/gitlab/gitlab-native
gitlab version
gitlab plan-upgrade 19.6.2
```

This updates the **installer only**. No stable versioned formula or supported in-place upgrade exists yet. The planner uses the cached upstream `config/upgrade_path.yml` from the locked commit and is advisory; verify latest patches and migration status in the official upgrade documentation. Existing instances retain their own scripts at INSTANCE/installer/macos/gitlab-native; use that copy to operate an old instance. Never automatically migrate or reset a database.

## Current limitations

- Native Intel build and initial runtime validated on one macOS machine; repeatability and full end-to-end operations remain unverified.
- User LaunchAgents require a GUI login; no production LaunchDaemons, TLS, system SSH, KAS, Pages or registry.
- No tested backup restore, automatic service upgrades, or stable Homebrew release.
- Upstream support guide: https://docs.gitlab.com/install/self_compiled/
- Previous experimental implementation: https://github.com/xarpen/gitlab-macos (migration source only, not used at runtime).

GitLab Shell is built with `CGO_ENABLED=0` on macOS to avoid the incompatible system GSSAPI headers; Kerberos/GSSAPI authentication is disabled in this experimental build. For an existing pre-init instance already repaired for lipo, run `python3.13 "$(brew --prefix gitlab-native)/libexec/macos/repair_shell.py" ~/.gitlab-native` and resume using its retained installer. The repair checks the old fingerprint and does not modify database state.

### PostgreSQL startup recovery

macOS launchd must supply a valid locale to PostgreSQL; its private cluster uses `LC_ALL=C`. An initdb-complete checkpoint permits retries of backend startup before the GitLab database exists. The separate setup-attempted marker prevents retries of destructive database setup. Legacy instances stopped immediately after successful initdb can be repaired using `macos/repair_postgres.py` from the updated tap after stopping the retained instance. The repair validates the original installer fingerprint, private paths, source pin and init log; the installer checks the running private cluster has only the three default databases before setup. Never manually remove initialization markers.

### SQL schema import recovery

The private PostgreSQL service uses `max_locks_per_transaction=512` to accommodate the large single-transaction GitLab schema import. If the first setup failed specifically with lock-table exhaustion, stop the instance and run `python3.13 "$(brew --prefix gitlab-native)/libexec/macos/repair_schema.py" ~/.gitlab-native`. Recovery is restricted to an uninitialized instance with the expected failed setup log, a stopped private cluster, and a matching installer fingerprint. It moves the failed cluster, its initialization markers, log and initial password into a private `failed-schema-*` directory without deleting them. Then resume the retained installer; it initializes a new cluster and reuses every completed build stage. Never manually remove initialization markers or use this recovery for a working GitLab server.

### Native diagnostics

An Intel macOS instance has successfully compiled the pinned components, initialized the GitLab database and frontend, started all six LaunchAgents, and passed the upstream GitLab Shell, Gitaly, Sidekiq and database migration checks. HTTP repository operations, restart reliability, backup and restore still require end-to-end testing. The upstream `gitlab:check` looks for Linux systemd or SysV service files; that warning does not apply to our launchd services. Do not install dummy Linux service files. The uploads path is stored under `data/public/uploads` and linked from `app/public/uploads` for the upstream path check.
