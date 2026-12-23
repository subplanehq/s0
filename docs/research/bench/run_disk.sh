cd $(dirname $0)/c; D=/home/sam/.cache/s0-bench; uptime; a=$(awk '$3=="nvme0n1"{print $10}' /proc/diskstats)
for i in 1 2; do ./disk_ref seq $D/s buf 1 1024 1500; sleep 2; ./disk_ref seq $D/s direct 1 1024 1500; sleep 2;  ./disk_ref seq $D/s direct 4 1024 1500; sleep 2; ./disk_ref seq $D/s buf 4 1024 1500; sleep 2; done; rm $D/s
for i in "append" "falloc" "written" "append direct" "written direct" "written direct dsync" "written dsync"; do ./disk_ref sync $D/y $i 800; done
rm $D/y; ./disk_ref seq $D/g buf 1 1024 2048 
for t in 1 16 64 256; do ./disk_ref group $D/g $t 3 naive; ./disk_ref group $D/g $t 3 leader; ./disk_ref group $D/g $t 3 leader direct; done
for q in 1 32 128; do ./disk_ref rand $D/g thr $q 3 direct; ./disk_ref rand $D/g uring $q 3 direct;  done; ./disk_ref rand $D/g thr 32 3
b=$(awk '$3=="nvme0n1"{print $10}' /proc/diskstats); echo "device writes $(( (b-a)/2048 )) MiB"; uptime
