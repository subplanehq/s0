#!/bin/sh
# Builds the runtime-research spike programs (Blood 0.0.19, clang, OpenSSL, liburing headers). Disposable.
# Timed runs were taken under `flock -x ~/.cache/normadb-spikes/cpu.lock`. Bench file: 2 GiB at $G.
set -eu; cd "$(dirname "$0")"; blood=${BLOOD:-$HOME/.blood/bin/blood}
(cd c
 clang -O3 -march=x86-64-v3 -mpclmul -mcrc32 $(cat k.txt) cpu_ref.c -lcrypto -o cpu_ref
 clang -O2 -D_GNU_SOURCE disk_ref.c -luring -lpthread -o disk_ref
 clang -O3 -march=x86-64-v3 -mpclmul -D_GNU_SOURCE http_ref.c -lpthread -o http_ref)
(cd cpub && $blood test && $blood build cpub.main -o cpub && BLOOD_CPU=native $blood build cpub.main -o cpub-native)
(cd upsrv && $blood build upsrv.main -o upsrv && BLOOD_CPU=native $blood build upsrv.main -o upsrv-native)
(cd kio && $blood test && $blood build kio.main -o kio && cp kio kio.new)
(cd aes && $blood build aesb.main -o aesb)
(cd stall && $blood build stall.main -o stall)
(cd trap && $blood build trap.main -o trap)
