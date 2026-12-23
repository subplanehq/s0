#!/bin/bash
# Server runs: 5 GiB and 64 MiB single uploads, then throughput at 1/16/256/2000 connections,
# with and without disk, C and Blood interleaved. Server on cores 0-2, load on core 3.
cd "$(dirname "$0")"; ulimit -n 20000; D=/home/user/s0data; mkdir -p $D results
srv() { # name port -> starts server, sets SP
  rm -rf $D/*; if [ $1 = c ]; then taskset -c 0-2 c/srv_ref $2 8 $D & else BLOOD_THREADS=8 taskset -c 0-2 blood/srv $2 8 $D & fi; SP=$!; sleep 0.5; }
stop() { kill $SP; wait $SP 2>/dev/null; }
out=results/srv.txt; echo "# $(date -u +%FT%TZ) blood $($HOME/.blood/bin/blood --version)" >> $out
for s in c blood; do for size in 5368709120 67108864; do
  srv $s 9200; echo "== $s one $size" >> $out; taskset -c 3 c/load 9200 $SP one $size 1 >> $out 2>&1; stop; done; done
for disk in disk nodisk; do for n in 1 16 256 2000; do for rep in 1 2; do for s in c blood; do
  if [ $disk = nodisk ]; then export S0_NODISK=1; else unset S0_NODISK; fi
  srv $s 9200; echo "== $s $disk conns $n rep $rep" >> $out; KEEP=50 taskset -c 3 c/load 9200 $SP bench $n 64 20 >> $out 2>&1; stop; done; done; done; done
echo "== done" >> $out
