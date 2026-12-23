#!/bin/sh
# Speed of each encryption step on one core. Usage: src/crypt/speed.sh [-k NAME]
# Runs on core 2. Set BLOOD_CPU=native to build for this CPU.
set -eu
cd "$(dirname "$0")/../.."
PATH="$HOME/.blood/bin:$PATH"
echo "# $(blood --version),$(grep -m1 'model name' /proc/cpuinfo | cut -d: -f2), BLOOD_CPU=${BLOOD_CPU:-default}"
exec taskset -c 2 blood bench src/crypt/speed.blood "$@"
