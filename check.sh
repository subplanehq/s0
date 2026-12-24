#!/bin/sh
# ./check.sh PART...   while working: the tests of these parts only
# ./check.sh --main    before merging: brings in the latest main, then checks everything
# ./check.sh           everything, on what is here
set -eu
cd "$(dirname "$0")"
PATH="$HOME/.blood/bin:$PATH"
want="blood 0.0.19"
case "$(blood --version)" in "$want "*) ;; *) echo "need $want, from https://github.com/anomalyco/blood" >&2; exit 1 ;; esac
if [ "${1:-}" = --main ]; then
    git diff --quiet HEAD || { echo "commit your changes first" >&2; exit 1; }
    git fetch origin main
    git merge --no-edit FETCH_HEAD
    shift
fi
if [ $# -gt 0 ]; then
    for part in "$@"; do blood test "src/$part"; done
    exit
fi
blood pkg fetch
blood check
blood test
blood build server.main -o .blood/s0
