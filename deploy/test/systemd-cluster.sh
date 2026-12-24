#!/bin/bash
# install.sh on three machines with systemd: one starts alone, two join by token, the first one is cut off, and all restart.
# Like systemd.sh, it needs Docker, loop devices, python3 with boto3, and a package from build.sh. Removes what it made.
set -euo pipefail
cd "$(dirname "$0")/.."
# shellcheck disable=SC2012
package="$(ls -t ../.blood/deploy/s0-*-linux-x86_64.tar.gz | head -1)"
machine="${MACHINE_IMAGE:-s0-systemd-test}"
[ -n "${MACHINE_IMAGE:-}" ] || docker build -q -t "$machine" - < test/machine.Dockerfile >/dev/null
work="$(mktemp -d)"
net="s0-systemd-cluster-$$"
on() { local m="$net-$1"; shift; docker exec "$m" "$@"; }
finish() {
    status=$?
    for i in 1 2 3; do
        [ "$status" = 0 ] || { echo "-- machine $i"; on $i journalctl -u s0 -n 15 --no-pager -o cat; } >&2 || true
        on $i sh -c 'systemctl stop s0; umount /mnt/disk1 /mnt/disk2' >/dev/null 2>&1 || true
        docker rm -fv "$net-$i" >/dev/null 2>&1 || true
    done
    docker network rm "$net" >/dev/null 2>&1; rm -rf "$work"; exit "$status"
}
trap finish EXIT
say() { echo "== $*"; }
root() { on "$1" sh -c "set -a; . /etc/s0/root.env; exec s0 ${*:2}"; }
client() { AWS_ACCESS_KEY_ID="$key" AWS_SECRET_ACCESS_KEY="$secret" python3 test/client.py "https://10.88.79.1$1:9443" "$work/ca.crt" "$2" "$work/notes"; }
# "OK" alone also comes while two machines wait for a third.
safe() { grep -q '^OK' "$work/status" && grep -q 'any one machine may be lost' "$work/status" && ! grep -q '^moving' "$work/status"; }
ready() { for i in "$@"; do for _ in $(seq 150); do on "$i" s0 health ready >/dev/null 2>&1 && on "$i" bash -c '(exec 3<>/dev/tcp/127.0.0.1/9443)' 2>/dev/null && continue 2; sleep 0.2; done; echo "machine $i isn't ready" >&2; return 1; done; }
disks() { on "$1" sh -c 'for i in 1 2; do mount -o loop /disks/$i.img /mnt/disk$i; done'; }

say "three machines"
docker network create --subnet 10.88.79.0/24 "$net" >/dev/null
for i in 1 2 3; do
    docker run -d --name "$net-$i" --hostname "m$i" --network "$net" --ip "10.88.79.1$i" --privileged --cgroupns private --tmpfs /run --tmpfs /tmp -v /disks "$machine" >/dev/null
done
for i in 1 2 3; do
    for _ in $(seq 150); do case "$(on $i systemctl is-system-running 2>/dev/null)" in running | degraded) break ;; esac; sleep 0.2; done
    docker cp -q "$package" "$net-$i:/root/package.tar.gz"
    on $i sh -c 'mkdir /root/package /mnt/disk1 /mnt/disk2 && tar -C /root/package --strip-components 1 -xzf /root/package.tar.gz
        for i in 1 2; do truncate -s 2G /disks/$i.img && mkfs.ext4 -q /disks/$i.img; done'
    disks $i
done
install() { on "$1" /root/package/install.sh "${@:2}"; }
both="--data /mnt/disk1 --data /mnt/disk2"

say "the first machine"
t=$(date +%s)
# shellcheck disable=SC2086
install 1 $both --address 10.88.79.11 --internal 10.88.79.11 | tee "$work/said" | sed 's/\(secret key  \).*/\1.../'
key="$(sed -n 's/.*root access key  //p' "$work/said")" secret="$(sed -n 's/.*root secret key  //p' "$work/said")"
on 1 cat /etc/s0/ca.crt > "$work/ca.crt"
client 1 write

say "two more, by token"
token="$(root 1 token create --count 2 | head -1)"
on 1 cat /etc/s0/keys > "$work/keys"
for i in 2 3; do
    docker cp -q "$work/keys" "$net-$i:/root/keys"
    # shellcheck disable=SC2086
    install $i $both --address "10.88.79.1$i" --internal "10.88.79.1$i" --join "$token" --keys /root/keys
    on $i cat /etc/s0/ca.crt >> "$work/ca.crt"
    if on $i ls /etc/s0/join.env 2>/dev/null; then echo "the token is still there" >&2; exit 1; fi
    if on $i journalctl -u s0 --no-pager | grep -E 'secret key|s0j_'; then echo "a secret is in the journal" >&2; exit 1; fi
done
for _ in $(seq 180); do root 1 status > "$work/status" || true; safe && break; sleep 0.5; done
cat "$work/status"
safe
echo "all of that took $(($(date +%s) - t)) s"
client 2 verify
client 3 verify
same_key() { # on all three, and their root secret key isn't on any disk
    for i in 1 2 3; do
        on $i journalctl -u s0 --no-pager -o cat | sed -n 's/^s0: encryption key .*print //p' | sort -u > "$work/print-$i"
        [ "$(wc -l < "$work/print-$i")" = 1 ] && cmp "$work/print-1" "$work/print-$i"
        if on $i grep -rqaF -e "$secret" /mnt/disk1 /mnt/disk2; then echo "the root secret key is on a disk of machine $i" >&2; return 1; fi
    done
    echo "one encryption key, print $(cat "$work/print-1")"
}
same_key

say "machine 1 is cut off while machine 2 takes writes"
LOAD_SECONDS=20 client 2 load & load=$!
sleep 3
docker network disconnect "$net" "$net-1"
wait "$load"
client 3 verify
docker network connect --ip 10.88.79.11 "$net" "$net-1"
ready 1
client 1 verify

say "all restart, and start by themselves"
for i in 1 2 3; do
    on $i systemctl stop s0
    on $i systemctl start s0 & 
done
wait
ready 1 2 3
client 1 verify

say "upgrade, one machine after the other, while machine 3 takes writes"
LOAD_SECONDS=20 client 3 load & load=$!
for i in 1 2; do install $i; ready $i; done
wait "$load"
install 3; ready 3
client 2 verify

say "machine 2 gets a blank disk for each of its two, one after the other"
for d in 2 1; do
    on 2 systemctl stop s0
    on 2 sh -c "umount /mnt/disk$d; rm /disks/$d.img; truncate -s 2G /disks/$d.img; mkfs.ext4 -q /disks/$d.img; mount -o loop /disks/$d.img /mnt/disk$d"
    on 2 systemctl start s0
    # Until it has a new vote, the machine only takes commands. The others hear of the new disk by then.
    t=$SECONDS
    ready 2; sleep 3
    for _ in $(seq 360); do root 1 status > "$work/status" || true; safe && break; sleep 0.5; done
    echo "disk $d, after $((SECONDS - t)) s: $(head -1 "$work/status"), $(on 2 du -sh "/mnt/disk$d" | cut -f1) on it"
    safe || { cat "$work/status" >&2; exit 1; }
    client 2 verify
done
same_key
# Now the new disks have to carry their part.
on 3 systemctl stop s0
client 2 verify
echo "all passed"
