#!/usr/bin/env bash
set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)/lib/build-env.sh"
for version in go1.26.10 go1.26.11 go1.27.3 go1.27.10; do
  go_version_supported "$version" || die "Expected supported: $version"
done
for version in go1.25.10 go1.26.9 go1.27.0 go1.27.2 go1.28.0 go1.27rc1 go1.26.10beta1 ''; do
  if go_version_supported "$version"; then die "Expected rejected: $version"; fi
done
printf 'Go toolchain version checks passed.\n'
