#!/bin/bash
# Runs s0 and its TLS proxy in one container. If either one ends, both do, so the container never only looks alive.
set -u

if [ "${1:-}" = check ]; then
    # s0 can serve clients, and the proxy takes connections.
    (exec 3<>"/dev/tcp/127.0.0.1/${S0_HTTPS_PORT:-9443}") 2>/dev/null || { echo "the TLS proxy doesn't answer"; exit 1; }
    exec s0 health ready
fi

# s0-entrypoint make-keys FILE [DATA_FOLDER ...]   makes a key file, unless it is there or one of the folders is in use
make_keys() {
    local file="$1" d
    shift
    [ ! -s "$file" ] || return 0
    for d in "$@"; do
        [ ! -f "$d/s0.label" ] || { echo "s0: $d holds data, but the encryption key file $file is missing. Put the file back: users' secret keys can't be read without it. If there never was one, set S0_KEYS=none" >&2; return 2; }
    done
    (umask 077; printf 's0-keys 1\ns0 1 raw %s\n' "$(head -c 32 /dev/urandom | base64)" > "$file.$$") && sync "$file.$$" || return 1
    # Only the first one counts, also if several do this at once.
    ln "$file.$$" "$file" 2>/dev/null
    rm -f "$file.$$"
    [ -s "$file" ] || return 1
    echo "s0: the encryption key is in $file. BACK IT UP away from here: without it, all users' secret keys are lost" >&2
}
if [ "${1:-}" = make-keys ]; then
    [ "${S0_KEYS:-}" != none ] || exit 0
    shift
    make_keys "$@"
    exit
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

# The key file. S0_KEYS_FILE names one from outside. S0_KEYS=none goes without, and stores users' secret keys as plain text.
data=() many='' own=''
for ((i = 1; i <= $#; i++)); do
    next=$((i + 1))
    case "${!i}" in
        --data) data+=("${!next:-}") ;;
        --join | --bootstrap) many=1 ;;
        --keys | --memory) own=1 ;;
    esac
done
if [ -z "$own" ] && [ "${S0_KEYS:-}" != none ]; then
    keys=/var/lib/s0/keys
    if [ -n "${S0_KEYS_FILE:-}" ]; then
        # Files from Kubernetes and Docker secrets can be read by a group, which s0 refuses. This copy is in memory only.
        keys=/dev/shm/s0-keys
        rm -f "$keys"
        (umask 077; cat "$S0_KEYS_FILE" > "$keys") && [ -s "$keys" ] || { echo "s0: can't read the key file $S0_KEYS_FILE, named by S0_KEYS_FILE" >&2; exit 2; }
    elif [ -n "$many" ] && [ ! -s "$keys" ]; then
        echo "s0: every machine of a cluster needs the same encryption key file. Name it with S0_KEYS_FILE. If the cluster has none, set S0_KEYS=none" >&2
        exit 2
    else
        make_keys "$keys" "${data[@]}" || exit
    fi
    set -- "$@" --keys "$keys"
fi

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
