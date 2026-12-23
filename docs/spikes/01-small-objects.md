# Spike 01: small objects, end to end

**Date:** 2026-12-23
**Status:** running. Section 1 was written and committed before the Blood server was built or measured.

## 1. Marks, fixed before the run

The marks come from `docs/architecture-options.md` section 6. The owner has not approved them yet. The page leaves some terms open, so this is how this spike reads them:

| Term | Meaning here |
|---|---|
| Load | SigV4-signed 4 KB PUT and GET over plain HTTP/1.1. The PUT signature covers the body hash. Closed loop, one request in flight per connection |
| Machine split | Server on cores 0-1, load generator on cores 2-3 |
| RustFS | 1.1.0, one directory on one disk, `RUSTFS_DURABILITY_MODE=strict`, otherwise default |
| "2x RustFS PUTs" | Best median PUT/s of each system over 16, 64 and 256 connections, unique keys, flat names |
| "10,000 GET/s per core" | Best median GET/s over the same connection counts, divided by the 2 server cores. Uniform random keys, data in the page cache for both systems |
| One and two processes | Both must meet the marks. Two processes share the same 2 cores |
| Stop | Slower than RustFS after one round of tuning |

The s0 server must also do what a real one has to do per request: check the signature, the clock and the body hash, return an MD5 ETag, sync before confirming, check a checksum on every read, and copy each full log segment to a second file in the background, as the design's table flush would.

Reported but not judged: latency, reads that miss the cache, one connection, and keys with a prefix.
