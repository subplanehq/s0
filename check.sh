#!/bin/sh
# ./check.sh PART...   while working: the tests of these parts only
# ./check.sh           before merging: everything, and the binary builds
set -eu
cd "$(dirname "$0")"
PATH="$HOME/.blood/bin:$PATH"
want="blood 0.0.19"
case "$(blood --version)" in "$want "*) ;; *) echo "need $want, see docs/build-plan.md" >&2; exit 1 ;; esac
if [ $# -gt 0 ]; then
    for part in "$@"; do blood test "src/$part"; done
    exit
fi
blood pkg fetch
blood check
blood test
blood build server.main -o .blood/s0
