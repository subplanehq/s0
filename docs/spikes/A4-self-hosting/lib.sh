W=/srv/a4; LOG=$PWD/log; mkdir -p $W/img $W/m $LOG
mountpoint -q $W/m || { mount --bind $W/m $W/m; mount --make-rshared $W/m; }
now(){ date +%s.%N; }
say(){ echo "$(date +%H:%M:%S.%3N) $*"; }
mkdisk(){ # name: creates $W/m/<name> as a 2G XFS disk
  local n=$1 i=$W/img/${1//\//-}.img; mkdir -p $W/m/$n; rm -f $i; truncate -s 2G $i; mkfs.xfs -q -f $i
  local l=$(losetup -f); [ -e $l ] || mknod $l b 7 ${l#/dev/loop}; losetup $l $i && mount -o noatime $l $W/m/$n; }
rmdisk(){ local n=$1 l=$(findmnt -no SOURCE $W/m/$1); umount -l $W/m/$n; losetup -d $l 2>/dev/null; }
killdisk(){ xfs_io -x -c "shutdown" $W/m/$1; }
wait_ok(){ # secs cmd...
  local t=$1; shift; local e=$((SECONDS+t)); while [ $SECONDS -lt $e ]; do "$@" >/dev/null 2>&1 && return 0; sleep 0.2; done; return 1; }
el(){ echo "$(now) - $1" | bc | xargs printf '%.1f'; }
cleanup(){ # prefix: only containers/disks this harness made
  docker rm -f $(docker ps -aq --filter name=^$1) >/dev/null 2>&1
  for m in $(findmnt -rno TARGET | grep "^$W/m/$1" | sort -r | uniq); do rmdisk ${m#$W/m/}; done; rm -f $W/img/$1*; rm -rf $W/m/$1*; }
probe_on(){ rm -f log/$1.jsonl; python3 s3.py probe log/$1.jsonl & PP=$!; sleep 3; }
probe_off(){ sleep 3; kill -TERM $PP; wait $PP; }
rep(){ echo "-- clients during $1 (worked-on node: $4)"; python3 s3.py report log/$SYS-probe.jsonl $2 $3 $4; }
