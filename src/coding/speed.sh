#!/bin/sh
# Usage: [BLOOD_CPU=native] src/coding/speed.sh [-k NAME]
set -eu
cd "$(dirname "$0")/../.."
PATH="$HOME/.blood/bin:$PATH"
echo "# $(blood --version),$(grep -m1 'model name' /proc/cpuinfo | cut -d: -f2), BLOOD_CPU=${BLOOD_CPU:-default}"
exec taskset -c 2 blood bench src/coding/speed.blood "$@"
