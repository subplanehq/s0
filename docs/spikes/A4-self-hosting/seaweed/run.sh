# run.sh node version
M=10.77.0.31:9333,10.77.0.32:9333,10.77.0.33:9333
if [ $1 -le 3 ]; then R="server -ip=10.77.0.3$1 -ip.bind=0.0.0.0 -master.dir=/data/meta -master.peers=$M -master.defaultReplication=001 -master.volumeSizeLimitMB=64 -dir=/data/d1,/data/d2 -volume.max=0 -filer -s3 -s3.config=/etc/s3.json"
else R="volume -ip=10.77.0.3$1 -ip.bind=0.0.0.0 -master=$M -dir=/data/d1,/data/d2 -max=0"; fi
docker run -d --name seaweed$1 --network a4 --ip 10.77.0.3$1 --restart unless-stopped -v $PWD/seaweed/s3.json:/etc/s3.json:ro -v /srv/a4/m/seaweed$1:/data:rslave --entrypoint /usr/bin/weed chrislusf/seaweedfs:$2 -logtostderr=true $R >/dev/null
