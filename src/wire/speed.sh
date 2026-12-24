#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
PATH="$HOME/.blood/bin:$PATH"
echo "# $(blood --version),$(grep -m1 'model name' /proc/cpuinfo | cut -d: -f2), BLOOD_CPU=${BLOOD_CPU:-default}"
blood build wire.speed.main -o .blood/wire-speed >/dev/null
exec taskset -c 2 .blood/wire-speed
