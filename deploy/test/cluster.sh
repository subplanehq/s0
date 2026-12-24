#!/bin/bash
# compose.cluster.yaml on this machine: three machines start, the leader dies under load, comes back, and all of them die at once.
# Needs Docker, python3 with boto3, and an image from build.sh. Removes what it made.
set -euo pipefail
cd "$(dirname "$0")/.."
work="$(mktemp -d)"
export COMPOSE_PROJECT_NAME=s0-cluster-test S0_SUBNET=10.88.78 S0_PORT_1=19451 S0_PORT_2=19452 S0_PORT_3=19453
export MINIO_ROOT_USER=testroot MINIO_ROOT_PASSWORD=testroot-secret S0_BOOTSTRAP_SECRET=only-for-this-test-0123
export AWS_ACCESS_KEY_ID="$MINIO_ROOT_USER" AWS_SECRET_ACCESS_KEY="$MINIO_ROOT_PASSWORD"
dc() { docker compose -f compose.cluster.yaml "$@"; }
finish() { status=$?; [ "$status" = 0 ] || { dc exec -T s0-2 s0-entrypoint status; dc logs --tail 20; } >&2 || true; dc down -v -t 1 >/dev/null 2>&1; rm -rf "$work"; exit "$status"; }
trap finish EXIT
say() { echo "== $*"; }
healthy() { for m in "$@"; do for _ in $(seq 300); do [ "$(docker inspect -f '{{.State.Health.Status}}' "$(dc ps -q "$m")" 2>/dev/null)" = healthy ] && continue 2; sleep 0.2; done; echo "$m isn't healthy" >&2; return 1; done; }
client() { python3 test/client.py "https://localhost:1945$1" "$work/ca.crt" "$2" "$work/notes"; }
safe() { # until data has spread
    for _ in $(seq 120); do dc exec -T "$1" s0-entrypoint status > "$work/status" || true; grep -q '^OK' "$work/status" && grep -q 'any one machine may be lost' "$work/status" && break; sleep 0.5; done
    head -1 "$work/status"; grep -E '^(machines|protection)' "$work/status"
}

say "start"
t=$(date +%s%N)
dc up -d 2>/dev/null
healthy s0-1 s0-2 s0-3
echo "healthy after $((($(date +%s%N) - t) / 1000000)) ms"
dc cp s0-1:/var/lib/s0/caddy/pki/authorities/local/root.crt "$work/ca.crt" 2>/dev/null
safe s0-1
echo "data has spread after $((($(date +%s%N) - t) / 1000000)) ms"
same_key() { # on all three, and their root secret key isn't on any disk
    for m in s0-1 s0-2 s0-3; do
        dc logs --no-log-prefix "$m" | sed -n 's/^s0: encryption key .*print //p' | sort -u > "$work/print-$m"
        [ "$(wc -l < "$work/print-$m")" = 1 ] && cmp "$work/print-s0-1" "$work/print-$m"
        if dc exec -T "$m" grep -rqaF -e "$MINIO_ROOT_PASSWORD" /data1 /data2; then echo "the root secret key is on a disk of $m" >&2; return 1; fi
    done
    echo "one encryption key, print $(cat "$work/print-s0-1")"
}
same_key
client 1 write
client 2 verify
client 3 verify

leader="$(dc exec -T s0-1 s0-entrypoint status | sed -n 's/.*, \(s0-[123]\) leads.*/\1/p')"
others=(s0-1 s0-2 s0-3); others=("${others[@]/$leader}"); read -r one two <<< "${others[*]}"
say "$leader leads, and dies while $one takes writes"
LOAD_SECONDS=25 client "${one#s0-}" load & load=$!
sleep 4
dc kill "$leader" 2>/dev/null
wait "$load"
client "${two#s0-}" verify

say "$leader comes back"
dc start "$leader" 2>/dev/null
healthy "$leader"
client "${leader#s0-}" verify

say "all three die at once"
client 1 load & load=$!
sleep 3
dc kill 2>/dev/null
wait "$load"
dc start 2>/dev/null
healthy s0-1 s0-2 s0-3
client 2 verify

say "a clean stop of all, and new containers"
dc down 2>/dev/null
dc up -d 2>/dev/null
healthy s0-1 s0-2 s0-3
client 3 verify
before="$(cat "$work/print-s0-1")"
same_key
[ "$(cat "$work/print-s0-1")" = "$before" ]
echo "all passed"
