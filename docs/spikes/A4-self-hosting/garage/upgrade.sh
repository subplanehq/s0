SYS=garage; . ./lib.sh; . garage/env; probe_on $SYS-probe; A=$(now)
for n in 1 2 3; do a=$(now); docker rm -f garage$n >/dev/null; sh garage/run.sh $n v2.6.0; up(){ [ $(docker exec garage$n /garage status 2>/dev/null | sed '/FAILED/,$d' | grep -c 'v2\.') = 3 ]; }; wait_ok 40 up && r=healthy || r=TIMEOUT; b=$(now); say "n$n $r $(echo "$b-$a"|bc)s"; rep "upgrade n$n" $a $b n$n; sleep 2; done
say "upgrade total $(el $A)s"; docker exec garage1 /garage status 2>/dev/null; probe_off; python3 s3.py verify log/$SYS-probe.jsonl
