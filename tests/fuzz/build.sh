#!/bin/sh
# Builds every target of src/fuzz into one libFuzzer program: OUT/fuzz. Needs clang-18 and libclang-rt-18-dev.
# Then: S0_FUZZ=client OUT/fuzz -max_total_time=600 CORPUS tests/fuzz/client
set -e
cd "$(dirname "$0")/../.."
out=${1:?where to}
mkdir -p "$out"
BLOOD_CC="$PWD/tests/fuzz/cc" BLOOD_OBJ_CACHE="$out/objects" \
    blood build src/fuzz --release --db "$out/db" --emit staticlib --emit-header "$out/s0_fuzz.h" -o "$out/s0_fuzz.a"
sed -n 's/^extern void s0_fuzz_\([a-z0-9_]*\)(.*/T(\1),/p' "$out/s0_fuzz.h" > "$out/targets.h"
clang-18 -O1 -fsanitize=fuzzer -I "$out" tests/fuzz/main.c "$out/s0_fuzz.a" -o "$out/fuzz" -lm -lpthread -ldl
