# Event notifications

**What it is:** the actor for `Role.Notify`, which tells webhooks about changes to objects, and `Outbound.Live`, the way out for every request that s0 sends to others.

## For operators

1. Name the address. Only operators may, so bucket owners can't make s0 call an address of their choice:
   `S0_TARGET_TOKEN=.. s0 target set NAME --url URL`. The token is optional and is sent as `Authorization: Bearer`. Add `--inside` for private addresses or plain HTTP.
   This replaces the whole target, so give the token again when only the address changes.
2. In the bucket's notification configuration, use the ARN `arn:s0:sqs::NAME:webhook`. MinIO's `arn:minio:sqs::NAME:webhook` works too.

`s0 target list` shows what waits and the last failure, never a secret. `s0 target drop NAME --yes` ends a target, **and the events that wait for it are gone**.

## What receivers can rely on

- **Each event arrives at least once.** After a failure or a new leader it may come twice: `sequencer` is the same then.
- **Order isn't promised.** For one key, the larger `sequencer` is the newer change.
- **Any answer from 200 to 299 counts as received.** Otherwise s0 asks again after 1, 2, 4 and up to 60 seconds, without end.
- The message is that of S3 (version 2.1), with MinIO's `EventName` and `Key` in front. Copies and form uploads show as `ObjectCreated:Put`.

## For the server

```blood
let a = notify.Notify.new(base.at(node, .Notify), ring, random)   // 32 fresh bytes. on_mail and on_time as for every actor
for j in notify.jobs(mut a) { .. }                                // after each turn. Give each job to a thread that may wait
let d = notify.work(j)                                            // on that thread, up to 30 seconds
notify.finished(mut a, now, d, mut out)                           // back on the actor's thread

provide { std.sys.Host, http.DnsLookup, http.HostLookup.Cached(notify.NAMES_NS), http.ClientFetch(notify.CLIENT), notify.Outbound.Live } { .. }
```

`AdminReq` whose name starts with `target.` belongs to `Role.Notify` on the leader. A lost job is tried again after two minutes.

## What was tested

On 2026-12-24:

- Against the stand-in metadata, 60 random runs with new leaders, lost and late results, and failing servers: every event arrived, and none was left behind. Three planted mistakes in the acknowledgements are caught. These are samples, not proofs.
- `Outbound.Live` by hand: a local HTTP server, a refused connection, a time limit, a redirect (not followed), private addresses (refused), and one HTTPS site through a proxy.
- In the real server, by its authors: three processes on one machine, 120 changes, a process killed and deliveries refused in between. All 120 events arrived.

It doesn't run with `--memory`.

## Limits

- **Webhooks only.** Kafka, AMQP and others aren't built.
- **The rules are those at the time of sending.** If a bucket or its configuration is removed right after a change, that event may not go out.
- **50,000 undelivered events** are kept in memory. Beyond that, a target that is down holds up the others until it is back or dropped.
- **IPv4 only**, one new connection for each call, and Blood's TLS is unaudited.
