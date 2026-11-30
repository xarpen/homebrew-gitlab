#!/usr/bin/env bash
set -euo pipefail
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
source "$root/macos/lib/build-env.sh"
require_build_environment
make_bin=$(select_make)
stage=$(mktemp -d /tmp/gitlab-native-workhorse.XXXXXXXX)
stage=$(cd "$stage" && pwd -P)
printf 'Staging directory: %s\n' "$stage"
python3 "$root/macos/native_source.py" "$stage/source"
mkdir -p "$stage/build" "$stage/install"
export GOOS=darwin GOARCH=amd64
"$make_bin" -C "$stage/source/workhorse" BUILD_DIR="$stage/build" PREFIX="$stage/install" DESTDIR= install
for name in gitlab-workhorse gitlab-resize-image gitlab-zip-cat gitlab-zip-metadata; do
  binary="$stage/install/bin/$name"
  [[ -x "$binary" ]] || die "Missing executable: $binary"
  lipo -verify_arch x86_64 "$binary" || die "Not an x86_64 Mach-O binary: $binary"
done
"$stage/install/bin/gitlab-workhorse" -version
printf 'Built native Workhorse binaries: %s/install/bin\n' "$stage"
