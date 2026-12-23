#!/bin/bash
# MINIO_CI_CD lets MinIO use folders on the root disk, for a test only.
# What can an outside copier read from MinIO? Needs `minio` and `mc` in $BIN, and an empty $DIR.
set -u
BIN=${BIN:?} DIR=${DIR:?}
export MINIO_CI_CD=1 MINIO_ROOT_USER=probe-root MINIO_ROOT_PASSWORD=probe-root-secret MC_CONFIG_DIR=$DIR/mc
export HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= NO_PROXY='*'
mkdir -p "$DIR"/d{1..4}
"$BIN/minio" server --address 127.0.0.1:9311 --console-address 127.0.0.1:9312 "$DIR"/d{1...4} > "$DIR/log" 2>&1 &
PID=$!; trap 'kill $PID' EXIT
mc() { "$BIN/mc" --quiet "$@"; }
for _ in $(seq 40); do mc alias set m http://127.0.0.1:9311 $MINIO_ROOT_USER $MINIO_ROOT_PASSWORD >/dev/null 2>&1 && break; sleep .5; done
mc ls m >/dev/null || { echo "MinIO is not up"; exit 1; }
echo "## version"; "$BIN/minio" --version | head -1
echo "## 1. keys a and a/b, and what a listing shows"
mc mb m/plain >/dev/null; printf one > "$DIR/one"; printf two > "$DIR/two"
mc cp "$DIR/one" m/plain/a >/dev/null; mc cp "$DIR/two" m/plain/a/b; echo "put a/b exit $?"
echo "get a: $(mc cat m/plain/a)"; echo "get a/b: $(mc cat m/plain/a/b)"
echo "recursive listing:"; mc ls -r m/plain
echo "listing under prefix a/:"; mc ls -r m/plain/a/
echo "## 2. mirror to a folder, count"
rm -rf "$DIR/out"; mc mirror m/plain "$DIR/out" >/dev/null 2>&1; echo "mirror exit $?"; (cd "$DIR/out" 2>/dev/null && find . -type f)
echo "## 3. versions, locks and multipart ETags"
mc mb --with-lock m/locked >/dev/null
mc cp "$DIR/one" m/locked/x >/dev/null; mc cp "$DIR/two" m/locked/x >/dev/null; mc rm m/locked/x >/dev/null
mc retention set --default COMPLIANCE 1d m/locked >/dev/null; mc cp "$DIR/one" m/locked/y >/dev/null
mc --json ls -r --versions m/locked
head -c 20000000 /dev/zero > "$DIR/big"; mc cp "$DIR/big" m/plain/big >/dev/null; mc --json stat m/plain/big
mc --json stat m/locked/y
echo "## 4. users, policies and bucket settings"
mc admin user add m alice alice-secret-123 >/dev/null; mc admin policy attach m readwrite --user alice >/dev/null
mc admin user svcacct add m alice --access-key svcalicekey1 --secret-key svcalicesecret1 >/dev/null
mc ilm rule add --expire-days 30 m/plain >/dev/null; mc version enable m/plain >/dev/null
(cd "$DIR" && mc admin cluster iam export m; mc admin cluster bucket export m; ls ./*.zip
 for z in *.zip; do echo "-- $z"; python3 - "$z" <<'P'
import sys, zipfile
z = zipfile.ZipFile(sys.argv[1])
for n in z.namelist():
    t = z.read(n).decode(errors="replace")
    print(n, "| secret of alice inside:", "alice-secret-123" in t, "| secret of her key inside:", "svcalicesecret1" in t)
P
 done)
