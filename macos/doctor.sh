#!/usr/bin/env bash
set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)/lib/build-env.sh"
require_build_environment
printf 'Workhorse build prerequisites passed.\n'
