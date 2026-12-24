# Threat model

**Date:** 2026-12-24
**Status:** first version, checked against the one-machine server on main. **s0 has had no outside audit.** Until it has, treat it as a preview and keep it off public networks.

The flaws that were published for RustFS, SeaweedFS and MinIO are in the [flaw catalog](spikes/09-security-flaw-catalog.md). This page says what s0 does about each kind, and which test shows it.

## Who attacks, and what they want

| Attacker | Has | Must not get |
|---|---|---|
| Stranger | The address of s0 | Any data, any name of a bucket or key, or enough of the server to shut others out |
| User | A key with some rights | Anything beyond those rights, or another user's identity |
| Holder of a presigned URL | One signed request | Another object, operation, header or time |
| Someone on the network | Sees and changes traffic | A changed request that s0 accepts. Reading needs TLS to prevent, which a proxy does |
| Administrator with the API | All rights | An object under a compliance lock, before its time |
| Thief of a disk | Old or removed disks | Contents of encrypted objects. See [encryption.md](encryption.md) |
| A machine that isn't part of the cluster | The network between machines | Membership, data or a vote |

**Not defended:** someone with root on a running machine, someone with the key file and a disk, and hardware side channels.

## Six rules

1. **One place decides.** Every request passes sign-in and the permission check before anything else happens, whatever the operation. For copies, the source is judged too.
2. **Keys are bytes, never paths.** `..`, `//`, `\` and `%2e` are letters like any other.
3. **Each machine has its own identity.** There are no shared default secrets.
4. **Locks are enforced where metadata commits,** and if the state of a lock can't be read, the answer is no.
5. **What isn't signed isn't obeyed.** An `x-amz-` header outside the signature refuses the request.
6. **Nobody is believed about themselves.** The client's address and TLS come from the connection, or from a proxy that the operator named.

## What the tests show

`tests/run.py security` attacks a running server. Most attacks have a control, which shows that the honest version of the request works. `tests/planted.py` breaks s0 in 9 ways, one at a time, and checks that the tests notice. All 9 were caught on 2026-12-24.

| Flaw type | Rule | Test in [test_security.py](../tests/security/test_security.py) |
|---|---|---|
| F-COPYSRC-TRAVERSAL, F-UPLOADPARTCOPY-CROSS | 1, 2 | `test_copy_source_traversal`, `test_part_copy_from_a_denied_bucket` |
| F-DELETE-BODY-TRAVERSAL, F-URL-PATH-TRAVERSAL | 2 | `test_delete_body_traversal`, `test_url_traversal`, `test_dots_are_plain_letters_of_a_key` |
| F-SIG-UNSIGNED-TRAILER | 5 | `test_a_wrong_secret_opens_nothing`, `test_changed_body_is_refused`, `test_changed_chunk_is_refused` |
| F-SIG-UNSIGNED-HEADER | 5 | `test_unsigned_header_is_never_obeyed`, `test_signature_covers_everything` |
| Replay and presigned URLs | 5 | `test_presigned_url_limits`, `test_old_signed_request_is_refused`, `test_two_identities_in_one_request` |
| F-SOURCEIP-SPOOF, F-COND-KEY-SPOOF | 6 | `test_client_address_cannot_be_claimed`, `test_tls_cannot_be_claimed`, `test_identity_cannot_be_claimed` |
| F-VERSION-ACTION-READ, F-VERSION-OVERWRITE | 1 | `test_version_needs_its_own_right`, `test_version_is_never_overwritten` |
| F-BUCKETCONFIG-VIA-WRITE | 1 | `test_object_rights_change_no_settings` |
| F-ANON-LIST-FALLBACK, F-ANON-COND-INFOLEAK | 1 | `test_nobody_gets_nothing` |
| F-POST-POLICY | 1, 5 | `test_form_upload_follows_its_policy` |
| F-PRIVESC-INHERIT | 1 | `test_keys_never_give_more_than_their_maker_has` |
| F-ENDPOINT-AUTH | 1 | `test_admin_commands_need_their_own_right` |
| F-GOVERNANCE-DELETE, F-RETENTION-NO-LOCK, F-LOCK-FORCE-DELETE | 4 | `test_governance_lock`, `test_no_lock_without_a_lock_bucket`, `test_compliance_lock_binds_root`, `test_legal_hold` |
| F-SSE-C-ETAG-LEAK, F-SSE-METADATA-INJECT | | `test_customer_key_etag`, `test_internal_metadata_cannot_be_sent`, `test_encryption_is_never_skipped_in_silence` |
| F-STORED-XSS, in answers | 1 | `test_answers_cannot_be_dressed_up_by_strangers`, `test_answer_headers_cannot_be_split` |
| F-SECRET-IN-LOG | | `test_no_secret_in_the_log`, and every run searches the log for the root secret |
| F-KEEPALIVE-DOS, hostile sizes | | `test_idle_strangers_do_not_shut_others_out` (800 connections), `test_huge_claims_reserve_nothing` |
| Request smuggling, XML bombs, broken input | | `test_two_readings_of_one_request`, `test_hostile_documents`, `test_odd_requests_do_no_harm` |

## Not tested from the outside yet

| Flaw type | Why | Who has it |
|---|---|---|
| F-HARDCODED-TOKEN, F-GRPC-PANIC | The server doesn't run several machines yet | wire, with its own tests |
| F-SHARD-SWAP, F-LOCK-FAIL-OPEN | Needs damaged disks | disk, meta and the simulator |
| F-SSRF-FETCH | Event targets, replication and migration are not in the server | events, migrate |
| F-STORED-XSS in the console | There is no console yet | console |
| F-JWT-ALGCONF, F-OIDC-TRUST, F-SFTP-AUTH, F-SNOWBALL-TRAVERSAL, F-CSV-OOM | s0 doesn't have these features | |
| 72 hours of random input for each parser | Never run. Parsers have short random tests | |
| The audit by outsiders | A condition for release, README section 3 | med |

## Known weak points

- **Blood's cryptography and TLS are unaudited,** and signatures and encryption depend on them.
- **Access keys are stored readable** in the metadata unless the server has a [key file](encryption.md#turning-it-on) from its first start. Checking a signature needs the secret, so it can't be stored as a hash.
- **All users share one account.** Any user whose policy allows `s3:*` on `*` can read every bucket. Write policies by bucket, or with the condition `s0:BucketOwner`.
- **s0 has no limit on requests per user.** One user with a valid key can slow down others.
