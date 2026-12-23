#!/bin/sh
# Runs the simulated part. Usage: run.sh [OUT]. Needs Blood 0.0.19 on PATH. About a minute on 4 cores.
set -eu
cd "$(dirname "$0")"
out=${1:-results/simulated.txt}; bin=$(mktemp -d)/lies
mkdir -p "$(dirname "$out")"
blood build lies.main -o "$bin" >/dev/null
fams="F0 F2 F3 F4 F5 F6a F6b F7 F8a F8b F9"
{
  for p in 0 1 2 3 4 5 6 7; do echo "full F1 1 $p 8"; done
  for s in full lagging; do for f in $fams; do echo "$s $f"; done; done
  # With a defence removed, every 13th byte is enough to find silent damage.
  for s in no-sums no-ids no-table no-table-no-ids no-anchor absent no-note retry-sync recheck; do
    echo "$s F1 13"; for f in $fams; do echo "$s $f"; done
  done
} | xargs -P "$(nproc)" -L 1 "$bin" | sort > "$out"
