#!/bin/sh
# Interleaves C and Blood kernel runs on one core (6 pairs) and records the raw output.
cd "$(dirname "$0")"; out=results/kern.txt; : > $out
echo "# $(date -u +%FT%TZ) $(uname -r) $(nproc) cores; blood $($HOME/.blood/bin/blood --version)" >> $out
for i in 1 2 3 4 5 6; do taskset -c 2 c/kern_ref >> $out; taskset -c 2 blood/kb-native >> $out; taskset -c 2 blood/kb >> $out.default; done
python3 - "$out" <<'PY'
import sys,statistics as st,collections
d=collections.defaultdict(list)
for l in open(sys.argv[1]):
    if l.startswith('#'): continue
    w=l.split(); 
    if len(w)<3: continue
    # name may contain spaces: value is token before 'MB/s'
    i=w.index('MB/s'); d[w[0]+' '+' '.join(w[1:i-1])].append(int(w[i-1]))
for k,v in sorted(d.items()): print(f"{k:28s} median {st.median(v):7.0f}  runs {v}")
PY
