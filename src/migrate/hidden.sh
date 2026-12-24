#!/bin/sh
# Finds the objects that MinIO keeps but doesn't list. It hides `a/b` when there is an object `a`.
# It only reads names on MinIO's disks. It changes nothing, and needs find, tr, awk and sort.
#
#   One machine:       sh hidden.sh /disk1 /disk2 > hidden.txt
#   Several machines:  sh hidden.sh --all /disk1 /disk2 > names-1.txt     on each machine
#                      sh hidden.sh --join names-1.txt names-2.txt > hidden.txt
#
# Then store hidden.txt on the old server, and name it: s0 migrate freeze --hidden bucket/hidden.txt
# An empty hidden.txt means that nothing is hidden: use --hidden none.
set -eu
export LC_ALL=C

usage() { sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2; }

disks() {
    [ $# -gt 0 ] || usage
    for disk in "$@"; do [ -d "$disk/.minio.sys" ] || { echo "$disk is not a disk of MinIO: it has no .minio.sys" >&2; exit 1; }; done
}

# Every object as bucket/key, the key percent-encoded, so that a name can hold anything.
names() {
    for disk in "$@"; do
        (cd "$disk" && find . -name .minio.sys -prune -o -name xl.meta -type f -print0) | tr '\n\0' '\001\n'
    done | awk '
        BEGIN { for (i = 1; i < 256; i++) code[sprintf("%c", i)] = i }
        {
            path = substr($0, 3, length($0) - 10)
            if (path !~ /\//) next
            sub(/__XLDIR__$/, "/", path)
            out = ""
            for (i = 1; i <= length(path); i++) {
                c = substr(path, i, 1)
                if (c ~ /[A-Za-z0-9._\/-]/) out = out c
                else if (code[c] == 1) out = out "%0A"
                else out = out sprintf("%%%02X", code[c])
            }
            print out
        }'
}

# Those that have an object above them. Every name must come before those below it, so all are read first.
hidden() {
    sort -u | awk '
        { seen[$0] = 1; line[NR] = $0 }
        END {
            for (n = 1; n <= NR; n++) {
                p = line[n]
                while (match(p, /\/[^\/]*$/)) {
                    p = substr(p, 1, RSTART - 1)
                    if (p !~ /\//) break
                    if (p in seen) { print line[n]; break }
                }
            }
        }'
}

case "${1:-}" in
    "" | -h | --help) usage ;;
    --all) shift; disks "$@"; names "$@" | sort -u ;;
    --join) shift; [ $# -gt 0 ] || usage; for f in "$@"; do [ -r "$f" ] || { echo "$f can't be read" >&2; exit 1; }; done; cat -- "$@" | hidden ;;
    -*) usage ;;
    *) disks "$@"; all=$(mktemp); trap 'rm -f "$all"' EXIT; names "$@" > "$all"; hidden < "$all" ;;
esac
