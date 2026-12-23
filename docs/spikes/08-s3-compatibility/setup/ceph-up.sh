#!/bin/bash
# Fresh single-OSD (memstore) Ceph + RGW on :8004, cephx enabled
set -e
pkill -9 radosgw || true; pkill -9 ceph- || true; sleep 1
rm -rf /etc/ceph /var/lib/ceph; mkdir -p /etc/ceph /var/lib/ceph/{mon/ceph-a,osd/ceph-0,mgr/ceph-x,radosgw} /var/run/ceph
F=$(cat /proc/sys/kernel/random/uuid); OU=$(cat /proc/sys/kernel/random/uuid)
cat >/etc/ceph/ceph.conf <<E
[global]
fsid=$F
mon_host=127.0.0.1
osd_pool_default_size=1
osd_pool_default_min_size=1
mon_allow_pool_size_one=true
osd_pool_default_pg_num=8
osd_pool_default_pg_autoscale_mode=off
mon_max_pg_per_osd=1000
osd_crush_chooseleaf_type=0
osd_objectstore=memstore
memstore_device_bytes=4294967296
public_addr=127.0.0.1
cluster_addr=127.0.0.1
mon_data_avail_warn=1
[client]
rgw_lc_debug_interval=10
rgw_crypt_require_ssl=false
rgw_crypt_s3_kms_backend=testing
rgw_crypt_s3_kms_encryption_keys=testkey-1=YmluCmJvb3N0CmJvb3N0LWJ1aWxkCmNlcGguY29uZgo= testkey-2=aWIKTWFrZWZpbGUKbWFuCm91dApzcmMKVGVzdGluZwo=
rgw_enable_static_website=true
rgw_s3_auth_use_sts=true
rgw_sts_key=abcdefghijklmnop
E
KR=/etc/ceph/ceph.client.admin.keyring
ceph-authtool --create-keyring /tmp/mon.kr --gen-key -n mon. --cap mon 'allow *' >/dev/null
ceph-authtool --create-keyring $KR --gen-key -n client.admin --cap mon 'allow *' --cap osd 'allow *' --cap mgr 'allow *' >/dev/null
ceph-authtool /tmp/mon.kr --import-keyring $KR >/dev/null
rm -f /tmp/monmap; monmaptool --create --addv a [v2:127.0.0.1:3300,v1:127.0.0.1:6789] --fsid $F /tmp/monmap >/dev/null
ceph-mon --mkfs -i a --monmap /tmp/monmap --keyring /tmp/mon.kr
ceph-mon -i a
C="timeout 20 ceph"
$C auth get-or-create mgr.x mon 'allow profile mgr' osd 'allow *' >/var/lib/ceph/mgr/ceph-x/keyring
ceph-mgr -i x
OK=$(ceph-authtool --gen-print-key)
echo "{\"cephx_secret\":\"$OK\"}" | $C osd new $OU -i - >/dev/null
printf "[osd.0]\n\tkey = $OK\n" >/var/lib/ceph/osd/ceph-0/keyring
ceph-osd -i 0 --mkfs --osd-uuid $OU >/dev/null 2>&1
ceph-osd -i 0 >/dev/null 2>&1
for i in $(seq 20); do $C osd stat | grep -q "1 up" && break; sleep 1; done
$C osd stat
$C auth get-or-create client.rgw.a mon 'allow rw' osd 'allow rwx' mgr 'allow rw' >/etc/ceph/ceph.client.rgw.a.keyring
RG="radosgw -n client.rgw.a --keyring=/etc/ceph/ceph.client.rgw.a.keyring --rgw-frontends=beast\ port=8004 --log-file=/tmp/rgw.log"
eval $RG
for i in $(seq 30); do curl -s -o /dev/null http://127.0.0.1:8004/ && break; sleep 1; done
A="timeout 20 radosgw-admin"; U="$A user create"
{
$U --uid testid --display-name "M. Tester" --email tester@ceph.com --access-key 0555b35654ad1656d804 --secret "h7GhxuBLTrlhVUyxSPUKUV8r/2EI4ngqJxD7iBdBYLhwluN30JaT3Q==" --caps "user-policy=*"
$U --uid 56789abcdef0123456789abcdef0123456789abcdef0123456789abcdef01234 --display-name john.doe --email john.doe@example.com --access-key NOPQRSTUVWXYZABCDEFG --secret nopqrstuvwxyzabcdefghijklmnabcdefghijklm
$U --tenant testx --uid 9876543210abcdef0123456789abcdef0123456789abcdef0123456789abcdef --display-name tenanteduser --email tenanteduser@example.com --access-key HIJKLMNOPQRSTUVWXYZA --secret opqrstuvwxyzabcdefghijklmnopqrstuvwxyzab
$U --uid 0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef --display-name youruseridhere --email s3@example.com --access-key ABCDEFGHIJKLMNOPQRST --secret abcdefghijklmnopqrstuvwxyzabcdefghijklmn --caps "user-policy=*;roles=*;oidc-provider=*"
$A account create --account-id RGW11111111111111111 --account-name Account1 --email account1@ceph.com
$U --account-id RGW11111111111111111 --uid iamroot1 --account-root --display-name Root1 --access-key AAAAAAAAAAAAAAAAAAaa --secret aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
$A account create --account-id RGW22222222222222222 --account-name Account2 --email account2@ceph.com
$U --account-id RGW22222222222222222 --uid iamroot2 --account-root --display-name Root2 --access-key BBBBBBBBBBBBBBBBBBbb --secret bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
for c in LUKEWARM FROZEN; do
 $A zonegroup placement add --rgw-zonegroup default --placement-id default-placement --storage-class $c
 $A zone placement add --rgw-zone default --placement-id default-placement --storage-class $c --data-pool default.rgw.$c.data
done; } >/tmp/users.log 2>&1
pkill radosgw; sleep 3; eval $RG; sleep 3
$A user list; curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8004/
