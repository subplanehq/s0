cd $(dirname $0); port=17811; F=/dev/shm/s0f; G=${G:-$HOME/.cache/s0-bench/g}; uptime
run(){ name=$1; shift; "$@" & p=$!; sleep 0.4; for op in $OPS; do for n in 1 4 16; do a=($(cat /proc/$p/stat)); out=$(c/http_ref load $port $op $n 256 3); b=($(cat /proc/$p/stat)); echo "$name $out server-cores=$(python3 -c "print(round((${b[13]}+${b[14]}-${a[13]}-${a[14]})/400,2))")"; done; done; kill $p; wait $p 2>/dev/null; sleep 0.3; }
for i in 1 2; do
OPS="put"; run "c-crc+ec" c/http_ref serve $port crcec $F
run "blood-raw-crc+ec(native)" upsrv/upsrv-native $port crcec raw $F
run "blood-http-crc+ec(native)" upsrv/upsrv-native $port crcec http $F
run "blood-raw-crc+ec(default)" upsrv/upsrv $port crcec raw $F
done
OPS="get"; run "c-null" c/http_ref serve $port null $F; run "blood-raw-null" upsrv/upsrv-native $port null raw $F
for t in 32 128; do kio/kio.new randdirect $G $t; c/disk_ref rand $G thr $t 3 direct; done; kio/kio.new rand $G 32
uptime
