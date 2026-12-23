#!/bin/bash
# rerun.sh NAME CONF LISTFILE OUT : failed tests again on a fresh server, 3 workers
cd /home/user/ceph/ceph/src/test/rgw/s3-tests; export S3TEST_CONF=$2 PYTHONPATH=/home/user/s0/docs/spikes/08-s3-compatibility:. AWS_EC2_METADATA_DISABLED=true
python -m pytest -p s0plug -p no:cacheprovider -q --tb=short --timeout 150 -n 3 --report-log $4/$1.jsonl $(cat $3) > $4/$1.log 2>&1
