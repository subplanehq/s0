SYS=garage; . ./lib.sh; . garage/env; N=v2.6.0; G="docker exec garage1 /garage"
blocks(){ find $W/m/garage$1/data -type f ! -name '*marker*' 2>/dev/null | wc -l; }
allb(){ for i in 1 2 3 4; do echo -n "n$i=$(blocks $i) "; done; echo; }
ls0(){ (cd $W/m/garage$1/data 2>/dev/null && find . -type f ! -name '*marker*' | sed 's#.*/##; s/\..*//' | sort); }
ls0 1 > log/garage-preload.txt   # block names preloaded before the add
have(){ ls0 $1 | comm -12 - log/garage-preload.txt | wc -l; }
stable(){ local a=$(have $1); [ $a -gt 0 ] && sleep 5 && [ $a = $(have $1) ]; }
wait_ok 20 true; sleep 3; allb; probe_on $SYS-probe
echo "### ADD MACHINE"; A=$(now)
for d in meta data; do mkdisk garage4/$d; done; sed 's/10.77.0.11:/10.77.0.14:/' garage/g1.toml > garage/g4.toml
sh garage/run.sh 4 v2.5.0; wait_ok 20 docker exec garage4 /garage status
$G node connect $(docker exec garage4 /garage node id -q 2>/dev/null) >/dev/null 2>&1
$G layout assign $(docker exec garage4 /garage node id -q 2>/dev/null|cut -d@ -f1) -z z4 -c 1500M -t n4 >/dev/null 2>&1
$G layout apply --version 2 >/dev/null 2>&1; say "layout applied $(el $A)s"
wait_ok 60 stable 4; say "old blocks on n4: $(have 4)/$(wc -l <log/garage-preload.txt), stable by $(el $A)s (includes 5s check)"; $G layout history 2>/dev/null | sed -n 2,5p; B=$(now); rep add $A $B n4
echo "### REPLACE DISK (n2 data)"; before=$(have 2); A=$(now); killdisk garage2/data; sleep 12
say "status 12s after disk death:"; $G status 2>/dev/null | grep -E 'NODES|n2'; docker logs --since 15s garage2 2>&1 | sed 's/\x1b\[[0-9;]*m//g' | grep -iE 'error|warn' | cut -c30-230 | sort | uniq -c | head -3
S=$(now); docker stop -t 5 garage2 >/dev/null; rmdisk garage2/data; mkdisk garage2/data; rm -f $W/m/garage2/meta/data_layout; # done by hand in the recorded run
 docker start garage2 >/dev/null; wait_ok 20 docker exec garage2 /garage status; say "node back $(el $S)s after swap start"
sleep 10; say "old blocks back on n2 with no repair command: $(have 2)/$before"
$G repair -a --yes blocks 2>&1 | grep -v INFO | tail -1; R=$(now)
back(){ [ $(have 2) -ge $before ]; }
wait_ok 60 back && say "old blocks all back $(el $R)s after repair command" || say "NOT full after 60s: $(have 2)/$before"; B=$(now); rep "dead disk + swap" $A $B n2
echo "### UPGRADE"; A=$(now)
for n in 1 2 3 4; do a=$(now); docker rm -f garage$n >/dev/null; sh garage/run.sh $n $N; GG="docker exec garage$n /garage"; up(){ [ $($GG status 2>/dev/null | sed '/FAILED/,$d' | grep -c 'v2\.') = 4 ]; }; wait_ok 40 up; b=$(now); say "n$n upgraded $(echo "$b-$a"|bc)s"; [ $n -lt 4 ] && rep "upgrade n$n" $a $b n$n; done; say "upgrade total $(el $A)s"; $G status 2>/dev/null
probe_off; echo "### VERIFY"; python3 s3.py verify log/$SYS-probe.jsonl
