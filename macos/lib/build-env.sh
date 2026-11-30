#!/usr/bin/env bash
# Shared build checks. Keep toolchain bounds aligned with the upstream release.

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

go_version_supported() {
  local minor patch
  [[ "$1" =~ ^go1\.(26|27)\.([0-9]+)$ ]] || return 1
  minor=${BASH_REMATCH[1]}
  patch=${BASH_REMATCH[2]}
  case "$minor" in
    26) (( 10#$patch >= 10 )) ;;
    27) (( 10#$patch >= 3 )) ;;
  esac
}

select_make() {
  if command -v gmake >/dev/null 2>&1; then
    command -v gmake
  else
    command -v make
  fi
}

require_build_environment() {
  local version make_version make_bin tool
  [[ $(uname -s) == Darwin && $(uname -m) == x86_64 ]] ||
    die 'This first port targets native Intel macOS (Darwin x86_64).'
  [[ $(sw_vers -productVersion) == 15.* ]] ||
    die 'This first port targets macOS Sequoia 15.x.'
  xcode-select -p >/dev/null 2>&1 || die 'Install Command Line Tools: xcode-select --install'
  for tool in git go lipo; do
    command -v "$tool" >/dev/null 2>&1 || die "Missing tool: $tool"
  done
  make_bin=$(select_make) || die 'GNU Make is required.'
  make_version=$("$make_bin" --version) || die 'Cannot run Make.'
  [[ "$make_version" == *'GNU Make'* ]] || die 'GNU Make is required.'
  export GOTOOLCHAIN=local
  version=$(go env GOVERSION) || die 'Cannot determine Go version.'
  go_version_supported "$version" || die "Unsupported Go: $version. Use Go 1.26.10+ (1.26 series) or 1.27.3+ (1.27 series)."
  [[ $(go env GOHOSTOS) == darwin && $(go env GOHOSTARCH) == amd64 ]] ||
    die 'Use a native Darwin amd64 Go toolchain.'
  printf 'Go: %s\nMake: %s\n' "$version" "$make_bin"
}
