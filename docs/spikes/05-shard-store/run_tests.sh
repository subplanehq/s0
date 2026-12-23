#!/bin/sh
# One copy per test, because two `blood test` runs can't share a folder.
cd "$(dirname "$0")/blood"; W=$(mktemp -d)
i=0; grep -o '^test "[^"]*"' store_tests.blood | sed 's/^test "//;s/"$//' > $W/names
while read -r n; do i=$((i+1)); mkdir $W/$i; cp *.blood $W/$i; echo "$n" > $W/$i/name; done < $W/names
ls -d $W/*/ | xargs -P ${J:-3} -I{} sh -c 'cd {}; blood test --timeout 300 --show-output -k "$(cat name)" > out 2>&1'
for d in $(ls -d $W/*/ | sort -V); do echo "$(cat $d/name): $(grep -oE 'passed=1|failed=1|refused=1' $d/out)"; grep -E 'segments cleaned|seed [0-9]+:' $d/out | sed 's/^.*blood:[0-9]*: //' | sort -u | awk '/segments/{print "  " $0;next}{sub(/seed [0-9]+: /,"");c[$0]++}END{for(k in c)print "    " c[k] " x " k}'; done
rm -r $W
