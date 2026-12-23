cd $(dirname $0); port=17811; F=/dev/shm/s0f; uptime
run(){ name=$1; shift; "$@" & p=$!; sleep 0.4; for op in $OPS; do for n in 1 4 16; do a=($(cat /proc/$p/stat)); out=$(c/http_ref load $port $op $n 256 3); b=($(cat /proc/$p/stat)); echo "$name $out server-cores=$(python3 -c "print(round((${b[13]}+${b[14]}-${a[13]}-${a[14]})/400,2))")"; done; done; kill $p; wait $p 2>/dev/null; sleep 0.3; }
OPS="put get"
run "c-null" c/http_ref serve $port null $F
run "blood-raw-null" upsrv/upsrv-native $port null raw $F
OPS="put"
run "blood-http-null" upsrv/upsrv-native $port null http $F
run "c-crc+ec" c/http_ref serve $port crcec $F
run "blood-raw-crc+ec(native)" upsrv/upsrv-native $port crcec raw $F
run "blood-http-crc+ec(native)" upsrv/upsrv-native $port crcec http $F
run "blood-http-crc+ec(default)" upsrv/upsrv $port crcec http $F
uptime
