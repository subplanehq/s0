#!/bin/bash
# keep radosgw alive and log each crash
pkill radosgw; sleep 1
n=0; while true; do radosgw -f -n client.rgw.a --keyring=/etc/ceph/ceph.client.rgw.a.keyring --rgw-frontends="beast port=8004" --log-file=/tmp/rgw.$n.log >/dev/null 2>&1; rc=$?; echo "$(date -u +%T) exit $rc log rgw.$n.log" >> /tmp/rgw.crashes; n=$((n+1)); sleep 1; done
