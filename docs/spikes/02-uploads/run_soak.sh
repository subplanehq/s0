#!/bin/bash
# Long run: 2,000 slow clients (16-256 KiB/s, 16-61 MiB objects, 5% abort mid-body) plus 2 fast
# clients (5 GiB, 1 GiB, 512 MiB objects), 1 in 40 objects kept and rebuilt from 8 of 12 shards.
# run_soak.sh c|blood SECONDS
cd "$(dirname "$0")"; ulimit -n 20000; D=/home/user/s0data; rm -rf $D/*; mkdir -p results
if [ $1 = c ]; then taskset -c 0-2 c/srv_ref 9300 8 $D & else BLOOD_THREADS=8 taskset -c 0-2 blood/srv 9300 8 $D & fi; SP=$!; sleep 0.5
out=results/soak-$1.txt; echo "# $(date -u +%FT%TZ) $1 soak $2 s" > $out
taskset -c 3 c/load 9300 $SP soak 2000 2 $2 40 5 >> $out 2> results/soak-$1.err
echo "# load exit $? ; server alive: $(kill -0 $SP 2>/dev/null && echo yes || echo no)" >> $out
kill $SP; wait $SP 2>/dev/null
