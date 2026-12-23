#!/bin/sh
# Three rounds of every mode, order rotated. Needs 11 GB in $1. About 2 minutes.
D=${1:?dir}; M=${2:-/tmp/mix}
O=${3:-"alone free buffered cpucap nice nice+disk"}
for r in 1 2 3; do
  for m in $O; do $M $D 5 $m; sync; done
  set -- $O; f=$1; shift; O="$* $f"; echo   # rotate
done
