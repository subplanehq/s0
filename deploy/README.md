# Installing s0

**Date:** 2026-12-24
**Status:** one machine works as a container, with systemd and on Kubernetes. A cluster of three works with systemd, on Kubernetes, and as containers on one computer to try it out. Nothing is published, so build the packages first. s0 is a preview: no outside security audit has happened.

```sh
deploy/build.sh     # needs Blood 0.0.19 and Docker
```

It makes the image `s0:0.1.0` and `.blood/deploy/s0-0.1.0-linux-x86_64.tar.gz`.

**s0 comes with a second program, the Caddy proxy.** It speaks HTTPS to clients and passes requests to s0 inside the machine, because Blood's own TLS isn't audited. s0 itself can't be reached from outside.

## The encryption key

Every install has a key file. s0 seals users' secret keys with it, the root user's too, so they aren't on the data disks as plain text. **Back the file up, away from the cluster. Without it, those secret keys are lost.** Objects aren't encrypted unless you ask for it: [docs/encryption.md](../docs/encryption.md).

| Install | Where the key file is | Who makes it |
|---|---|---|
| systemd | `/etc/s0/keys` | `install.sh`, on the first machine |
| Container | `/var/lib/s0/keys`, in the volume `proxy`, or the file that `S0_KEYS_FILE` names | the container, at its first start |
| Kubernetes | the secret `s0-keys` | you, with one command |

- **All machines of a cluster need the same file.** A machine that joins needs a copy.
- **An existing file is never replaced.** If the data is there and the file is missing, the installer and the container refuse to go on. With a wrong key, s0 says which one is missing and doesn't start. Put the right file back. If it is gone for good, see [If the key file is lost](../docs/encryption.md#if-the-key-file-is-lost).
- **Keep the backup away from backups of the data.** Who has both can read the secret keys.
- **To go without,** use `install.sh --no-keys`, or `S0_KEYS=none` for a container.

**To add a key later:** secret keys that were stored before stay readable on the disks. To be safe, make new ones for all users afterwards, and treat the old disks as if they held the old ones.

- *systemd:* make the file as below, on one machine, and copy it to the others, with the same owner and mode. Set `S0_KEYS="--keys /etc/s0/keys"` in `/etc/s0/s0.env`. In a cluster, stop s0 on all machines before you start it again on any, because a machine without the key can't read what the others seal. An older package's service doesn't know `S0_KEYS`, so upgrade first.
- *Compose, one machine:* `docker compose run --rm s0 make-keys /var/lib/s0/keys`, then `docker compose up -d`. Only this way was tested.

```sh
sudo sh -c 'umask 077; set -C; printf "s0-keys 1\ns0 1 raw %s\n" "$(openssl rand -base64 32)" > /etc/s0/keys && chown s0:s0 /etc/s0/keys'
```

## Container

```sh
cd deploy
docker compose up -d
docker compose logs s0                 # shows the root key, once
(umask 077; docker compose exec -T s0 cat /var/lib/s0/keys > s0-keys.backup)    # move it to a safe place
docker compose cp s0:/var/lib/s0/caddy/pki/authorities/local/root.crt ca.crt
AWS_CA_BUNDLE=ca.crt aws --endpoint-url https://localhost:9443 s3 mb s3://first
```

Settings, in the environment or in a file `.env` beside `compose.yaml`:

| Name | Meaning |
|---|---|
| `S0_NAME` | The name or IP address that clients use. Default `localhost` |
| `S0_PUBLISH` | Address and port on this machine. Default `127.0.0.1:9443`, so only this machine can connect. `0.0.0.0:9443` opens it to the network |
| `S0_DATA` | A folder on a disk of its own, instead of a Docker volume. First: `chown 10001:10001 /mnt/disk1` |
| `S0_TLS` | `internal` (default): a certificate authority of its own, which clients have to trust. An e-mail address: Let's Encrypt, which needs a public `S0_NAME` and `S0_PUBLISH=0.0.0.0:443`. Two paths with a space between: your certificate and its key, mounted into the container |
| `S0_KEYS` | `none` goes without an encryption key |
| `MINIO_ROOT_USER`, `MINIO_ROOT_PASSWORD` | The root key. Without them, s0 makes one, and it stays in the container's log. With `_FILE` at the end, they name a file with the value |

