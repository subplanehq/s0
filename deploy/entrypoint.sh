#!/bin/sh
set -u

if [ "${1:-}" = check ]; then
    nc -z 127.0.0.1 "${S0_HTTPS_PORT:-9443}" 2>/dev/null || { echo "the TLS proxy doesn't answer"; exit 1; }
    exec s0 health ready
fi

# s0-entrypoint make-keys FILE [DATA_FOLDER ...]   makes a key file, unless it is there or one of the folders is in use
make_keys() {
    file=$1
    shift
    [ ! -s "$file" ] || return 0
    for d in "$@"; do
        [ ! -f "$d/s0.label" ] || { echo "s0: $d holds data, but the encryption key file $file is missing. Put the file back: users' secret keys can't be read without it. If there never was one, set S0_KEYS=none" >&2; return 2; }
    done
    (umask 077; printf 's0-keys 1\ns0 1 raw %s\n' "$(head -c 32 /dev/urandom | base64)" | dd of="$file.$$" conv=fsync 2>/dev/null) || return 1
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

for name in MINIO_ROOT_USER MINIO_ROOT_PASSWORD S0_BOOTSTRAP_SECRET S0_METRICS_TOKEN; do
    eval "from=\${${name}_FILE:-}"
    if [ -n "$from" ]; then
        value="$(cat "$from")" || { echo "s0: can't read $from, named by ${name}_FILE" >&2; exit 2; }
        export "$name=$value"
        unset "${name}_FILE"
    fi
done

[ "${1:-}" = server ] || exec s0 "$@"
shift

last='' used='' many='' own=''
for arg in "$@"; do
    [ "$last" != --data ] || [ ! -f "$arg/s0.label" ] || used=$arg
    case "$arg" in
        --join | --bootstrap) many=1 ;;
        --keys | --memory) own=1 ;;
    esac
    last=$arg
done
if [ -z "$own" ] && [ "${S0_KEYS:-}" != none ]; then
    keys=/var/lib/s0/keys
    if [ -n "${S0_KEYS_FILE:-}" ]; then
        # s0 refuses key files that a group can read, as mounted secrets are. This copy is in memory only.
        keys=/dev/shm/s0-keys
        rm -f "$keys"
        (umask 077; cat "$S0_KEYS_FILE" > "$keys") && [ -s "$keys" ] || { echo "s0: can't read the key file $S0_KEYS_FILE, named by S0_KEYS_FILE" >&2; exit 2; }
    elif [ -n "$many" ] && [ ! -s "$keys" ]; then
        echo "s0: every machine of a cluster needs the same encryption key file. Name it with S0_KEYS_FILE. If the cluster has none, set S0_KEYS=none" >&2
        exit 2
    else
        make_keys "$keys" ${used:+"$used"} || exit
    fi
    set -- "$@" --keys "$keys"
fi

s0='' caddy='' stopping='' failed=''
stop() { stopping=1; [ -z "$s0" ] || kill -TERM "$s0" 2>/dev/null; }
proxy_ended() { [ -n "$stopping" ] || { failed=1; echo "s0: the TLS proxy ended, so s0 stops too" >&2; stop; }; }
trap stop TERM INT
trap proxy_ended USR1
finish() { while kill -0 "$1" 2>/dev/null; do wait "$1"; done; wait "$1"; } # A signal ends `wait` early.
proxy() {
    trap '[ -z "$caddy" ] || kill -TERM "$caddy" 2>/dev/null' TERM
    env -u MINIO_ROOT_USER -u MINIO_ROOT_PASSWORD -u S0_BOOTSTRAP_SECRET -u S0_METRICS_TOKEN caddy run --config /etc/s0/Caddyfile --adapter caddyfile &
    caddy=$!
    finish "$caddy"
    kill -USR1 $$
}

# Only this proxy may say who the client is.
s0 server --proxy 127.0.0.1 "$@" &
s0=$!
[ -z "$stopping" ] || stop
proxy &
proxy=$!
finish "$s0"
status=$?
stopping=1
kill -TERM "$proxy" 2>/dev/null
finish "$proxy"
exit "${failed:-$status}"
