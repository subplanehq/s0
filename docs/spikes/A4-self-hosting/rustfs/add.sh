# add.sh <new-node-list> <new-volumes-expr>: documented cold expansion. All nodes stop, all start with the longer volume list.
SYS=rustfs; . ./lib.sh; . rustfs/env; V=${VER:-1.0.7}
for n in $1; do for d in 1 2 3 4; do mkdisk rustfs$n/d$d; done; chown -R 10001:10001 $W/m/rustfs$n; done
probe_on $SYS-probe; A=$(now)
cp rustfs/volumes rustfs/volumes.old; echo "$(cat rustfs/volumes.old) $2" > rustfs/volumes; cat rustfs/volumes
docker stop -t 10 rustfs1 rustfs2 rustfs3 rustfs4 >/dev/null; docker rm rustfs1 rustfs2 rustfs3 rustfs4 >/dev/null
for n in 1 2 3 4 $1; do sh rustfs/run.sh $n $V & done; wait %2 %3 %4 %5 2>/dev/null
wait_ok 40 python3 s3.py ping && say "ADD OK, S3 back $(el $A)s after stop" || say "ADD FAILED after 40s"
B=$(now); probe_off; rep add $A $B none
rc admin pool list r 2>&1 | grep -vE 'Metadata|Capacity:|Decom'; docker logs --tail 200 rustfs1 2>&1 | grep -iE 'error|fatal|invalid|mismatch' | cut -c1-300 | sort | uniq -c | sort -rn | head -5
