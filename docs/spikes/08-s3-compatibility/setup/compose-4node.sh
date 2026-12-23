#!/bin/bash
# RustFS behind MinIO's official 4-node file, adding one change at a time
D=$(mktemp -d); S=/home/user/minio/minio/docs/orchestration/docker-compose
cp $S/docker-compose.yaml $D; sed '/listen  *\[::\]/d' $S/nginx.conf > $D/nginx.conf; cd $D
F="-p diag -f docker-compose.yaml -f ov.yaml"
r(){ echo "== $1"; { echo services:; for i in 1 2 3 4; do echo "  minio$i:"; echo "    environment: {MINIO_ROOT_USER: adminuser, MINIO_ROOT_PASSWORD: adminpass123$2}"; done; } > ov.yaml
docker compose $F up -d --pull never >/dev/null 2>&1; sleep ${W:-24}
docker compose $F ps -a --format '{{.Service}} {{.Status}}' 2>/dev/null| tr '\n' ';'; echo; docker compose $F logs minio1 2>&1 | grep FATAL | cut -c1-330 | tail -1
docker run --rm --network diag_default --entrypoint bash quay.io/minio/mc:latest -c "mc alias set y http://minio1:9000 adminuser adminpass123 2>&1|tail -1|cut -c1-120; mc admin info y 2>&1| grep -iE 'drives|ERR'|cut -c1-120"; docker compose $F down -v >/dev/null 2>&1; }
r "+ same-disk check off" ', RUSTFS_VOLUMES: " ", RUSTFS_UNSAFE_BYPASS_DISK_CHECK: "true"'
