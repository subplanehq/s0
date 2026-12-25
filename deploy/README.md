# Installing s0

s0 is a preview, and nothing is published yet, so build the packages first. This needs Blood 0.0.22 and Docker:

```sh
deploy/build.sh     # the image s0:0.1.0 and .blood/deploy/s0-0.1.0-linux-x86_64.tar.gz
```

Clients connect over HTTPS to a proxy (Caddy) that comes with s0, because Blood's own TLS isn't audited.

## Back up the encryption key

s0 seals all users' secret keys with a key file. **Copy it to a safe place away from the cluster and from backups of the data. If it is lost, those secret keys are lost too, and so are objects you chose to encrypt.**

| Install | Key file |
|---|---|
| systemd | `/etc/s0/keys` |
| Container | `/var/lib/s0/keys`. `docker compose down -v` deletes it |
| Kubernetes | The secret `s0-keys`, which you make yourself |

Every machine of a cluster needs the same file. With a missing or wrong one, s0 doesn't start: put the right one back. If it is gone for good, see `s0 help encryption`.

## One machine

**Linux with systemd.** Needs a processor from about 2013 or newer and glibc 2.34. Give each data folder a disk of its own.

```sh
tar xzf s0-0.1.0-linux-x86_64.tar.gz && cd s0-0.1.0-linux-x86_64
sudo ./install.sh --data /mnt/disk1 --data /mnt/disk2 --address s3.example.lan
```

Clients have to trust `/etc/s0/ca.crt`. Settings are in `/etc/s0/s0.env`, the root key in `/etc/s0/root.env`. To upgrade, run the new package's `install.sh` without options. `--help` shows the rest, such as your own certificate.

**Docker Compose.** Serves `https://localhost:9443`, to this machine only.

```sh
cd deploy && docker compose up -d
docker compose logs s0                 # shows the root key, once
(umask 077; docker compose exec -T s0 cat /var/lib/s0/keys > s0-keys.backup)
docker compose cp s0:/var/lib/s0/caddy/pki/authorities/local/root.crt ca.crt
AWS_CA_BUNDLE=ca.crt aws --endpoint-url https://localhost:9443 s3 mb s3://first
```

Settings go into `.env`: `S0_NAME` (the name clients use), `S0_PUBLISH=0.0.0.0:9443` (opens it to the network), `S0_DATA` (a folder that belongs to user 10001), `S0_TLS` (`internal`, an e-mail address for Let's Encrypt, or the paths of a certificate and its key inside the container), and `MINIO_ROOT_USER` with `MINIO_ROOT_PASSWORD`.

## Three machines

Use a private network. Port 9001 must be open between the machines, and only there. Give each two or more disks: if every machine has only one and all fail at once, confirmed changes are lost.

```sh
# machine 1
sudo ./install.sh --data /mnt/disk1 --data /mnt/disk2 --address 10.0.0.1 --internal 10.0.0.1
sudo sh -c 'set -a; . /etc/s0/root.env; s0 token create --count 2'
# copy /etc/s0/keys to machines 2 and 3 as /root/s0-keys. On each, with its own address:
sudo ./install.sh --data /mnt/disk1 --data /mnt/disk2 --address 10.0.0.2 --internal 10.0.0.2 --join TOKEN --keys /root/s0-keys
sudo rm /root/s0-keys
# machine 1: wait until this says that any one machine may be lost
sudo sh -c 'set -a; . /etc/s0/root.env; s0 status'
```

Every machine serves clients, so put a load balancer in front or give clients all addresses. Each machine has its own `ca.crt`, and clients need all of them. Upgrade one machine at a time, and go on once `s0 status` is fine.

To try a cluster on one computer, set `MINIO_ROOT_USER`, `MINIO_ROOT_PASSWORD` and `S0_BOOTSTRAP_SECRET` (16 random characters or more) in `deploy/.env`, then run `docker compose -f compose.cluster.yaml up -d` there.

## Kubernetes

Put the image where your nodes can pull it, and change `image:` in the file you use. Then make the secrets:

```sh
(umask 077; printf 's0-keys 1\ns0 1 raw %s\n' "$(openssl rand -base64 32)" > keys)    # only once: old volumes need the old file
kubectl create secret generic s0-keys --from-file=keys                                  # then move the file to a safe place
kubectl create secret generic s0-root --from-literal=user=NAME --from-literal=password=SECRET \
    --from-literal=bootstrap=$(openssl rand -hex 16)
```

- **One machine:** `kubectl apply -f deploy/kubernetes/s0.yaml`. Clients use `https://s0.default.svc.cluster.local`.
- **Three machines on three nodes:** first `kubectl create secret tls s0-tls --cert=tls.crt --key=tls.key`, with a certificate for the name `s0`. Then `kubectl apply -f deploy/kubernetes/cluster.yaml`. Clients use `https://s0`.
