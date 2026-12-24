#!/bin/sh
# Speed of the metadata actor on one core, without a real log, disk or network. Usage: src/meta/speed.sh
# Runs on core 2. Set BLOOD_CPU=native to build for this CPU.
set -eu
cd "$(dirname "$0")/../.."
PATH="$HOME/.blood/bin:$PATH"
echo "# $(blood --version),$(grep -m1 'model name' /proc/cpuinfo | cut -d: -f2), BLOOD_CPU=${BLOOD_CPU:-default}"
blood build meta.speed.main -o .blood/meta-speed >/dev/null
exec taskset -c 2 .blood/meta-speed
