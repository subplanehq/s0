cd $(dirname $0); uptime
for w in "" 1; do echo "== window ${w:-256MiB}"; for i in 1 2; do taskset -c 2 c/cpu_ref $w | tail -3; taskset -c 2 cpub/cpub $w | tail -3; taskset -c 2 cpub/cpub-native $w | tail -3; done; done; uptime
