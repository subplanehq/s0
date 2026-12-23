. ./lib.sh; O=${1:-1.0.7}
for n in 1 2 3 4; do for d in 1 2 3 4; do mkdisk rustfs$n/d$d; done; chown -R 10001:10001 $W/m/rustfs$n; done
T0=$(now)
cat > rustfs/common.env <<X
RUSTFS_ACCESS_KEY=a4admin
RUSTFS_SECRET_KEY=$(openssl rand -hex 20)
RUSTFS_ADDRESS=:9000
RUSTFS_CONSOLE_ENABLE=true
RUSTFS_CONSOLE_ADDRESS=:9001
RUSTFS_OBS_LOGGER_LEVEL=warn
X
echo 'http://rustfs{1...4}:9000/data/d{1...4}' > rustfs/volumes
for n in 1 2 3 4; do sh rustfs/run.sh $n $O; done; say "containers started $(el $T0)s"
. rustfs/common.env; cat > rustfs/env <<X
export AK=$RUSTFS_ACCESS_KEY SK=$RUSTFS_SECRET_KEY REGION=us-east-1 EPS=n1=http://10.77.0.21:9000,n2=http://10.77.0.22:9000,n3=http://10.77.0.23:9000,n4=http://10.77.0.24:9000
rc(){ docker exec -e RC_HOST_r=http://\$AK:\$SK@rustfs\${VIA:-1}:9000 rustfs\${VIA:-1} rc "\$@"; }
X
. rustfs/env; wait_ok 60 python3 s3.py ping && say "INSTALL OK $(el $T0)s" || { say FAIL; python3 s3.py ping; docker logs --tail 5 rustfs1; }
python3 s3.py load; docker stats --no-stream --format '{{.Name}} {{.MemUsage}}' | grep rustfs
rc admin info cluster r 2>&1 | head -40; rc admin pool list r 2>&1 | head; rc admin heal status r 2>&1 | head -20
