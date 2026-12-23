#!/bin/bash
# Spike 01 runs. bench.sh WORKDIR OUT REPEAT MODE SYSTEM...
#   MODE  main: 16, 64 and 256 connections. extra: 1 connection, keys with a prefix, uncached reads.
#   SYSTEM  rustfs | rustfs-relaxed | s0-1p | s0-2p
# WORKDIR holds the binaries rustfs, smallobj and loadgen. Server on cores 0-1, load on cores 2-3.
# One system runs at a time, on fresh data. Needs root, to drop the page cache.
set -eu
W=$1 OUT=$2 REP=$3 MODE=$4; shift 4
export SPIKE_ACCESS=spikeaccess SPIKE_SECRET=spikesecret123 RUSTFS_ACCESS_KEY=spikeaccess RUSTFS_SECRET_KEY=spikesecret123
export RUSTFS_CONSOLE_ENABLE=false RUSTFS_CHECK_UPDATES=false RUSTFS_OBS_LOG_DIRECTORY=$W/logs RUSTFS_OBS_LOGGER_LEVEL=warn
export GOMAXPROCS=2 BLOOD_THREADS=8
PORT=9200 LOG_MB=${LOG_MB:-8192} PRELOAD=20000 PIDS=
D=$W/run
stop() { [ -z "$PIDS" ] || { kill -9 $PIDS 2>/dev/null; wait $PIDS 2>/dev/null || true; PIDS=; }; }
trap stop EXIT
load() { taskset -c 2,3 "$W/loadgen" -addr 127.0.0.1:$PORT -pids "${PIDS// /,}" "$@"; }
rec() { load -label "$SYS/$REP/$1" "${@:2}" | tee -a "$OUT"; }
for SYS in "$@"; do
  rm -rf "$D"; mkdir -p "$D/data" "$W/logs"
  case $SYS in
    rustfs|rustfs-relaxed)
      mode=strict; [ $SYS = rustfs ] || mode=relaxed
      RUSTFS_DURABILITY_MODE=$mode taskset -c 0,1 "$W/rustfs" server --address 127.0.0.1:$PORT "$D/data" >"$W/logs/$SYS.out" 2>&1 & PIDS=$! ;;
    s0-1p)
      dd if=/dev/zero of="$D/log" bs=4M count=$((LOG_MB / 4)) status=none
      sync
      taskset -c 0,1 "$W/smallobj" all $PORT "$D" 2 flush 2>"$W/logs/$SYS.out" & PIDS=$! ;;
    s0-2p)
      dd if=/dev/zero of="$D/log" bs=4M count=$((LOG_MB / 4)) status=none
      sync
      taskset -c 0,1 "$W/smallobj" storage 9201 "$D" ${STORAGE_REACTORS:-1} flush 2>"$W/logs/$SYS.out" & PIDS=$!
      sleep 1
      taskset -c 0,1 "$W/smallobj" gateway $PORT 9201 2 2>"$W/logs/$SYS-gw.out" & PIDS="$PIDS $!" ;;
  esac
  for _ in $(seq 60); do load -op mkbucket 2>/dev/null | grep -q ' 200 ' && break; sleep .25; done
  if [ $MODE = main ]; then
    load -op put -keys $PRELOAD -conns 64 -warm 0s -dur 90s >/dev/null
    for c in 16 64 256; do rec get-$c -op get -keys $PRELOAD -conns $c -warm 1s -dur 4s; done
    for c in 16 64 256; do rec put-$c -op put -start $((c * 10000000)) -conns $c -warm 1500ms -dur 6s; done
  else
    load -op put -keys $PRELOAD -conns 64 -warm 0s -dur 90s >/dev/null
    rec get-1 -op get -keys $PRELOAD -conns 1 -warm 500ms -dur 3s
    rec put-1 -op put -start 10000000 -conns 1 -warm 500ms -dur 4s
    rec put-prefix-64 -op put -start 20000000 -prefix 'team/run-%d/part-%d/' -conns 64 -warm 1s -dur 5s
    sync; echo 3 > /proc/sys/vm/drop_caches
    rec get-cold-64 -op get -keys $PRELOAD -once -conns 64 -warm 0s -dur 60s
  fi
  stop
done
rm -rf "$D"
