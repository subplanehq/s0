. ./lib.sh; O=${1:-v2.5.0}
for n in 1 2 3; do mkdisk garage$n/meta; mkdisk garage$n/data; done
T0=$(now); SEC=$(openssl rand -hex 32)
for n in 1 2 3; do cat > garage/g$n.toml <<X
metadata_dir = "/var/lib/garage/meta"
data_dir = "/var/lib/garage/data"
db_engine = "lmdb"
metadata_auto_snapshot_interval = "6h"
replication_factor = 3
rpc_bind_addr = "0.0.0.0:3901"
rpc_public_addr = "10.77.0.1$n:3901"
rpc_secret = "$SEC"
[s3_api]
s3_region = "garage"
api_bind_addr = "0.0.0.0:3900"
[admin]
api_bind_addr = "0.0.0.0:3903"
X
done
cat > garage/run.sh <<'X'
# run.sh node version
docker run -d --name garage$1 --network a4 --ip 10.77.0.1$1 --restart unless-stopped -v $PWD/garage/g$1.toml:/etc/garage.toml:ro -v /srv/a4/m/garage$1:/var/lib/garage:rslave dxflrs/garage:$2 >/dev/null
X
for n in 1 2 3; do sh garage/run.sh $n $O; done
G="docker exec garage1 /garage"; wait_ok 30 $G status; say "daemons up $(el $T0)s"
for n in 2 3; do $G node connect $(docker exec garage$n /garage node id -q) ; done 2>&1 | grep -v INFO
for n in 1 2 3; do $G layout assign $(docker exec garage$n /garage node id -q 2>/dev/null | cut -d@ -f1) -z z$n -c 1500M -t n$n; done 2>&1 | grep -v INFO | tail -1
$G layout apply --version 1 2>&1 | tail -2
K=$($G key create app 2>/dev/null); AK=$(echo "$K"|awk '/Key ID/{print $3}'); SK=$(echo "$K"|awk '/Secret key/{print $3}')
$G bucket create bench >/dev/null 2>&1; $G bucket allow --read --write --owner bench --key app >/dev/null 2>&1
cat > garage/env <<X
export AK=$AK SK=$SK REGION=garage EPS=n1=http://10.77.0.11:3900,n2=http://10.77.0.12:3900,n3=http://10.77.0.13:3900
X
. garage/env; wait_ok 25 python3 s3.py ping && say "INSTALL OK $(el $T0)s" || { say FAIL; python3 s3.py ping; }
python3 s3.py load; $G status 2>/dev/null; docker stats --no-stream --format '{{.Name}} {{.MemUsage}}'
