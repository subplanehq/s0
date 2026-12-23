. ./lib.sh; O=${1:-4.58}
for n in 1 2 3; do for d in d1 d2 meta; do mkdisk seaweed$n/$d; done; done
T0=$(now); SK=$(openssl rand -hex 20)
echo '{"identities":[{"name":"app","credentials":[{"accessKey":"a4app","secretKey":"'$SK'"}],"actions":["Admin","Read","Write","List","Tagging"]}]}' > seaweed/s3.json
for n in 1 2 3; do sh seaweed/run.sh $n $O; done
cat > seaweed/env <<X
export AK=a4app SK=$SK REGION=us-east-1 EPS=n1=http://10.77.0.31:8333,n2=http://10.77.0.32:8333,n3=http://10.77.0.33:8333
wsh(){ echo "\$*" | docker exec -i seaweed\${VIA:-1} weed shell -master=10.77.0.31:9333,10.77.0.32:9333,10.77.0.33:9333 2>&1 | grep -v '^I'; }
vols(){ for i in 1 2 3 4; do find $W/m/seaweed\$i -name '*.dat' 2>/dev/null | sed 's#.*/##; s/\.dat//' | sort -u | sed "s/^/n\$i /"; done; }
copies(){ vols | awk '{c[\$2]++} END{for(v in c)h[c[v]]++; for(k in h) printf "%d volumes with %d cop%s  ",h[k],k,k==1?"y":"ies"; print ""}'; }
X
. seaweed/env; wait_ok 60 python3 s3.py ping && say "INSTALL OK $(el $T0)s" || { say FAIL; python3 s3.py ping; docker logs --tail 5 seaweed1; }
python3 s3.py load; python3 s3.py verify; copies; docker stats --no-stream --format '{{.Name}} {{.MemUsage}}' | grep seaweed