- **`docker compose down -v` deletes the key file too,** with the other volumes.
- **Several disks:** mount them at `/data1` and `/data2`, and make the command `server --data /data1 --data /data2`.
- **Operator commands:** `docker compose exec s0 s0-entrypoint status`. If s0 made the root key itself, add `-e S0_ACCESS_KEY=... -e S0_SECRET_KEY=...` after `exec`.
- **Without Compose**, add `--stop-timeout 30`, so that s0 can finish open requests.
- **Upgrade:** build the new image and run `docker compose up -d`.

## Linux with systemd

Needs x86-64-v3 (processors since about 2013) and glibc 2.34 or newer. The installer downloads nothing.

```sh
tar xzf s0-0.1.0-linux-x86_64.tar.gz && cd s0-0.1.0-linux-x86_64
sudo ./install.sh --data /mnt/disk1 --data /mnt/disk2 --address s3.example.lan
```

- **Before it changes anything,** it refuses folders that are on the system disk, share a disk, or hold other files.
- **Without `--address`,** only this machine can connect.
- **Settings** are in `/etc/s0/s0.env`, the root key in `/etc/s0/root.env`, the encryption key in `/etc/s0/keys`, and the certificate for clients in `/etc/s0/ca.crt`.
- **Upgrade:** run the new package's `install.sh` without options. There is a pause while s0 restarts.
- **Remove:** `install.sh --remove`. Data, keys and settings stay. To install again on the same data without `/etc/s0`, add `--keys` with the backup of the key file.
- **If a disk isn't mounted, s0 doesn't start.** Otherwise it would begin an empty store on the system disk. Mount it, then `systemctl start s0`.
- **To replace a dead disk,** mount a blank one with a file system at the same path and restart s0. It fills the disk again by itself. Without a new disk at hand, add `--lost-disk DIR` to `S0_ARGS`, take that folder out of `S0_DATA` and out of `/etc/systemd/system/s0.service.d/data.conf`, and run `systemctl daemon-reload`. That way isn't tested here.

## A cluster

**Real machines:** three or more with systemd, on a private network, with two or more disks each. Port 9001 has to be open between them, and only there: that traffic isn't audited.

```sh
# machine 1
sudo ./install.sh --data /mnt/disk1 --data /mnt/disk2 --address 10.0.0.1 --internal 10.0.0.1
sudo sh -c 'set -a; . /etc/s0/root.env; s0 token create --count 2'
# copy /etc/s0/keys to machines 2 and 3, for example as /root/s0-keys, and delete that copy afterwards
# machine 2, and the same on machine 3 with its own address
sudo ./install.sh --data /mnt/disk1 --data /mnt/disk2 --address 10.0.0.2 --internal 10.0.0.2 --join TOKEN --keys /root/s0-keys
# machine 1
sudo sh -c 'set -a; . /etc/s0/root.env; s0 status'
```

- **Give every machine `--internal` from the start,** also the first. If the address changes, correct it in `/etc/s0/s0.env` and restart s0, which then tells the cluster. That isn't tested here.
- **Wait until `s0 status` says that any one machine may be lost.** Two machines aren't enough for that.
- **Every machine answers clients.** Put a load balancer in front, or give clients several addresses. A proxy only knows the s0 on its own machine.
- **Certificates:** with `--tls internal`, each machine has its own authority, so clients need all the `/etc/s0/ca.crt` files in one. Your own certificates are simpler here.
- **Upgrade** one machine after the other. Go on once `s0 status` is fine again.
- **One disk in a machine** holds both the metadata log and its only copy. If all machines are like that and lose their disks at once, confirmed changes are lost.

**To try it on one computer,** with three containers that serve on ports 9443, 9444 and 9445:

```sh
cd deploy
export MINIO_ROOT_USER=NAME MINIO_ROOT_PASSWORD=SECRET S0_BOOTSTRAP_SECRET=$(openssl rand -hex 16)
docker compose -f compose.cluster.yaml up -d
docker compose -f compose.cluster.yaml exec s0-1 s0-entrypoint status
```

The three share one encryption key, made at the first start.

Put the three settings into `.env` to keep them. If the network `10.88.77.0/24` is taken, set `S0_SUBNET` to its first three numbers.

## Kubernetes

The nodes need the image: put it in your own registry and change `image:`, or load it into each node.

