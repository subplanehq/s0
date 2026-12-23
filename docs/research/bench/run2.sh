cd $(dirname $0); D=/home/sam/.cache/s0-bench; a=$(awk '$3=="nvme0n1"{print $10}' /proc/diskstats)
taskset -c 2 aes/aesb; taskset -c 2 openssl speed -evp aes-256-gcm -bytes 65536 -seconds 2 2>/dev/null | tail -1
bash run_http.sh
./c/disk_ref seq $D/s direct 1 1024 400; rm -f $D/s
for i in 1 2; do ./kio/kio seq $D/k 400 1; ./kio/kio seq $D/k 400 4; rm -f $D/k; ./kio/kio fsseq $D/k 400; rm -f $D/k; done
for i in 1 2; do ./kio/kio sync $D/g 1000; ./kio/kio fs $D/g 1000; ./c/disk_ref sync $D/y written direct 800; ./c/disk_ref sync $D/y written 800; done; rm -f $D/y
b=$(awk '$3=="nvme0n1"{print $10}' /proc/diskstats); echo "device writes $(( (b-a)/2048 )) MiB"; uptime
