#!/bin/bash
# The image and compose.yaml on this machine: first start, awkward names, stop, kill, restart, a proxy that dies.
# Needs Docker, python3 with boto3, and an image from build.sh. Takes about a minute. Removes what it made.
set -euo pipefail
cd "$(dirname "$0")/.."
work="$(mktemp -d)"
export COMPOSE_PROJECT_NAME=s0-deploy-test S0_PUBLISH=127.0.0.1:19443
dc() { docker compose -f compose.yaml "$@"; }
finish() { status=$?; [ "$status" = 0 ] || dc logs --tail 40 >&2 || true; dc down -v -t 1 >/dev/null 2>&1; rm -rf "$work"; exit "$status"; }
trap finish EXIT
say() { echo "== $*"; }
healthy() { for _ in $(seq 300); do [ "$(docker inspect -f '{{.State.Health.Status}}' "$(dc ps -q)" 2>/dev/null)" = healthy ] && return; sleep 0.2; done; echo "not healthy" >&2; return 1; }
client() { python3 test/client.py https://localhost:19443 "$work/ca.crt" "$1" "$work/notes"; }

say "first start"
t=$(date +%s%N)
dc up -d --quiet-pull 2>/dev/null
healthy
echo "healthy after $((($(date +%s%N) - t) / 1000000)) ms"
dc cp s0:/var/lib/s0/caddy/pki/authorities/local/root.crt "$work/ca.crt" 2>/dev/null
AWS_ACCESS_KEY_ID="$(dc logs --no-log-prefix s0 | sed -n 's/^s0: root access key //p')"
AWS_SECRET_ACCESS_KEY="$(dc logs --no-log-prefix s0 | sed -n 's/^s0: root secret key //p')"
export AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY
[ -n "$AWS_SECRET_ACCESS_KEY" ]
client write
client verify

say "only the proxy can be reached, and nothing runs as root"
ip="$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$(dc ps -q)")"
(exec 3<>"/dev/tcp/$ip/9443") 2>/dev/null
if (exec 3<>"/dev/tcp/$ip/9000") 2>/dev/null; then echo "port 9000 is open to the network" >&2; exit 1; fi
docker top "$(dc ps -q)" -eo pid,uid,comm > "$work/top"
grep -q caddy "$work/top"
if awk 'NR > 1 && $2 != "10001"' "$work/top" | grep .; then echo "something runs as root" >&2; exit 1; fi

for how in stop kill; do
    say "$how under load"
    client load & load=$!
    sleep 3
    t=$(date +%s%N)
    dc "$how" 2>/dev/null
    echo "ended after $((($(date +%s%N) - t) / 1000000)) ms with status $(docker inspect -f '{{.State.ExitCode}}' "$(dc ps -aq)")"
    [ "$how" = kill ] || [ "$(docker inspect -f '{{.State.ExitCode}}' "$(dc ps -aq)")" = 0 ]
    wait "$load"
    dc start 2>/dev/null
    healthy
    client verify
done

say "a new container on the same volumes"
dc up -d --force-recreate 2>/dev/null
healthy
client verify

for dies in caddy s0; do
    say "$dies dies: the container ends, and Docker starts it again"
    before="$(docker inspect -f '{{.RestartCount}}' "$(dc ps -q)")"
    dc exec -T s0 bash -c 'for p in /proc/[0-9]*; do [ "$(cat $p/comm 2>/dev/null)" = '"$dies"' ] && kill -9 "${p#/proc/}"; done; true' || true
    for _ in $(seq 100); do [ "$(docker inspect -f '{{.RestartCount}}' "$(dc ps -aq)")" -gt "$before" ] && break; sleep 0.2; done
    [ "$(docker inspect -f '{{.RestartCount}}' "$(dc ps -aq)")" -gt "$before" ]
    healthy
    client verify
done
echo "all passed"
