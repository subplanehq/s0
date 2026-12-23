#!/usr/bin/env bash
# Replays the traces against one system on a fresh data directory.
#   run.sh rustfs|seaweedfs|seaweedfs-fsync|null RUN [aiload replay flags]
# COUNT_SYNCS=FILE also counts the server's sync calls, which slows it down.
# Needs root (it empties the page cache). BIN holds aiload, rustfs and weed.
set -euo pipefail
system=$1 run=$2
shift 2
bin=${BIN:-/tmp/b}
root=$(mktemp -d "${DATA:-/var/tmp}/aibench.XXXXXX")
data=$root/$system log=$root.log
export AWS_ACCESS_KEY_ID=s0bench AWS_SECRET_ACCESS_KEY=s0benchsecret

mkdir "$data"
case $system in
rustfs)
  port=9000
  RUSTFS_VOLUMES=$data RUSTFS_ADDRESS=127.0.0.1:$port RUSTFS_CONSOLE_ENABLE=false \
    RUSTFS_ACCESS_KEY=$AWS_ACCESS_KEY_ID RUSTFS_SECRET_KEY=$AWS_SECRET_ACCESS_KEY \
    RUSTFS_DURABILITY_MODE=strict "$bin/rustfs" >"$log" 2>&1 &
  ;;
seaweedfs*)
  port=8333
  "$bin/weed" server -dir="$data" -ip=127.0.0.1 -s3 -s3.port=$port -filer \
    -master.telemetry=false -master.volumeSizeLimitMB=1024 -volume.max=100 >"$log" 2>&1 &
  ;;
null)
  port=9900
  "$bin/aiload" null >"$log" 2>&1 &
  ;;
*) echo "unknown system $system" >&2; exit 1 ;;
esac
pid=$!
trap 'kill -9 $pid; wait $pid 2>/dev/null || true; rm -rf "${root:?}"' EXIT
if [ -n "${COUNT_SYNCS:-}" ]; then
  strace -f ${SYNC_FLAGS:--c} -e trace=fsync,fdatasync,sync_file_range -p $pid -o "$COUNT_SYNCS" &
  tracer=$!
fi

for _ in $(seq 60); do
  curl -s -o /dev/null "http://127.0.0.1:$port/" && break
  sleep 0.5
done
sleep 5 # let the server finish electing itself and allocating volumes
if [ "$system" = seaweedfs-fsync ]; then
  echo 'fs.configure -locationPrefix=/buckets/ -fsync -apply' |
    "$bin/weed" shell -master=127.0.0.1:9333 -filer=127.0.0.1:8888 >>"$log" 2>&1
fi
"$bin/aiload" replay -endpoint "http://127.0.0.1:$port" -system "$system" -run "$run" -pid $pid "$@"
if [ -n "${COUNT_SYNCS:-}" ]; then
  pkill -INT -P $$ -x strace
  wait $tracer || true
fi
