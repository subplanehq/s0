#!/bin/sh
# par.sh SCENE BUG FROM TOTAL: splits a run over 4 processes and prints one line each.
q=$(($4 / 4))
for k in 0 1 2 3; do ./three run "$1" "$2" $(($3 + k * q)) $q >"/tmp/par_$1_$2_$k.txt" & done
wait
cat /tmp/par_"$1"_"$2"_[0-3].txt
