#!/bin/sh
# Rebuilds model.txt and extents.txt. About 3 GB of memory for the 100M case.
set -e; cd "$(dirname "$0")"; B=$(mktemp -d); J=${J:-3}
gcc -O2 -w -o $B/l logsim.c -lm; g++ -O2 -w -o $B/e extents.cpp
{
for u in .5 .6 .7 .75 .8 .85 .9 .95; do echo "4000000 1024 $u uniform greedy 1 eq 12 1"; echo "4000000 1024 $u uniform greedy 2 eq 12 1"; done
for s in 2 3; do echo "4000000 1024 .75 uniform greedy 1 eq 12 $s"; done
for g in 128 4096 16384; do echo "4000000 $g .75 uniform greedy 1 eq 12 1"; done
echo "4000000 1024 .75 uniform fifo 1 eq 12 1"; echo "4000000 1024 .75 uniform greedy 1 mix 12 1"
for w in hot zipf batch; do for p in greedy cb; do for g in 1 2 4; do echo "4000000 1024 .75 $w $p $g eq 40 1"; done; done; done
for p in greedy cb; do echo "4000000 1024 .75 uniform $p 4 eq 12 1"; done
} > $B/jobs
i=0; while read -r l; do i=$((i+1)); printf '%03d %s\n' $i "$l"; done < $B/jobs | xargs -P $J -L1 sh -c 'n=$0; '$B'/l "$@" > '$B'/o$n || echo "exit $?: $*" >> '$B'/o$n'
$B/l 100000000 16384 .75 uniform greedy 1 eq 8 1 > $B/o900
cat $B/o* > model.txt
for m in wide packs; do for f in .75 .85 .90 .95; do $B/e 64 $f $m 8 1; done; done > extents.txt
rm -r $B
