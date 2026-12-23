SYS=rustfs; . ./lib.sh; . rustfs/env; N=1.1.0
echo "### BASELINE one machine down, not expanded"; SETTLE=20 timeout 60 python3 spof.py rustfs3
probe_on $SYS-probe
echo "### REPLACE DISK rustfs2/d1"
objs(){ (cd $W/m/rustfs2/$1/bench 2>/dev/null && find big small -name xl.meta | wc -l); }
b=$(objs d1); echo "objects with a shard on the disk: $b"; A=$(now); killdisk rustfs2/d1; sleep 12
say "status 12s after disk death:"; rc admin info cluster r 2>&1 | grep -E 'Disks:|rustfs2:|Drives:'; docker logs --since 14s rustfs2 2>&1 | grep -ciE 'error|warn' | sed 's/^/log lines error|warn: /'
S=$(now); docker stop -t 10 rustfs2 >/dev/null; rmdisk rustfs2/d1; mkdisk rustfs2/d1; chown 10001:10001 $W/m/rustfs2/d1; docker start rustfs2 >/dev/null; wait_ok 30 curl -fsS http://10.77.0.22:9000/health/ready; say "node ready $(el $S)s after stop"
full(){ [ "$(objs d1)" -ge "$b" ]; }; wait_ok 75 full && say "all $b old shards back $(el $S)s after swap, no command given" || { say "after 75s: $(objs d1)/$b shards back unaided"; rc admin heal status r 2>&1 | head -12; H=$(now); rc admin heal start r --bucket bench --scan-mode normal 2>&1 | head -4; wait_ok 60 full && say "back $(el $H)s after heal command" || say "after heal command 60s: $(objs d1)/$b"; }
B=$(now); rep "dead disk + swap" $A $B n2
echo "### UPGRADE"; A=$(now)
for n in 1 2 3 4; do a=$(now); docker stop -t 10 rustfs$n >/dev/null; docker rm rustfs$n >/dev/null; sh rustfs/run.sh $n $N; wait_ok 40 curl -fsS http://10.77.0.2$n:9000/health/ready || say "n$n not ready"; b=$(now); say "n$n ready $(echo "$b-$a"|bc)s"; rep "upgrade n$n" $a $b n$n; done; say "upgrade total $(el $A)s"; rc admin info cluster r 2>&1 | grep -E 'Version:|Disks:' | sort | uniq -c
probe_off; echo "### VERIFY"; python3 s3.py verify log/$SYS-probe.jsonl
