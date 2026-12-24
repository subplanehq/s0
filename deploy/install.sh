#!/bin/bash
# Installs s0 on one Linux machine with systemd, or upgrades it. Downloads nothing.
set -euo pipefail

usage() { cat <<'U'
usage: sudo ./install.sh --data DIR [--data DIR ...] [--address NAME] [--tls HOW] [--port N]
                         [--internal IP] [--join TOKEN] [--name NAME] [--zone ZONE]
       sudo ./install.sh              upgrade: new programs, same settings
       sudo ./install.sh --remove     take the programs away. Data, keys and settings stay

  --data       an empty folder on a disk of its own. Once for each disk
  --address    the name or IP address that clients use. Opens s0 to the network. Without it, only this machine can connect
  --tls        internal       a certificate authority of this machine's own (default). Clients need /etc/s0/ca.crt
               me@example.com a certificate from Let's Encrypt. Needs a public --address, and port 443
               CERT,KEY       your own certificate and key files. The user s0-proxy must be able to read both
  --internal   this machine's address on a private network, where the other machines of the cluster reach it, on port 9001.
               Without it, this machine stays alone
  --join       a token from `s0 token create` on a machine of the cluster. Without it, this machine starts a new cluster
  --name       what to call this machine (default: its host name)
  --zone       machines in one zone may fail together, such as those in one rack
  --port       the HTTPS port (default 9443, or 443 with Let's Encrypt)
  --allow-system-disk    for trying s0 out: accept folders on the system disk, or several on one disk

Set MINIO_ROOT_USER and MINIO_ROOT_PASSWORD to choose the root key. Otherwise a random one is made.
U
}
die() { echo "s0 install: $*" >&2; exit 1; }

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
etc=/etc/s0
units=/etc/systemd/system
data=() address='' tls=internal port='' lax='' remove=''
internal='' join='' name='' zone=''
while [ $# -gt 0 ]; do
    case "$1" in
        --allow-system-disk) lax=1; shift; continue ;;
        --remove) remove=1; shift; continue ;;
        -h | --help) usage; exit 0 ;;
        --data | --address | --tls | --port | --internal | --join | --name | --zone) [ $# -ge 2 ] || die "$1 needs a value" ;;
        *) usage >&2; die "unknown option $1" ;;
    esac
    case "$1" in
        --data) data+=("$2") ;;
        --address) address="$2" ;;
        --tls) tls="$2" ;;
        --port) port="$2" ;;
        --internal) internal="$2" ;;
        --join) join="$2" ;;
        --name) name="$2" ;;
        --zone) zone="$2" ;;
    esac
    shift 2
done

# ---- everything is checked before anything changes

[ "$(id -u)" = 0 ] || die "run it as root, for example with sudo"
[ -d /run/systemd/system ] || die "this machine doesn't run systemd. Use the container image instead"

if [ -n "$remove" ]; then
    systemctl disable --now s0.service s0-proxy.service 2>/dev/null || true
    rm -rf "$units/s0.service" "$units/s0-proxy.service" "$units/s0.service.d" /usr/local/lib/s0 /usr/local/bin/s0
    systemctl daemon-reload
    echo "s0 is removed. Your data folders, and the keys and settings in $etc, are still there."
    exit 0
fi

[ "$(uname -m)" = x86_64 ] || die "this package is for x86_64, not $(uname -m)"
for flag in avx2 bmi2 fma movbe; do
    grep -qwm1 "$flag" /proc/cpuinfo || die "s0 needs a processor with $flag (x86-64-v3, since about 2013)"
done
(cd "$here" && sha256sum --quiet -c SHA256SUMS) || die "the package is damaged. Get it again"
"$here/s0" --version >/dev/null 2>&1 || die "s0 doesn't run here. It needs glibc 2.34 or newer (Debian 12, Ubuntu 22.04, RHEL 9)"

