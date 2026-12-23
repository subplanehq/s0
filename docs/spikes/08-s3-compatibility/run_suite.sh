#!/bin/bash
# usage: run_suite.sh NAME SUITE_DIR CONF_DIR OUT_DIR [extra pytest args]
# Full run with 3 workers, then every failed test once more, alone.
# ALSO_SKIP=" and not lifecycle_expiration" for servers without a shortened day
name=$1 suite=$2 conf=$3 out=$4; shift 4
here=$(cd "$(dirname "$0")" && pwd)
export S3TEST_CONF=$conf/$name.conf PYTHONPATH=$here:$suite AWS_EC2_METADATA_DISABLED=true
skip="not cloud_transition and not cloud_restore and not webidentity_test and not s3select and not bucket_logging and not sns"
cd "$suite" && mkdir -p "$out"
run() { python -m pytest -p s0plug -p no:cacheprovider -q --tb=short --timeout "$@"; }
run 150 -n 3 --report-log "$out/$name.1.jsonl" -m "$skip$ALSO_SKIP" "$@" s3tests/functional > "$out/$name.1.log" 2>&1
python - "$out/$name.1.jsonl" > "$out/$name.retry" <<'P'
import json, sys
bad = {json.loads(l)["nodeid"] for l in open(sys.argv[1]) if '"outcome": "failed"' in l and '"nodeid"' in l}
print("\n".join(sorted(b for b in bad if "::" in b)))
P
[ -s "$out/$name.retry" ] && run 150 --report-log "$out/$name.2.jsonl" $(cat "$out/$name.retry") > "$out/$name.2.log" 2>&1
echo "done $name"
