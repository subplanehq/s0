#!/bin/bash
# install.sh on a machine with systemd and two disks: every refusal, install, reboot, kill, upgrade, a disk that isn't mounted, remove.
# The machine is a privileged container and its disks are file images, so it needs Docker and loop devices. Also python3
# with boto3, and a package from build.sh. Takes about two minutes. Removes what it made.
# MACHINE_IMAGE names another image with systemd. The usual one is built from machine.Dockerfile, which needs a network.
set -euo pipefail
cd "$(dirname "$0")/.."
# shellcheck disable=SC2012
package="$(ls -t ../.blood/deploy/s0-*-linux-x86_64.tar.gz | head -1)"
work="$(mktemp -d)"
port="${PORT:-19444}"
m="s0-systemd-test-$$"
finish() {
    status=$?
    [ "$status" = 0 ] || on journalctl -u s0 -u s0-proxy -n 40 --no-pager >&2 || true
    on sh -c 'systemctl stop s0; umount /mnt/disk1 /mnt/disk2' >/dev/null 2>&1 || true
    docker rm -fv "$m" >/dev/null 2>&1; rm -rf "$work"; exit "$status"
}
trap finish EXIT
say() { echo "== $*"; }
on() { docker exec -e MINIO_ROOT_USER -e MINIO_ROOT_PASSWORD "$m" "$@"; }
install() { on /root/package/install.sh "$@"; }
refused() { # WORDS OPTIONS...
    want="$1"; shift
    if install "$@" > "$work/said" 2>&1; then echo "not refused: $*" >&2; exit 1; fi
    grep -q -- "$want" "$work/said" || { echo "refused with other words: $*" >&2; cat "$work/said" >&2; exit 1; }
    echo "refused: $(tail -1 "$work/said")"
}
client() { AWS_ACCESS_KEY_ID="$key" AWS_SECRET_ACCESS_KEY="$secret" python3 test/client.py https://localhost:$port "$work/ca.crt" "$1" "$work/notes"; }
booted() { for _ in $(seq 150); do case "$(on systemctl is-system-running 2>/dev/null)" in running | degraded) return ;; esac; sleep 0.2; done; echo "systemd didn't start" >&2; return 1; }
mount_disks() { for i in "$@"; do on mount -o loop "/disks/$i.img" "/mnt/disk$i"; done; }

say "a machine"
machine="${MACHINE_IMAGE:-s0-systemd-test}"
[ -n "${MACHINE_IMAGE:-}" ] || docker build -q -t "$machine" - < test/machine.Dockerfile >/dev/null
docker run -d --name "$m" --privileged --cgroupns private --tmpfs /run --tmpfs /tmp -v /disks -p 127.0.0.1:$port:19443 "$machine" >/dev/null
booted
docker cp -q "$package" "$m:/root/package.tar.gz"
on sh -c 'mkdir /root/package /mnt/disk1 /mnt/disk2 /mnt/full /srv/plain && touch /mnt/full/file && tar -C /root/package --strip-components 1 -xzf /root/package.tar.gz
          for i in 1 2; do truncate -s 2G /disks/$i.img && mkfs.ext4 -q /disks/$i.img; done'
mount_disks 1 2

say "refusals, before anything changes"
refused "at least one --data"
refused "doesn't exist" --data /mnt/none
refused "full path" --data mnt/disk1
refused "on the system disk" --data /srv/plain
refused "other files" --data /mnt/full --allow-system-disk
refused "can't keep data there" --data /root --allow-system-disk
refused "same disk" --data /mnt/disk1 --data /mnt/disk1
refused "public name" --data /mnt/disk1 --tls me@example.com
refused "no usable certificate" --data /mnt/disk1 --tls /nope,/nope
refused "not 9000" --data /mnt/disk1 --port 9000
refused "private address" --data /mnt/disk1 --internal 8.8.8.8
refused "address of this machine" --data /mnt/disk1 --internal 10.99.99.99
refused "needs --internal" --data /mnt/disk1 --join token
refused "isn't an s0 key file" --data /mnt/disk1 --keys /mnt/full/file
refused "either --keys or --no-keys" --data /mnt/disk1 --keys /mnt/full/file --no-keys
refused "same key file" --data /mnt/disk1 --internal "$(on hostname -i)" --join token
MINIO_ROOT_USER=only refused "or neither" --data /mnt/disk1
if on sh -c 'id s0 || ls /etc/s0 /usr/local/bin/s0' >/dev/null 2>&1; then echo "a refusal left something behind" >&2; exit 1; fi

