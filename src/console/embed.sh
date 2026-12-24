#!/bin/sh
set -eu
export LC_ALL=C
cd "$(dirname "$0")"
out=$(mktemp)
trap 'rm -f "$out"' EXIT
{
    echo '/// Made by embed.sh from the files in site/. Change those instead.'
    echo 'namespace console'
    printf '\npriv const VERSION: str = "%s"\n' "$(cat site/* | sha256sum | cut -c1-16)"
    for f in site/*; do
        name=$(basename "$f" | tr 'a-z.' 'A-Z_')
        if grep -q '"##' "$f" || grep -q "$(printf '\r')" "$f"; then echo "$f can't be embedded" >&2; exit 1; fi
        printf '\npriv const %s: str = r##"' "$name"
        cat "$f"
        echo '"##'
    done
} > "$out"
cat "$out" > site.blood
