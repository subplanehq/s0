# Installing s0 on one machine

**Date:** 2026-12-24
**Status:** one machine works, as a container, with systemd and on Kubernetes. Clusters aren't here yet. Nothing is published, so build the packages first. s0 is a preview: no outside security audit has happened.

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

- **Several disks:** mount each one, and list them as the command: `server --data /data1 --data /data2`.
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

## Kubernetes

One pod with its own volumes. The nodes need the image: put it in your own registry and change `image:`, or load it into each node.

```sh
kubectl create secret generic s0-root --from-literal=user=NAME --from-literal=password=SECRET
kubectl apply -f deploy/kubernetes/s0.yaml
kubectl exec s0-0 -- cat /var/lib/s0/caddy/pki/authorities/local/root.crt > ca.crt
```

- Programs in the cluster use `https://s0.default.svc.cluster.local`. For another namespace or name, change `S0_NAME`.
- **Don't raise `replicas`.** That makes separate stores, not a cluster.
- The volumes stay when you delete the StatefulSet. An upgrade is a new `image:`, with a pause.

## Limits

- **s0 sees every client as 127.0.0.1 over plain HTTP,** because it has no setting yet for a proxy that it may believe. So don't rely on policies about source addresses or TLS. Keys that clients send themselves (SSE-C) are refused.
- **The container's health check only sees whether both ports answer,** until `s0 health` is in the server.
- **The certificate has one name,** so bucket names in the host name (`--domain`) don't work through the proxy yet.
- **Adding or replacing a data folder** doesn't work in the server yet.

## Tests

```sh
deploy/test/container.sh     # about 40 seconds
deploy/test/systemd.sh       # about 40 seconds
deploy/test/kubernetes.sh    # about a minute, on k3s in a container
```

They use boto3 over HTTPS, with 20 awkward object names, a multipart upload, and stops and kills under load. All confirmed writes have to be there afterwards. Each result below is one run on one cloud machine, on 2026-12-24.

| Tested | Result |
|---|---|
| Container: first start until healthy | 1.5 s |
| Container: stop, kill, new container, either program dying | All 2,051 confirmed writes there |
| systemd on Ubuntu 24.04 and 22.04: kill, upgrade, missing disks, remove and install again | All 1,227 and 1,413 confirmed writes there |
| Kubernetes, on k3s 1.33 with one node: pod deleted, pod killed, deleted and applied again | All 1,082 confirmed writes there |
| The binary starts on Debian 12 and Rocky Linux 9 | Yes. The installer wasn't run there |

**Not tested:** power cuts, a real reboot (the machines were containers), Let's Encrypt, your own certificates, SELinux, IPv6, speed through the proxy, and an upgrade between two different versions.
