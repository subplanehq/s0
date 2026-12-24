#!/bin/sh
# Writes site.blood from the files in site/. Run it after changing one: a test compares the two.
set -eu
cd "$(dirname "$0")"
out=$(mktemp)
trap 'rm -f "$out"' EXIT
{
    echo '/// Made by embed.sh from the files in site/. Change those instead.'
    echo 'namespace console'
    for f in site/*; do
        name=$(basename "$f" | tr 'a-z.' 'A-Z_')
        # A raw string ends at a quote and two hashes, and can't hold a carriage return safely.
        if grep -q '"##' "$f" || grep -q "$(printf '\r')" "$f"; then echo "$f can't be embedded" >&2; exit 1; fi
        printf '\npriv const %s: str = r##"' "$name"
        cat "$f"
        echo '"##'
    done
} > "$out"
cat "$out" > site.blood