fresh=1
if [ -f "$etc/s0.env" ]; then
    fresh=
    # A machine that isn't in its cluster yet may get another token.
    [ -z "$join" ] || [ -f "$etc/join.env" ] || die "this machine is in a cluster already"
    [ ${#data[@]} -eq 0 ] && [ -z "$address$port$internal$name$zone" ] && [ "$tls" = internal ] ||
        die "s0 is installed already. Run this without options to upgrade it, or change $etc/s0.env and restart s0"
else
    [ ${#data[@]} -gt 0 ] || { usage >&2; die "name at least one --data folder"; }
fi

if [ -n "$fresh" ]; then
    [ "${MINIO_ROOT_USER:+set}" = "${MINIO_ROOT_PASSWORD:+set}" ] ||
        die "set both MINIO_ROOT_USER and MINIO_ROOT_PASSWORD, or neither"
    # The file that systemd reads has its own rules for quotes and spaces, so those are left out.
    [[ "${MINIO_ROOT_USER:-}${MINIO_ROOT_PASSWORD:-}" =~ ^[A-Za-z0-9/+=_.@%:,~^*!-]*$ ]] || die "use letters, digits and / + = _ . @ % : , ~ ^ * ! - for the root key"
    [[ "$address" =~ ^[A-Za-z0-9.-]*$ ]] || die "--address takes one name or IPv4 address"
    case "$tls" in
        internal) ;;
        *,*) for f in "${tls%%,*}" "${tls#*,}"; do [[ "$f" =~ ^/[A-Za-z0-9/._-]+$ && -f "$f" ]] || die "no usable certificate file at '$f'. It needs a full path without spaces"; done ;;
        *@*) [[ "$tls" =~ ^[A-Za-z0-9.+_@-]+$ ]] || die "--tls: that isn't an e-mail address"
             [ -n "$address" ] || die "Let's Encrypt needs --address with a public name"
             port="${port:-443}" ;;
        *) die "--tls takes internal, an e-mail address, or CERT,KEY" ;;
    esac
    port="${port:-9443}"
    [[ "$port" =~ ^[0-9]{1,5}$ ]] && [ "$port" -ge 1 ] && [ "$port" -le 65535 ] && [ "$port" != 9000 ] || die "--port needs a number from 1 to 65535, but not 9000, which s0 uses"

    [ -z "$join" ] || [ -n "$internal" ] || die "--join needs --internal, the address where the other machines reach this one"
    if [ -n "$internal" ]; then
        [[ "$internal" =~ ^([0-9.]+)(:([0-9]{1,5}))?$ ]] || die "--internal needs an IPv4 address of this machine, such as 10.0.0.1"
        ip="${BASH_REMATCH[1]}" internal="${BASH_REMATCH[1]}:${BASH_REMATCH[3]:-9001}"
        [[ "$ip" =~ ^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.) ]] || die "--internal: $ip isn't a private address. Machines only talk over a private network"
        [[ " $(hostname -I) " == *" $ip "* ]] || die "--internal: $ip isn't an address of this machine. It has: $(hostname -I)"
    fi
    name="${name:-$(hostname -s)}"
    [[ "$name$zone" =~ ^[A-Za-z0-9._-]+$ ]] || die "--name and --zone take letters, digits and . _ -"

    declare -A seen=()
    for i in "${!data[@]}"; do
        d="${data[$i]}"
        [[ "$d" =~ ^/[A-Za-z0-9/._-]+$ ]] || die "'$d': a data folder needs a full path of letters, digits and / . _ -"
        [ -d "$d" ] || die "$d doesn't exist. Mount the disk there first"
        d="$(realpath "$d")"
        data[i]="$d"
        case "$d/" in /home/* | /root/* | /run/* | /tmp/* | /var/tmp/* | /dev/* | /proc/* | /sys/* | /etc/* | /usr/*) die "$d: s0 can't keep data there. Use a folder such as /mnt/disk1" ;; esac
        [ -z "$(find "$d" -mindepth 1 -maxdepth 1 ! -name lost+found -print -quit)" ] || [ -f "$d/s0.label" ] ||
            die "$d has other files in it. s0 needs an empty folder of its own"
        dev="$(stat -c %d "$d")"
        if [ -z "$lax" ]; then
            [ "$dev" != "$(stat -c %d /)" ] || die "$d is on the system disk. Is the data disk mounted? To try s0 out anyway, add --allow-system-disk"
            [ -z "${seen[$dev]:-}" ] || die "$d is on the same disk as ${seen[$dev]}, so losing that disk would lose both. To try s0 out anyway, add --allow-system-disk"
        fi
        seen[$dev]="$d"
    done
else
    # shellcheck disable=SC1091
    port="$(. "$etc/s0.env" && echo "$S0_HTTPS_PORT")"
fi

[[ "$join" =~ ^[A-Za-z0-9/+=_.:,-]*$ ]] || die "the join token is damaged. Copy all of it"

# ---- programs

for u in s0 s0-proxy; do
    id "$u" >/dev/null 2>&1 || useradd --system --user-group --no-create-home --home-dir /nonexistent --shell "$(command -v nologin || echo /bin/false)" "$u"
done
install -d -m 755 "$etc" /usr/local/bin /usr/local/lib/s0
# A new file under a temporary name, then one step: a running program is never half replaced.
put() { install -m "$1" "$2" "$3.new" && mv -f "$3.new" "$3"; }
[ ! -f /usr/local/bin/s0 ] || cp -p /usr/local/bin/s0 /usr/local/lib/s0/s0.previous
put 755 "$here/s0" /usr/local/bin/s0
put 755 "$here/caddy" /usr/local/lib/s0/caddy
put 644 "$here/Caddyfile" "$etc/Caddyfile"
put 644 "$here/s0.service" "$units/s0.service"
put 644 "$here/s0-proxy.service" "$units/s0-proxy.service"

# ---- settings, only the first time

if [ -n "$fresh" ]; then
    bind=127.0.0.1
    [ -z "$address" ] || bind=0.0.0.0
    install -d -m 755 "$units/s0.service.d"
    {
        echo "[Unit]"
        for d in "${data[@]}"; do echo "RequiresMountsFor=$d"; done
        echo "[Service]"
        for d in "${data[@]}"; do echo "ReadWritePaths=$d"; done
    } > "$units/s0.service.d/data.conf"
    for d in "${data[@]}"; do chown s0:s0 "$d"; chmod 700 "$d"; done

    made=
    if [ -n "$join" ]; then user='' # The cluster has its root key already.
    elif [ -n "${MINIO_ROOT_USER:-}" ]; then user="$MINIO_ROOT_USER" secret="$MINIO_ROOT_PASSWORD"
    else
        made=1
        user="S0$(od -An -N9 -tx1 /dev/urandom | tr -d ' \n' | tr a-f A-F)"
        secret="$(od -An -N20 -tx1 /dev/urandom | tr -d ' \n')"
    fi
    [ -z "$user" ] || (umask 077; printf 'MINIO_ROOT_USER=%s\nMINIO_ROOT_PASSWORD=%s\n' "$user" "$secret" > "$etc/root.env")
    cluster="--name $name${internal:+ --internal $internal}${zone:+ --zone $zone}"
    # Last, because this file says that s0 is installed.
    cat > "$etc/s0.env.new" <<S
# Settings of s0 and its proxy. After a change: systemctl restart s0-proxy s0
# The data folders are also named in $units/s0.service.d.
S0_DATA="$(printf -- '--data %s ' "${data[@]}" | sed 's/ $//')"
# This machine in its cluster. After a change, s0 tells the cluster when it starts.
S0_CLUSTER="$cluster"
S0_JOIN=
# More options, see: s0 server --help
S0_ARGS=
# The name in the certificate, the address and port to listen on, and where the certificate comes from.
S0_NAME=${address:-localhost}
S0_BIND=$bind
S0_HTTPS_PORT=$port
S0_TLS="${tls/,/ }"
S
    mv "$etc/s0.env.new" "$etc/s0.env"
fi

[ -z "$join" ] || (umask 077; printf 'S0_JOIN="--join %s"\n' "$join" > "$etc/join.env")

# ---- start

systemctl daemon-reload
systemctl enable --quiet s0-proxy.service s0.service
systemctl restart s0-proxy.service
systemctl restart s0.service
open() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }
up=
for _ in $(seq 600); do
    if open 9000 && open "$port"; then up=1; break; fi
    systemctl is-failed --quiet s0.service && break
    sleep 0.1
done
if [ -z "$up" ]; then
    journalctl -u s0 -u s0-proxy -n 20 --no-pager -o cat >&2 || true
    [ ! -f "$etc/join.env" ] || die "this machine isn't in the cluster yet, and goes on trying. For another token: ./install.sh --join TOKEN"
    [ -n "$fresh" ] || echo "The program from before is /usr/local/lib/s0/s0.previous" >&2
    die "s0 didn't come up within a minute. Its last lines are above"
fi

if [ -n "$fresh" ] || [ ! -f "$units/s0.service.d/mounted.conf" ]; then
    # From now on the folders are never blank. If a disk isn't mounted, s0 must not start: it would take the
    # empty folder below for a new disk, and begin an empty store on the system disk.
    { echo "[Unit]"; sed -n 's,^ReadWritePaths=\(.*\),AssertPathExists=\1/s0.label,p' "$units/s0.service.d/data.conf"; } > "$units/s0.service.d/mounted.conf"
    systemctl daemon-reload
fi
# The token has done its work.
rm -f "$etc/join.env"

ca=/var/lib/s0-proxy/caddy/pki/authorities/local/root.crt
for _ in $(seq 50); do [ -f "$ca" ] && break; [ "$tls" = internal ] || break; sleep 0.1; done
[ ! -f "$ca" ] || install -m 644 "$ca" "$etc/ca.crt"

if [ -z "$fresh" ]; then echo "s0 is upgraded and running."; exit 0; fi
echo "s0 is running: https://${address:-localhost}:$port"
if [ -n "$made" ]; then
    echo "  root access key  $user"
    echo "  root secret key  $secret"
    echo "  These are shown only now. Root can find them in $etc/root.env"
fi
[ "$tls" != internal ] || echo "  Clients have to trust $etc/ca.crt, for example with AWS_CA_BUNDLE=$etc/ca.crt"
[ -n "$address" ] || echo "  Only this machine can connect."
if [ -n "$join" ]; then echo "  This machine is in the cluster. See: s0 status"
elif [ -n "$internal" ]; then echo "  To add machines, run here: sudo sh -c 'set -a; . $etc/root.env; s0 token create --count 2'"
else echo "  This machine stays alone. For a cluster, every machine needs --internal."; fi
[ ${#data[@]} -gt 1 ] || echo "  With one disk, this machine can't protect the metadata log well. Two or more are better."
