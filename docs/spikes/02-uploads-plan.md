# Spike 2 plan: uploads (fixed before any measurement)

**Written:** 2026-12-23, before the first run. Marks come from `docs/architecture-options.md` section 6 and are not changed after this point. Anything added here only makes a mark measurable.

## Question
Can Blood stream 5 GiB uploads with 2,000 slow clients for 8 hours, with fast CRC64NVME, CRC32, MD5 and the 8+4 code?

## Reference ("C")
The fastest C available on the test machine, per step: ISA-L 2.31 (CRC64NVME = `crc64_rocksoft_refl`, CRC32 = `crc32_gzip_refl`, 8+4 = `ec_encode_data`) and OpenSSL 3.0.13 (MD5). A hand-written AVX2 C kernel using the same algorithm as the Blood code is also reported, to separate "language" from "algorithm", but the mark is against the fastest C.

## Pass marks
| # | Mark | How it is measured |
|---|---|---|
| P1 | Each step reaches 70% of C: CRC64NVME, CRC32, MD5, 8+4 encode | One core, 256 MiB input fed in 1 MiB steps (bigger than L2), median of 5 runs, same binary flags policy (`BLOOD_CPU=native` vs `-march=native`), results must equal the C results |
| P2 | The whole upload path reaches 70% of the C server | Same design in C and Blood (epoll reactors, own HTTP/1.1 framing, all four steps, shards written to disk and synced before the reply). Ratio of throughput at 1, 16, 256 and 2,000 connections |
| P3 | 5 GiB uploads work | At least one 5 GiB (5,368,709,120 byte) PUT per server, digests match |
| P4 | Memory per upload is bounded and does not depend on object size | Server RSS with 1 x 5 GiB upload vs 1 x 64 MiB upload differ by < 16 MiB; RSS with 2,000 connections stays under 2,000 x 2 MiB + 256 MiB |
| P5 | Memory stays flat over the long run | Peak RSS in the last quarter of the run is at most 10% above peak RSS in the first quarter |
| P6 | No corruption | Every completed upload's CRC64NVME, CRC32 and MD5 (computed by the server) match the expected values; sampled stored objects are rebuilt from 8 of their 12 shards (4 random shards dropped) by ISA-L and match. The harness must catch planted faults (flipped byte, wrong parity, lost stripe) before it is trusted |
| P7 | No crash | Server process alive at the end, zero unexpected connection errors other than the planned disconnects |
| P8 | 8 hours with 2,000 slow clients | Full duration. If the machine can't stay up that long, say how long it ran; a shorter run does not pass P8 |

## Load
- 2,000 slow clients, each uploading 16-64 MiB objects at 16-256 KiB/s (rates spread evenly), 5% of uploads abort mid-body on purpose.
- At the same time, 2 fast clients upload back-to-back objects, one of which is always 5 GiB.
- Server on cores 0-2, load generator and checker on core 3, in both C and Blood runs.

## Stop rule
If a Blood failure is the cause of a missed mark (crash, corruption, growing memory, or a step under 70% that no Blood code change fixes), stop and ask the owner, per the spike list.
