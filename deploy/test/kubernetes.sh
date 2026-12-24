#!/bin/bash
# On a one-node k3s in a container: kubernetes/s0.yaml, with lost pods under load, deleted and applied again.
# Then cluster.yaml, with a machine lost under load, a rolling restart, and all pods lost at once.
# Needs Docker, python3 with boto3, openssl, and an image from build.sh. Removes what it made.
#   kubernetes.sh one | cluster      only that part
set -euo pipefail
cd "$(dirname "$0")/.."
k3s=rancher/k3s:v1.33.4-k3s1
image="$(sed -n 's/^ *image: //p' kubernetes/s0.yaml)"
work="$(mktemp -d)"
port="${PORT:-19446}"
m="s0-kubernetes-test-$$"
finish() {
    status=$?
    [ "$status" = 0 ] || { k get pods,pvc -A; k describe pod s0-0 | tail -20; for p in $(k get pods -o name); do k logs "$p" --tail 20; done; } >&2 || true
    docker rm -fv "$m" >/dev/null 2>&1; rm -rf "$work"; exit "$status"
}
trap finish EXIT
say() { echo "== $*"; }
k() { docker exec -i "$m" kubectl "$@"; }
client() { AWS_ACCESS_KEY_ID=testroot AWS_SECRET_ACCESS_KEY=testroot-secret python3 test/client.py "https://localhost:$port" "$work/ca.crt" "$1" "$work/notes"; }
ready() { for _ in $(seq 180); do k wait --for=condition=Ready pod/s0-0 --timeout=1s >/dev/null 2>&1 && return; sleep 0.5; done; echo "the pod isn't ready" >&2; return 1; }
uid() { k get pod s0-0 -o 'jsonpath={.metadata.uid}/{.status.containerStatuses[0].restartCount}'; }

say "a cluster"
docker run -d --name "$m" --privileged --tmpfs /run --tmpfs /var/run -p "127.0.0.1:$port:30443" "$k3s" server --disable traefik,metrics-server >/dev/null
# Some cloud machines, containers and CI runners may not lower a program's out-of-memory score, and then no pod starts.
# containerd has a setting for that. It goes into a copy of the settings that k3s made.
conf=/var/lib/rancher/k3s/agent/etc/containerd
for _ in $(seq 100); do docker exec "$m" test -s $conf/config.toml 2>/dev/null && break; sleep 0.3; done
docker exec "$m" sh -c "sed \"/^\[plugins.'io.containerd.cri.v1.runtime'\]/a restrict_oom_score_adj = true\" $conf/config.toml > $conf/config-v3.toml.tmpl && grep -q restrict_oom $conf/config-v3.toml.tmpl"
docker restart -t 5 "$m" >/dev/null
# The node gets its images from this machine, so it needs no registry.
need=("$image" rancher/mirrored-pause:3.6 rancher/local-path-provisioner:v0.0.31 rancher/mirrored-library-busybox:1.36.1 rancher/mirrored-coredns-coredns:1.12.3)
for i in "${need[@]:1}"; do docker image inspect "$i" >/dev/null 2>&1 || docker pull -q "$i" >/dev/null; done
for _ in $(seq 100); do docker exec "$m" ctr version >/dev/null 2>&1 && break; sleep 0.3; done
docker save --platform linux/amd64 "${need[@]}" | docker exec -i "$m" ctr -n k8s.io images import - >/dev/null
for _ in $(seq 100); do k get serviceaccount default >/dev/null 2>&1 && break; sleep 0.3; done