say "install on two disks"
install --data /mnt/disk1 --data /mnt/disk2 | tee "$work/said" | sed 's/\(secret key  \).*/\1.../'
key="$(sed -n 's/.*root access key  //p' "$work/said")" secret="$(sed -n 's/.*root secret key  //p' "$work/said")"
# To the host the machine looks like another one, so this opens the proxy as --address would.
on sh -c 'sed -i "s/^S0_BIND=.*/S0_BIND=0.0.0.0/; s/^S0_HTTPS_PORT=.*/S0_HTTPS_PORT=19443/" /etc/s0/s0.env && systemctl restart s0-proxy'
answers() { for _ in $(seq 150); do on bash -c '(exec 3<>/dev/tcp/127.0.0.1/9000) && (exec 3<>/dev/tcp/127.0.0.1/19443)' 2>/dev/null && return; sleep 0.2; done; echo "s0 doesn't answer" >&2; return 1; }
answers
docker cp -q "$m:/etc/s0/ca.crt" "$work/ca.crt"
client write
client verify

say "who may read what"
[ "$(on stat -c '%a %U' /etc/s0/root.env)" = "600 root" ]
[ "$(on stat -c '%a %U' /mnt/disk1)" = "700 s0" ]
[ "$(on ps -o user= -C s0,caddy | sort | tr -d ' \n')" = "s0s0-proxy" ]
[ "$(on stat -c '%a %U' /etc/s0/keys)" = "600 s0" ]
grep -q "BACK UP /etc/s0/keys" "$work/said"
if grep -qF "$(on sed -n 's/^s0 1 raw //p' /etc/s0/keys)" "$work/said"; then echo "the installer shows the encryption key" >&2; exit 1; fi
sum="$(on sha256sum /etc/s0/keys)"
print() { on journalctl -u s0 --no-pager -o cat | sed -n 's/^s0: encryption key .*print //p' | sort -u; }
first="$(print)"
[ "$(wc -w <<< "$first")" = 1 ]
unsealed() { if on grep -rqaF -e "$secret" /mnt/disk1 /mnt/disk2; then echo "the root secret key is on a disk" >&2; exit 1; fi; }
unsealed
if on journalctl -u s0 -u s0-proxy --no-pager | grep -F "$secret"; then echo "the secret key is in the journal" >&2; exit 1; fi
on systemd-analyze security --no-pager s0.service s0-proxy.service 2>/dev/null | grep -i overall || true

say "killed under load: systemd starts it again"
client load & load=$!
sleep 3
on pkill -9 -x s0
wait "$load"
sleep 2.5; answers
client verify

say "upgrade, with nothing but the command"
refused "installed already" --data /mnt/disk1
client load & load=$!
sleep 2
install
wait "$load"
client verify
[ "$(on sha256sum /etc/s0/keys)" = "$sum" ]

say "a reboot, with the disks mounted late"
on systemctl stop s0
on umount /mnt/disk1 /mnt/disk2
on chmod 777 /mnt/disk1 /mnt/disk2   # the worst case: s0 could write there
docker restart -t 60 "$m" >/dev/null
booted
sleep 3
echo "without its disks: $(on systemctl show -p ActiveState,ExecMainStatus s0 | tr '\n' ' ')"
[ -z "$(on find /mnt/disk1 -mindepth 1)" ] || { echo "s0 wrote below the missing disk" >&2; exit 1; }
if on systemctl is-active --quiet s0; then echo "s0 started an empty store" >&2; exit 1; fi
mount_disks 1 2
on systemctl start s0
answers
client verify

say "with a wrong key, s0 stops and stays stopped"
on sh -c 'systemctl stop s0 && cp -p /etc/s0/keys /root/right && printf "s0-keys 1\ns0 1 raw %s\n" "$(head -c 32 /dev/urandom | base64)" > /etc/s0/keys'
on systemctl start s0 || true
sleep 5
on systemctl show -p ActiveState,ExecMainStatus,NRestarts s0 | tr '\n' ' '; echo
[ "$(on systemctl show -p ActiveState,ExecMainStatus,NRestarts s0 | sort | tr '\n' ' ')" = "ActiveState=failed ExecMainStatus=2 NRestarts=0 " ]
on sh -c 'cp -p /root/right /etc/s0/keys && systemctl reset-failed s0 && systemctl start s0'
answers
client verify

say "remove, and install again on the same disks"
install --remove
on test -f /mnt/disk1/s0.label
on sh -c 'cp /etc/s0/keys /root/keys && rm -r /etc/s0'
refused "its key file is missing" --data /mnt/disk1 --data /mnt/disk2
MINIO_ROOT_USER="$key" MINIO_ROOT_PASSWORD="$secret" install --keys /root/keys --data /mnt/disk1 --data /mnt/disk2 --address localhost --port 19443
docker cp -q "$m:/etc/s0/ca.crt" "$work/ca.crt"
client verify
[ "$(on sha256sum /etc/s0/keys)" = "$sum" ]
# The journal also has the print of the wrong key by now, so only the last one counts.
[ "$(on journalctl -u s0 --no-pager -o cat | sed -n 's/^s0: encryption key .*print //p' | tail -1)" = "$first" ]
unsealed
echo "all passed"
