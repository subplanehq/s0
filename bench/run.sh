#!/usr/bin/env bash
# One round of every load against one system, on fresh data. About 4 minutes.
#   run.sh BIN OUT ROUND s0|rustfs|seaweedfs [small|ai|upload|slow]...
#   run.sh BIN OUT ROUND c upload    the C upload server of spike 2, which only takes uploads
# BIN comes from setup.sh. The server has cores 0-1 and the load has cores 2-3.
# Needs root, 4 cores, 25 GB of free disk under $DATA (default /var/tmp), and nothing else running.
set -euo pipefail
bin=$(realpath "$1") round=$3 system=$4
mkdir -p "$2"; out=$(realpath "$2")
shift 4
[ $# -gt 0 ] || set -- small ai upload slow
export AWS_ACCESS_KEY_ID=s0bench AWS_SECRET_ACCESS_KEY=s0benchsecret
root=$(mktemp -d "${DATA:-/var/tmp}/s0bench.XXXXXX")
port=9200 pid=
stop() { [ -z "$pid" ] || { kill -9 "$pid"; wait "$pid" 2>/dev/null || true; pid=; }; }
trap 'stop; rm -rf "${root:?}"' EXIT

start() {
  mkdir -p "$root/data"
  case $system in
  s0) MINIO_ROOT_USER=$AWS_ACCESS_KEY_ID MINIO_ROOT_PASSWORD=$AWS_SECRET_ACCESS_KEY \
    taskset -c 0,1 "$bin/s0" server --data "$root/data" --listen 127.0.0.1:$port >>"$root/log" 2>&1 & ;;
  rustfs) RUSTFS_ACCESS_KEY=$AWS_ACCESS_KEY_ID RUSTFS_SECRET_KEY=$AWS_SECRET_ACCESS_KEY RUSTFS_CONSOLE_ENABLE=false \
    RUSTFS_CHECK_UPDATES=false RUSTFS_OBS_LOG_DIRECTORY=$root/logs RUSTFS_OBS_LOGGER_LEVEL=warn RUSTFS_DURABILITY_MODE=strict \
    taskset -c 0,1 "$bin/rustfs" server --address 127.0.0.1:$port "$root/data" >>"$root/log" 2>&1 & ;;
  seaweedfs) taskset -c 0,1 "$bin/weed" server -dir="$root/data" -ip=127.0.0.1 -s3 -s3.port=$port -filer \
    -master.telemetry=false -volume.max=100 >>"$root/log" 2>&1 & ;;
  c) taskset -c 0,1 "$bin/srv_ref" $port 8 "$root/data" >>"$root/log" 2>&1 & ;;
  *) echo "unknown system $system" >&2; exit 1 ;;
  esac
  pid=$!
}
load() { taskset -c 2,3 "$bin/loadgen" -addr 127.0.0.1:$port -access $AWS_ACCESS_KEY_ID -secret $AWS_SECRET_ACCESS_KEY -pids "$pid" "$@"; }
# A result with failed requests is kept, and report.py shows the failures.
rec() { load -label "$system/$round/$1" "${@:2}" | tee -a "$out/small.jsonl" || true; }
replay() { taskset -c 2,3 "$bin/aiload" replay -endpoint http://127.0.0.1:$port -traces "$bin/traces" -system "$system" -run "$round" -pid "$pid" -out "$out/$1.jsonl" -phases "$2"; }
memory() { awk -v s="$system" -v r="$round" -v w="$1" '/VmHWM/ {printf "{\"system\":\"%s\",\"round\":%d,\"what\":\"peak memory after %s\",\"mb\":%d}\n", s, r, w, $2 / 1024}' "/proc/$pid/status" | tee -a "$out/other.jsonl"; }

for part in "$@"; do
  rm -rf "$root/data"
  start
  ready=
  [ $system != c ] || { sleep 1; ready=1; }
  for _ in $(seq 120); do [ -z "$ready" ] || break; load -op mkbucket 2>/dev/null | grep -q ' 200 ' && { ready=1; break; }; sleep .25; done
  [ -n "$ready" ] || { cat "$root/log" >&2; exit 1; }
  if [ $system = seaweedfs ]; then # Without this it confirms writes that it hasn't synced.
    sleep 5
    echo 'fs.configure -locationPrefix=/buckets/ -fsync -apply' | "$bin/weed" shell -master=127.0.0.1:9333 -filer=127.0.0.1:8888 >>"$root/log" 2>&1
  fi
  case $part in
  small)
    load -op put -keys 20000 -conns 64 -warm 0s -dur 90s >/dev/null
    for c in 16 64 256; do rec get-$c -op get -keys 20000 -conns $c -warm 1s -dur 4s; done
    for c in 1 16 64 256; do rec put-$c -op put -start $((c * 10000000)) -conns $c -warm 1s -dur 5s; done
    memory small
    stop; sync; echo 3 >/proc/sys/vm/drop_caches
    t=$(date +%s%N); start
    until load -op get -keys 1 -once -conns 1 -warm 0s -dur 9s >/dev/null 2>&1; do
      [ $(($(date +%s%N) - t)) -lt 90000000000 ] || break
      sleep .02
    done
    echo "{\"system\":\"$system\",\"round\":$round,\"what\":\"first read after kill -9\",\"ms\":$((($(date +%s%N) - t) / 1000000))}" | tee -a "$out/other.jsonl" ;;
  ai) replay ai put-shards,put-images,put-records,list-records,read-shards,read-ranges,read-images,read-records,save-checkpoint,restore-checkpoint,put-model,load-model-8,load-model-32,load-model-4x8,steady-reads,steady-reads-during-save; memory ai ;;
  upload) replay upload upload-1,upload-16,upload-5g$([ $system = c ] || echo ,read-5g); memory upload ;;
  slow) taskset -c 2,3 "$bin/slow" -addr 127.0.0.1:$port -pid "$pid" -label "$system/$round" | tee -a "$out/slow.jsonl" ;;
  esac
  stop
done