printf 's0-keys 1\ns0 1 raw %s\n' "$(openssl rand -base64 32)" | k create secret generic s0-keys --from-file=keys=/dev/stdin
sealed() { # PODS: all have the same key, and the root secret key isn't on their disks
    for p in "$@"; do
        k logs "$p" | sed -n 's/^s0: encryption key .*print //p' | sort -u >> "$work/prints"
        if k exec "$p" -- sh -c 'grep -rqaF testroot-secret /data*'; then echo "the root secret key is on a disk of $p" >&2; return 1; fi
    done
    [ "$(wc -l < "$work/prints")" -ge $# ] && [ "$(sort -u "$work/prints" | wc -l)" = 1 ]
    echo "one encryption key, print $(tail -1 "$work/prints")"
}

if [ "${1:-one}" = one ]; then
say "apply"
k create secret generic s0-root --from-literal=user=testroot --from-literal=password=testroot-secret
# To this test the cluster is localhost, on a port of the node.
sed 's/value: s0.default.svc.cluster.local/value: localhost/; s/^  selector: { app: s0 }$/&\n  type: NodePort/; s/targetPort: https }/targetPort: https, nodePort: 30443 }/' kubernetes/s0.yaml > "$work/s0.yaml"
k apply -f - < "$work/s0.yaml"
ready
k exec s0-0 -- cat /var/lib/s0/caddy/pki/authorities/local/root.crt > "$work/ca.crt"
client write
client verify
sealed s0-0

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
sealed s0-0
k delete -f - < "$work/s0.yaml" >/dev/null
k delete pvc --all --wait=true >/dev/null
k delete secret s0-root >/dev/null
rm "$work"/notes*
fi

if [ "${1:-cluster}" = cluster ]; then
all_ready() { for _ in $(seq 180); do [ "$(k get pods -l app=s0 -o 'jsonpath={.items[*].status.containerStatuses[0].ready}')" = "true true true" ] && return; sleep 0.5; done; echo "the pods aren't ready" >&2; return 1; }
safe() { for _ in $(seq 180); do k exec "$1" -- s0-entrypoint status > "$work/status" 2>/dev/null || true; grep -q '^OK' "$work/status" && grep -q 'any one machine may be lost' "$work/status" && return; sleep 0.5; done; cat "$work/status" >&2; return 1; }

say "a cluster of three pods"
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 2 -subj /CN=s0 -addext subjectAltName=DNS:s0,DNS:localhost -keyout "$work/tls.key" -out "$work/ca.crt" 2>/dev/null
chmod 644 "$work/tls.key"
docker cp -q "$work/tls.key" "$m:/tmp/tls.key"; docker cp -q "$work/ca.crt" "$m:/tmp/tls.crt"
k create secret tls s0-tls --cert=/tmp/tls.crt --key=/tmp/tls.key
k create secret generic s0-root --from-literal=user=testroot --from-literal=password=testroot-secret --from-literal=bootstrap=only-for-this-test-0123
# This cluster has one node, and to this test it is localhost.
sed 's/DoNotSchedule/ScheduleAnyway/; s/name: S0_NAME, value: s0 }/name: S0_NAME, value: localhost }/; s/cpu: "1", memory: 2Gi/cpu: 100m, memory: 256Mi/; 0,/^  selector: { app: s0 }$/s//&\n  type: NodePort/; s/targetPort: https }/targetPort: https, nodePort: 30443 }/' kubernetes/cluster.yaml > "$work/cluster.yaml"
k apply -f - < "$work/cluster.yaml"
all_ready; safe s0-0
grep -E '^(machines|protection)' "$work/status"
client write
client verify
sealed s0-0 s0-1 s0-2

leader="$(sed -n 's/.*, \(s0-[012]\) leads.*/\1/p' "$work/status")"
say "$leader leads, and its pod is lost under load"
LOAD_SECONDS=25 client load & load=$!
sleep 4
k delete pod "$leader" --grace-period=0 --force >/dev/null 2>&1
wait "$load"
all_ready
client verify

say "a rolling restart under load"
LOAD_SECONDS=60 client load & load=$!
k rollout restart statefulset/s0
k rollout status statefulset/s0 --timeout=240s | tail -1
wait "$load"
client verify

say "all pods are lost at once, and get new addresses"
k get pods -l app=s0 -o 'jsonpath={.items[*].status.podIP}{"\n"}'
k delete pod -l app=s0 --grace-period=0 --force >/dev/null 2>&1
sleep 2; all_ready
k get pods -l app=s0 -o 'jsonpath={.items[*].status.podIP}{"\n"}'
client verify
sealed s0-0 s0-1 s0-2
fi
echo "all passed"
