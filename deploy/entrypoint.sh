#!/bin/bash
# Runs s0 and its TLS proxy in one container. If either one ends, both do, so the container never only looks alive.
set -u

if [ "${1:-}" = check ]; then
    # s0 can serve clients, and the proxy takes connections.
    (exec 3<>"/dev/tcp/127.0.0.1/${S0_HTTPS_PORT:-9443}") 2>/dev/null || { echo "the TLS proxy doesn't answer"; exit 1; }
    exec s0 health ready
fi

# For Docker and Kubernetes secrets: NAME_FILE holds the value of NAME.
for name in MINIO_ROOT_USER MINIO_ROOT_PASSWORD S0_BOOTSTRAP_SECRET S0_METRICS_TOKEN; do
    file="${name}_FILE"
    if [ -n "${!file:-}" ]; then
        value="$(cat "${!file}")" || { echo "s0: can't read ${!file}, named by $file" >&2; exit 2; }
        export "$name=$value"
        unset "$file"
    fi
done

# Commands such as `s0-entrypoint status` use the root key as well.
[ "${1:-}" = server ] || exec s0 "$@"
shift

s0=0 proxy=0 stopping=
stop() { stopping=1; [ "$s0" = 0 ] || kill -TERM "$s0" 2>/dev/null; }
trap stop TERM INT

# The proxy says who the client is. It never passes on what a client claims about that.
s0 server --proxy 127.0.0.1 "$@" &
s0=$!
# The proxy gets no keys: it needs none.
env -u MINIO_ROOT_USER -u MINIO_ROOT_PASSWORD -u S0_BOOTSTRAP_SECRET -u S0_METRICS_TOKEN caddy run --config /etc/s0/Caddyfile --adapter caddyfile &
proxy=$!

# A signal ends `wait` early, so look again until one of the two is really gone.
while kill -0 "$s0" 2>/dev/null && kill -0 "$proxy" 2>/dev/null; do wait -n "$s0" "$proxy"; done
if kill -0 "$s0" 2>/dev/null; then
    [ -n "$stopping" ] || echo "s0: the TLS proxy ended, so s0 stops too" >&2
    kill -TERM "$s0"
    while kill -0 "$s0" 2>/dev/null; do wait "$s0"; done
    status=1
else
    wait "$s0"
    status=$?
fi
# s0 has sent its last answers. Now the proxy may go.
kill -TERM "$proxy" 2>/dev/null
wait "$proxy" 2>/dev/null
exit "$status"