**First the encryption key,** for both kinds. Keep the file somewhere safe, then delete it here:

```sh
(umask 077; printf 's0-keys 1\ns0 1 raw %s\n' "$(openssl rand -base64 32)" > keys)
kubectl create secret generic s0-keys --from-file=keys
```

Don't make a new one if the volumes hold data already: use the old file. With another one, s0 doesn't start.

**One machine:** one pod with its own volumes.

```sh
kubectl create secret generic s0-root --from-literal=user=NAME --from-literal=password=SECRET
kubectl apply -f deploy/kubernetes/s0.yaml
kubectl exec s0-0 -- cat /var/lib/s0/caddy/pki/authorities/local/root.crt > ca.crt
```

- Programs in the cluster use `https://s0.default.svc.cluster.local`. For another namespace or name, change `S0_NAME`.
- **Don't raise `replicas` in this file.** That makes separate stores, not a cluster.

**A cluster:** three pods with two volumes each, on three nodes. All three show the same certificate, so you bring one for the name `s0`, for example from cert-manager.

```sh
kubectl create secret tls s0-tls --cert=tls.crt --key=tls.key
kubectl create secret generic s0-root --from-literal=user=NAME --from-literal=password=SECRET \
    --from-literal=bootstrap=$(openssl rand -hex 16)
kubectl apply -f deploy/kubernetes/cluster.yaml
kubectl exec s0-0 -- s0-entrypoint status
```

- Programs in the same namespace use `https://s0`. For other names, change `S0_NAME` and the certificate.
- **More than three machines:** not tried yet on Kubernetes.
- **An update** restarts one pod after the other. It only waits 30 seconds after each one is ready, not until `status` is fine. After a long stop of a machine, look at `status` first.

For both, the volumes stay when you delete the StatefulSet. An upgrade is a new `image:`.

## Limits

- **s0 believes its proxy about who the client is.** On a machine with systemd, any program there can claim to be the proxy. It still needs a key.
- **The certificate has one name,** so bucket names in the host name (`--domain`) don't work through the proxy yet.
- **Adding a data folder** to a machine doesn't work in the server yet.

## Tests

```sh
deploy/test/container.sh     # about a minute
deploy/test/systemd.sh       # about 40 seconds
deploy/test/cluster.sh       # about two minutes, three containers
deploy/test/systemd-cluster.sh   # about three minutes, three machines with systemd
deploy/test/kubernetes.sh    # about six minutes, on k3s in a container. `one` or `cluster` runs a part
```

They use boto3 over HTTPS, with 20 awkward object names, a multipart upload, and stops and kills under load. All confirmed writes have to be there afterwards. Each result below is one run on one cloud machine, on 2026-12-24.

| Tested | Result |
|---|---|
| Container: stop, kill, new container, either program dying | All 1,117 confirmed writes there |
| systemd on Ubuntu 22.04: kill, upgrade, missing disks, remove and install again. Before the cluster options also on 24.04 | All 949 confirmed writes there |
| Kubernetes, on k3s 1.33 with one node: pod deleted, pod killed, deleted and applied again | All 1,144 confirmed writes there |
| Three containers: the leader killed, then all three at once | All 8,143 confirmed writes there |
| Three machines with systemd on Ubuntu 24.04: installed in 15 s by script, one cut off from the network, all restarted, upgraded one by one | All 8,189 confirmed writes there |
| The same three: both disks of one machine swapped for blank ones, one after the other | Healthy again 12 s and 9 s after the start. With another machine stopped, all 8,189 writes there |
| Kubernetes cluster, on k3s with one node: the leader's pod lost, a rolling restart, all pods lost at once and back with new addresses | All 19,191 confirmed writes there. No client error, longest pause 3.2 s. An earlier run had one error in the rolling restart |
| Encryption key: made once, kept by a second install and a new container, the same on all machines of a cluster. Missing or wrong: refused | Yes, in all six tests. The root secret key isn't found in the data folders. Without a key, the same search finds it |
| The binary starts on Debian 12 and Rocky Linux 9 | Yes, with an earlier build. The installer wasn't run there |

**Not tested:** separate computers and real networks (all machines were containers on one), power cuts, a machine lost for good, Let's Encrypt, your own certificates with `install.sh`, SELinux, IPv6, speed through the proxy, and an upgrade between two different versions.
