# Installing s0

**Date:** 2026-12-24
**Status:** one machine works as a container, with systemd and on Kubernetes. A cluster of three works with systemd, on Kubernetes, and as containers on one computer to try it out. Nothing is published, so build the packages first. s0 is a preview: no outside security audit has happened.

```sh
deploy/build.sh     # needs Blood 0.0.19 and Docker
```

It makes the image `s0:0.1.0` and `.blood/deploy/s0-0.1.0-linux-x86_64.tar.gz`.

**s0 comes with a second program, the Caddy proxy.** It speaks HTTPS to clients and passes requests to s0 inside the machine, because Blood's own TLS isn't audited. s0 itself can't be reached from outside.

## Container

```sh
cd deploy
docker compose up -d
docker compose logs s0                 # shows the root key, once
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
| `MINIO_ROOT_USER`, `MINIO_ROOT_PASSWORD` | The root key. Without them, s0 makes one, and it stays in the container's log. With `_FILE` at the end, they name a file with the value |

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
- **Settings** are in `/etc/s0/s0.env`, the root key in `/etc/s0/root.env`, and the certificate for clients in `/etc/s0/ca.crt`.
- **Upgrade:** run the new package's `install.sh` without options. There is a pause while s0 restarts.
- **Remove:** `install.sh --remove`. Data, keys and settings stay.
- **If a disk isn't mounted, s0 doesn't start.** Otherwise it would begin an empty store on the system disk. Mount it, then `systemctl start s0`.
- **To replace a dead disk,** mount a blank one with a file system at the same path and restart s0. It fills the disk again by itself. Without a new disk at hand, add `--lost-disk DIR` to `S0_ARGS`, take that folder out of `S0_DATA` and out of `/etc/systemd/system/s0.service.d/data.conf`, and run `systemctl daemon-reload`. That way isn't tested here.

## A cluster

**Real machines:** three or more with systemd, on a private network, with two or more disks each. Port 9001 has to be open between them, and only there: that traffic isn't audited.

```sh
# machine 1
sudo ./install.sh --data /mnt/disk1 --data /mnt/disk2 --address 10.0.0.1 --internal 10.0.0.1
sudo sh -c 'set -a; . /etc/s0/root.env; s0 token create --count 2'
# machine 2, and the same on machine 3 with its own address
sudo ./install.sh --data /mnt/disk1 --data /mnt/disk2 --address 10.0.0.2 --internal 10.0.0.2 --join TOKEN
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

Put the three settings into `.env` to keep them. If the network `10.88.77.0/24` is taken, set `S0_SUBNET` to its first three numbers.

## Kubernetes

The nodes need the image: put it in your own registry and change `image:`, or load it into each node.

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
deploy/test/container.sh     # about 40 seconds
deploy/test/systemd.sh       # about 40 seconds
deploy/test/cluster.sh       # about two minutes, three containers
deploy/test/systemd-cluster.sh   # about three minutes, three machines with systemd
deploy/test/kubernetes.sh    # about six minutes, on k3s in a container. `one` or `cluster` runs a part
```

They use boto3 over HTTPS, with 20 awkward object names, a multipart upload, and stops and kills under load. All confirmed writes have to be there afterwards. Each result below is one run on one cloud machine, on 2026-12-24.

| Tested | Result |
|---|---|
| Container: stop, kill, new container, either program dying | All 1,860 confirmed writes there |
| systemd on Ubuntu 22.04: kill, upgrade, missing disks, remove and install again. Before the cluster options also on 24.04 | All 1,551 confirmed writes there |
| Kubernetes, on k3s 1.33 with one node: pod deleted, pod killed, deleted and applied again | All 1,364 confirmed writes there |
| Three containers: the leader killed, then all three at once | All 5,851 confirmed writes there. No client error on another machine, longest pause 3.2 s |
| Three machines with systemd on Ubuntu 24.04: installed in 15 s by script, one cut off from the network, all restarted, upgraded one by one | All 6,990 confirmed writes there. No client error on another machine, longest pause 3.2 s |
| The same three: both disks of one machine swapped for blank ones, one after the other | Healthy again 11 s and 10 s after the start. With another machine stopped, all 6,990 writes there |
| Kubernetes cluster, on k3s with one node: the leader's pod lost, a rolling restart, all pods lost at once and back with new addresses | All 20,914 confirmed writes there. One client error in the rolling restart, longest pause 2.1 s |
| The binary starts on Debian 12 and Rocky Linux 9 | Yes, with an earlier build. The installer wasn't run there |

**Not tested:** separate computers and real networks (all machines were containers on one), power cuts, a machine lost for good, Let's Encrypt, your own certificates with `install.sh`, SELinux, IPv6, speed through the proxy, and an upgrade between two different versions.
