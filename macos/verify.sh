#!/usr/bin/env bash
set -euo pipefail
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
cd "$root"
export PYTHONDONTWRITEBYTECODE=1
export PYTHONPATH="$root/macos"
python3 -m unittest discover -s macos/tests -p 'test_*.py' -v
python3 -c 'from pathlib import Path; p = Path("macos/gitlab-native"); compile(p.read_bytes(), str(p), "exec")'
python3 macos/gitlab-native --help >/dev/null
python3 macos/gitlab-native version
version=$(python3 -c 'from native_source import load_lock; print(load_lock(".")["version"])')
probe_root=$(mktemp -d /tmp/gl-verify.XXXXXXXX)
probe_root=$(cd "$probe_root" && pwd -P)
trap 'rmdir "$probe_root"' EXIT
python3 macos/gitlab-native --instance "$probe_root/probe" report >/dev/null
python3 macos/gitlab-native plan-upgrade "$version" >/dev/null
ruby -c macos/configure.rb
ruby -c Formula/gitlab-native.rb
ruby -c macos/upgrade_plan.rb
ruby macos/tests/test_upgrade_plan.rb
ruby macos/upgrade_plan.rb "$version" >/dev/null
ruby macos/tests/test_configure.rb
if [[ $# -eq 1 ]]; then
  ruby macos/tests/test_configure.rb "$1"
fi
for script in macos/doctor.sh macos/build-workhorse.sh macos/lib/build-env.sh; do
  bash -n "$script"
done
bash macos/tests/test-build-env.sh
printf 'Portable checks passed. Native macOS runtime remains unverified.\n'
