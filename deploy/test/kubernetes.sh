#!/bin/bash
# kubernetes/s0.yaml on a one-node k3s in a container: start, lost pods under load, delete and apply again.
# Needs Docker, python3 with boto3, and an image from build.sh. Removes what it made.
set -euo pipefail
cd "$(dirname "$0")/.."
k3s=rancher/k3s:v1.33.4-k3s1
image="$(sed -n 's/^ *image: //p' kubernetes/s0.yaml)"
work="$(mktemp -d)"
port="${PORT:-19446}"
m="s0-kubernetes-test-$$"
finish() {
    status=$?
    [ "$status" = 0 ] || { k get pods,pvc -A; k describe pod s0-0 | tail -20; k logs s0-0 --tail 20; } >&2 || true
    docker rm -fv "$m" >/dev/null 2>&1; rm -rf "$work"; exit "$status"
}
trap finish EXIT
say() { echo "== $*"; }
k() { docker exec -i "$m" kubectl "$@"; }
client() { AWS_ACCESS_KEY_ID=testroot AWS_SECRET_ACCESS_KEY=testroot-secret python3 test/client.py "https://localhost:$port" "$work/ca.crt" "$1" "$work/notes"; }
ready() { for _ in $(seq 180); do k wait --for=condition=Ready pod/s0-0 --timeout=1s >/dev/null 2>&1 && return; sleep 0.5; done; echo "the pod isn't ready" >&2; return 1; }
uid() { k get pod s0-0 -o 'jsonpath={.metadata.uid}/{.status.containerStatuses[0].restartCount}'; }

say "a cluster"
docker run -d --name "$m" --privileged --tmpfs /run --tmpfs /var/run -p "127.0.0.1:$port:30443" "$k3s" server --disable traefik,metrics-server,coredns >/dev/null
# Some cloud machines, containers and CI runners may not lower a program's out-of-memory score, and then no pod starts.
# containerd has a setting for that. It goes into a copy of the settings that k3s made.
conf=/var/lib/rancher/k3s/agent/etc/containerd
for _ in $(seq 100); do docker exec "$m" test -s $conf/config.toml 2>/dev/null && break; sleep 0.3; done
docker exec "$m" sh -c "sed \"/^\[plugins.'io.containerd.cri.v1.runtime'\]/a restrict_oom_score_adj = true\" $conf/config.toml > $conf/config-v3.toml.tmpl && grep -q restrict_oom $conf/config-v3.toml.tmpl"
docker restart -t 5 "$m" >/dev/null
# The node gets its images from this machine, so it needs no registry.
need=("$image" rancher/mirrored-pause:3.6 rancher/local-path-provisioner:v0.0.31 rancher/mirrored-library-busybox:1.36.1)
for i in "${need[@]:1}"; do docker image inspect "$i" >/dev/null 2>&1 || docker pull -q "$i" >/dev/null; done
for _ in $(seq 100); do docker exec "$m" ctr version >/dev/null 2>&1 && break; sleep 0.3; done
docker save --platform linux/amd64 "${need[@]}" | docker exec -i "$m" ctr -n k8s.io images import - >/dev/null
for _ in $(seq 100); do k get serviceaccount default >/dev/null 2>&1 && break; sleep 0.3; done

say "apply"
k create secret generic s0-root --from-literal=user=testroot --from-literal=password=testroot-secret
# To this test the cluster is localhost, on a port of the node.
sed 's/value: s0.default.svc.cluster.local/value: localhost/; s/^  selector: { app: s0 }$/&\n  type: NodePort/; s/targetPort: https }/targetPort: https, nodePort: 30443 }/' kubernetes/s0.yaml > "$work/s0.yaml"
k apply -f - < "$work/s0.yaml"
ready
k exec s0-0 -- cat /var/lib/s0/caddy/pki/authorities/local/root.crt > "$work/ca.crt"
client write
client verify

say "the pod is deleted under load"
client load & load=$!
sleep 2; old="$(uid)"
k delete pod s0-0 --wait=true
wait "$load"
ready
[ "$(uid)" != "$old" ]
client verify

say "the container is killed under load"
client load & load=$!
sleep 2; old="$(uid)"
k exec s0-0 -- bash -c 'for p in /proc/[0-9]*; do [ "$(cat $p/comm 2>/dev/null)" = s0 ] && kill -9 "${p#/proc/}"; done; true' || true
wait "$load"
for _ in $(seq 100); do [ "$(uid)" != "$old" ] && break; sleep 0.2; done
[ "$(uid)" != "$old" ]
ready
client verify

say "deleted and applied again: the volumes stayed"
k delete -f - < "$work/s0.yaml" --wait=true
k wait --for=delete pod/s0-0 --timeout=60s >/dev/null
k apply -f - < "$work/s0.yaml" >/dev/null
ready
client verify
echo "all passed"
