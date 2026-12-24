#!/usr/bin/env bash
# Builds s0 and the load tools, and takes the rivals from their official images. Needs Docker, Go, gcc, libisal-dev and libssl-dev.
#   setup.sh DIR
set -euo pipefail
mkdir -p "$1"; bin=$(realpath "$1")
cd "$(dirname "$0")/.."
export PATH="$HOME/.blood/bin:$PATH"
for x in "rustfs/rustfs:1.1.0 /usr/bin/rustfs" "chrislusf/seaweedfs:4.59 /usr/bin/weed"; do
  read -r image file <<<"$x"
  [ -e "$bin/$(basename "$file")" ] && continue
  c=$(docker create "$image"); docker cp "$c:$file" "$bin/"; docker rm "$c" >/dev/null
done
(cd docs/spikes/01-small-objects/loadgen && go build -o "$bin/loadgen" .)
(cd docs/spikes/A1-ai-workloads && go build -o "$bin/aiload" .)
(cd bench/slow && go build -o "$bin/slow" .)
gcc -O3 -march=native -o "$bin/srv_ref" docs/spikes/02-uploads/c/srv_ref.c -lisal -lcrypto -lpthread
blood pkg fetch && blood build server.main -o "$bin/s0"
"$bin/aiload" gen -traces "$bin/traces" >"$bin/traces.sha256"
# Uploads and downloads that spike A1 doesn't have, in its trace format: lane, start, verb, key, offset, length, part, parts at once.
cd "$bin/traces"
for i in $(seq 0 7);  do printf '0\t-1\tPUT\tup/one-%d\t0\t67108864\t0\t0\n' "$i"; done >upload-1.tsv
for i in $(seq 0 47); do printf '%d\t-1\tPUT\tup/many-%d\t0\t67108864\t0\t0\n' $((i % 16)) "$i"; done >upload-16.tsv
printf '0\t-1\tPUT\tup/5g\t0\t5368709120\t0\t0\n' >upload-5g.tsv
printf '0\t-1\tGET\tup/5g\t0\t5368709120\t0\t0\n' >read-5g.tsv
