SYS=seaweed; . ./lib.sh; . seaweed/env; N=4.59
ready(){ curl -fsS http://10.77.0.3$1:8333/healthz; }
nv(){ find $W/m/seaweed$1 -name '*.dat' 2>/dev/null | wc -l; }
probe_on $SYS-probe
echo "### ADD MACHINE"; A=$(now); for d in d1 d2 meta; do mkdisk seaweed4/$d; done; sh seaweed/run.sh 4 4.58
seen(){ wsh volume.list | grep -q 'DataNode 10.77.0.34:8080'; }; wait_ok 30 seen && say "joined $(el $A)s"; sleep 15; say "volumes on n4 before any command: $(nv 4)"
R=$(now); wsh "lock; volume.balance -apply; unlock" | tail -4; sleep 2; say "after volume.balance ($(el $R)s): n1=$(nv 1) n2=$(nv 2) n3=$(nv 3) n4=$(nv 4)"; copies; B=$(now); rep add $A $B n4
echo "### REPLACE DISK seaweed2/d2"; lost=$(find $W/m/seaweed2/d2 -name '*.dat' | sed 's#.*/##' | tr '\n' ' '); echo "volumes on it: $lost"; A=$(now); killdisk seaweed2/d2; sleep 12
say "status 12s after disk death:"; wsh volume.list | grep -A1 -E 'DataNode 10.77.0.32:8080 hdd'; docker logs --since 14s seaweed2 2>&1 | grep -iE '^[EW]|error' | cut -c1-200 | sort -u | head -3
S=$(now); docker stop -t 10 seaweed2 >/dev/null; rmdisk seaweed2/d2; mkdisk seaweed2/d2; docker start seaweed2 >/dev/null; wait_ok 40 ready 2 && say "node ready $(el $S)s after stop"
sleep 30; say "30s later, no command: $(copies)"
R=$(now); wsh "lock; volume.fix.replication -apply; unlock" | tail -5; two(){ ! copies | grep -q '1 copy'; }; wait_ok 40 two && say "all volumes have 2 copies $(el $R)s after fix.replication: $(copies)" || say "still: $(copies)"; B=$(now); rep "dead disk + swap" $A $B n2
echo "### UPGRADE"; A=$(now)
for n in 1 2 3 4; do a=$(now); docker stop -t 10 seaweed$n >/dev/null; docker rm seaweed$n >/dev/null; sh seaweed/run.sh $n $N; if [ $n = 4 ]; then sleep 1; wait_ok 40 curl -fsS http://10.77.0.34:8080/healthz; else wait_ok 40 ready $n; fi || say "n$n not ready"; b=$(now); say "n$n ready $(echo "$b-$a"|bc)s"; sleep 6; rep "upgrade n$n (+6s)" $a $(now) n$n; done; say "upgrade total $(el $A)s"; docker ps --format '{{.Names}} {{.Image}}' | grep seaweed
probe_off; echo "### VERIFY"; copies; python3 s3.py verify log/$SYS-probe.jsonl
