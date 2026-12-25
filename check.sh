#!/bin/sh
# ./check.sh PART...   while working: the tests of these parts only
# ./check.sh --main    before merging: brings in the latest main, then checks everything
# ./check.sh           everything, on what is here
set -eu
cd "$(dirname "$0")"
PATH="$HOME/.blood/bin:$PATH"
want="blood 0.0.22"
case "$(blood --version)" in "$want "*) ;; *) echo "need $want, from https://github.com/anomalyco/blood" >&2; exit 1 ;; esac
if [ "${1:-}" = --main ]; then
    git diff --quiet HEAD || { echo "commit your changes first" >&2; exit 1; }
    git fetch origin main
    git merge --no-edit FETCH_HEAD
    shift
fi

# These parts compute a lot, so their tests run optimized. The groups run side by side, each with its own store,
# because a store runs one test command at a time. They should take about equally long.
groups="disk repair gc|restore raft crash|sim replicate control wal|blob s3 meta place migrate table coding notify wire"
store=
find_store() { # the store of one part, or nothing for a part that runs in the main store
    store=$(echo "$groups" | tr '|' '\n' | grep -nw -- "$1" | cut -d: -f1)
}
seed() { # GROUP: hands the main store's answers to the group's, which saves checking everything again there
    mkdir -p ".blood/store-$1"
    rm -rf ".blood/store-$1/k2" ".blood/store-$1/k2-cache"
    cp -r .blood/store-main/k2 .blood/store-main/k2-cache ".blood/store-$1"
}
optimized() { # GROUP PART...
    db=.blood/store-$1; shift
    blood --db "$db" test $(printf 'src/%s ' "$@") --release
}
blood pkg fetch
blood check
if [ $# -gt 0 ]; then
    for part in "$@"; do
        find_store "$part"
        if [ -n "$store" ]; then seed "$store"; optimized "$store" "$part"; else blood test "src/$part"; fi
    done
    exit
fi

logs=$(mktemp -d)
trap 'rm -rf "$logs"' EXIT
rest() {
    parts=
    for dir in src/*/; do
        part=$(basename "$dir"); find_store "$part"
        [ -n "$store" ] || parts="$parts src/$part"
    done
    blood test $parts && blood build server.main -o .blood/s0
}
start() { log=$logs/$1; shift; { "$@" > "$log" 2>&1 && touch "$log.ok"; } & }
for name in $(seq "$(echo "$groups" | tr '|' '\n' | wc -l)"); do seed "$name"; done
start rest rest
IFS='|'; n=0
for group in $groups; do
    unset IFS; n=$((n + 1))
    start $n optimized $n $group
done
wait
status=0
for name in $(seq $n) rest; do
    if [ -e "$logs/$name.ok" ]; then grep '^ok listed\|^ok: built' "$logs/$name"; else cat "$logs/$name"; status=1; fi
done
[ $status = 0 ] || echo "FAILED" >&2
exit $status
