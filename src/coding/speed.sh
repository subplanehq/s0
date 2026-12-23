#!/bin/sh
# Speed of each coding step on one core, as in spike 2. Usage: src/coding/speed.sh [-k NAME]
# Runs on core 2. Set BLOOD_CPU=native to build for this CPU, as spike 2 did.
set -eu
cd "$(dirname "$0")/../.."
PATH="$HOME/.blood/bin:$PATH"
echo "# $(blood --version),$(grep -m1 'model name' /proc/cpuinfo | cut -d: -f2), BLOOD_CPU=${BLOOD_CPU:-default}"
exec taskset -c 2 blood bench src/coding/speed.blood "$@"
