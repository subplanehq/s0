#!/bin/bash
# Which listings show a/b when a exists, and can the disks tell? Same needs as probe.sh.
set -u
BIN=${BIN:?} DIR=${DIR:?}
export MINIO_CI_CD=1 MINIO_ROOT_USER=probe-root MINIO_ROOT_PASSWORD=probe-root-secret MC_CONFIG_DIR=$DIR/mc
export HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= NO_PROXY='*'
mkdir -p "$DIR"/d{1..4}
"$BIN/minio" server --address 127.0.0.1:9321 --console-address 127.0.0.1:9322 "$DIR"/d{1...4} > "$DIR/log" 2>&1 &
PID=$!; trap 'kill $PID' EXIT
mc() { "$BIN/mc" --quiet "$@"; }
for _ in $(seq 40); do mc alias set m http://127.0.0.1:9321 $MINIO_ROOT_USER $MINIO_ROOT_PASSWORD >/dev/null 2>&1 && break; sleep .5; done
mc ls m >/dev/null || { echo "MinIO is not up"; exit 1; }
mc mb m/plain >/dev/null; mc version enable m/plain >/dev/null
for k in a a/b a/c/d e/f; do printf "$k" | mc pipe "m/plain/$k" >/dev/null; done
show() { echo "## $1: $(curl -s --user $MINIO_ROOT_USER:$MINIO_ROOT_PASSWORD --aws-sigv4 aws:amz:us-east-1:s3 "http://127.0.0.1:9321/plain?$2" | grep -oE '<(Key|Prefix)>[^<]+' | sed 's/<[A-Za-z]*>//' | tr '\n' ' ')"; }
echo "stored: a a/b a/c/d e/f"
show "ListObjectsV2" "list-type=2"
show "V2, prefix a/" "list-type=2&prefix=a%2F"
show "V2, delimiter /" "delimiter=%2F&list-type=2"
show "V2, prefix a/ and delimiter" "delimiter=%2F&list-type=2&prefix=a%2F"
show "versions" "versions="
show "versions, prefix a/" "prefix=a%2F&versions="
show "V2, start-after a" "list-type=2&start-after=a"
echo "## on one disk"; (cd "$DIR/d1/plain" && find . -name xl.meta | sort)
echo "## objects stored below another object, from one disk"
(cd "$DIR/d1/plain" && find . -name xl.meta -printf '%h\n' | sort | awk '{n=split($0,p,"/"); q=p[1]; for(i=2;i<n;i++){q=q"/"p[i]; if(q in seen){print $0; break}} seen[$0]=1}')
