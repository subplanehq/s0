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

# These parts compute a lot, so their tests run optimized. The groups run side by side, each with its own store,
# because a store runs one test command at a time. They should take about equally long.
groups="disk|restore repair gc raft|sim replicate control wal|blob s3 meta place migrate table coding notify wire"
store=
find_store() { # the store of one part, or nothing for a part that runs in the main store
    store=$(echo "$groups" | tr '|' '\n' | grep -nw -- "$1" | cut -d: -f1)
}
optimized() { # GROUP PART...
    db=.blood/store-$1; shift
    if [ ! -d "$db" ] && [ -d .blood/store-main/k2 ]; then
        rm -rf "$db.new"; mkdir "$db.new"; cp -r .blood/store-main/k2* "$db.new"; rm -rf "$db.new/k2-objects" "$db.new/k2-tests"; mv "$db.new" "$db"
    fi
    # Only a check of everything saves its answers. Without it, every later test run works them out again.
    blood --db "$db" check && blood --db "$db" test $(printf 'src/%s ' "$@") --release
}
if [ $# -gt 0 ]; then
    for part in "$@"; do
        find_store "$part"
        if [ -n "$store" ]; then optimized "$store" "$part"; else blood test "src/$part"; fi
    done
    exit
fi

blood pkg fetch
blood check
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
