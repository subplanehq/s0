#!/bin/bash
# Real file systems on a device that lies. Needs root, FUSE 3, loop devices, mkfs.ext4 and mkfs.xfs.
# Usage: run.sh [OUT]. Uses /dev/loop4 to /dev/loop7. No device-mapper needed. Under a minute on 4 cores.
set -u
cd "$(dirname "$0")/.."
out=$(realpath -m "${1:-results/real-fs.txt}"); mkdir -p "$(dirname "$out")"
export T; T=$(mktemp -d)
gcc -O2 -Wall -o "$T/liar" ext4/liar.c $(pkg-config --cflags --libs fuse3) || exit 1
blood build lies.main -o "$T/lies" >/dev/null || exit 1

up() {    # up WORKER IMAGE MOUNT_OPTIONS : a private copy of IMAGE on a lying device, mounted at $D/m
  D=$T/w$1; LOOP=/dev/loop$((4 + $1)); mkdir -p "$D/f" "$D/m"
  cp --sparse=always "$2" "$D/back"
  "$T/liar" "$D/back" "$D/f" && losetup "$LOOP" "$D/f/disk" && mount ${3:+-o "$3"} "$LOOP" "$D/m"
}
again() { umount "$D/m" && mount ${1:+-o "$1"} "$LOOP" "$D/m"; }  # the page cache of this file system is gone
down() { umount "$D/m"; losetup -d "$LOOP"; umount "$D/f"; }
export -f up again down

truncate -s 320M "$T/ext4.img" "$T/xfs.img"
mkfs.ext4 -q "$T/ext4.img"; mkfs.xfs -q "$T/xfs.img"

one_probe() {  # WORKER FS OPTIONS over|fresh
  up "$1" "$T/$2.img" "$3" || { echo "A $2 ${3:-defaults} $4 | could not set up"; down 2>/dev/null; return; }
  s=$("$T/lies" full probe "$D/m/x" "$D/f/ctl" "$4" 2>&1)
  if again "$3"; then a=$("$T/lies" full after "$D/m/x" "$4" 2>&1); else a="could not mount again"; fi
  echo "A $2 ${3:-defaults} $4 | $s; after mounting again: $a"
  down
}
trial() {  # WORKER SETUP BAD COMMAND... : the whole workload; BAD request is refused, or COMMAND lies once
  w=$1; setup=$2; bad=$3; shift 3
  up "$w" "$T/$setup.fmt" "" || { echo "$setup | could not set up"; down 2>/dev/null; return; }
  [ $# -gt 0 ] && echo "$*" > "$D/f/ctl"
  "$T/lies" "$setup" run "$D/m/s" "$D/f/ctl" "$bad" "$D/truth" || echo "run failed"
  read -r seen told < "$D/f/ctl"
  read -r okd refused < "$D/truth"
  again ""
  same=yes; for f in "$D"/m/s/*; do cmp -s "$f" "$T/clean/$setup/$(basename "$f")" || same=no; done
  echo "$setup | refused request $bad | lie ${*:-none} | told $told of $seen | confirmed $okd refused $refused | files as in a clean run: $same | $("$T/lies" "$setup" judge "$D/m/s" "$D/truth")"
  down
}
export -f one_probe trial

# A formatted store per setup, made once, and what a clean run leaves behind.
for s in full retry-sync no-table-no-ids; do
  up 0 "$T/ext4.img" "" || exit 1
  "$T/lies" "$s" format "$D/m/s"; down; cp --sparse=always "$D/back" "$T/$s.fmt"
  up 0 "$T/$s.fmt" ""; echo "ok" > "$D/f/ctl"
  "$T/lies" "$s" run "$D/m/s" "$D/f/ctl" 0 "$D/truth"; read -r blocks _ < "$D/f/ctl"
  again ""; mkdir -p "$T/clean/$s"; cp "$D"/m/s/* "$T/clean/$s/"; down
done

{
  echo "one_probe W ext4 '' over"; echo "one_probe W ext4 '' fresh"
  echo "one_probe W ext4 data=journal over"; echo "one_probe W ext4 data_err=abort fresh"; echo "one_probe W ext4 data_err=abort over"
  echo "one_probe W xfs nouuid over"; echo "one_probe W xfs nouuid fresh"
  for s in full retry-sync; do for b in 0 1 2 3 4 5 6 7 8; do echo "echo -n 'B '; trial W $s $b"; done; done
  for n in $(seq 1 "$blocks"); do for l in lose shift; do for s in full no-table-no-ids; do echo "echo -n 'C '; trial W $s 0 $l $n"; done; done; done
} > "$T/jobs"
for w in 0 1 2 3; do
  awk -v w=$w 'NR % 4 == w' "$T/jobs" | sed "s/ W / $w /" > "$T/jobs$w"
  bash "$T/jobs$w" > "$T/out$w" 2>&1 &
done
wait
{ echo "kernel $(uname -r)"; mkfs.ext4 -V 2>&1 | head -1; mkfs.xfs -V; sort -V "$T"/out?; } > "$out"
rm -r "$T"
