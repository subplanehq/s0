# Spike 2: uploads

**Date:** 2026-12-23
**Question:** Can Blood stream 5 GiB uploads with 2,000 slow clients for 8 hours, with fast CRC64NVME, CRC32, MD5 and 8+4 code?
**Plan and pass marks:** [02-uploads-plan.md](02-uploads-plan.md), written before the first run and not changed since.

## Answer

**Not yet.** The Blood upload server is fast enough (83-96% of the C server with disk writes on), handles 5 GiB uploads and 2,000 slow clients, keeps memory flat and returned no bad data. One mark fails: **CRC64NVME in Blood runs at 25% of C**. The cause is in Blood: `std.u64.clmul` returns only the low 64 bits of the carry-less product, so each 128-bit fold needs six multiplies instead of two. The 8-hour mark was not reached: the longest run lasted 30 minutes, 7.5 hours short. 
| # | Mark | Result | Verdict |
|---|---|---|---|
| P1 | Each step at least 70% of C | MD5 100%, CRC32 71%, 8+4 71%, **CRC64NVME 25%** | **Fail** (CRC64NVME) |
| P2 | Upload path at least 70% of C server | 83% (1 conn), 85% (16), 87% (256), 96% (2,000) with disk | Pass |
| P3 | 5 GiB uploads work | 5,368,709,120-byte PUT on both servers, digests and rebuilt shards match | Pass |
| P4 | Memory per upload bounded, not tied to object size | Blood RSS 8 MiB for 64 MiB and for 5 GiB. 2,032 MiB with 2,000 open uploads (limit 4,256) | Pass |
| P5 | Memory flat over the long run | +2.3% peak RSS from first to last quarter of a 30-minute run (limit 10%). Too short to stand in for 8 hours | Pass for 30 minutes only |
| P6 | No corruption | 0 bad digests and 0 bad shard rebuilds in every Blood run. Checker caught all four kinds of planted fault | Pass for what ran |
| P7 | No crash, no unplanned connection errors | Blood server stayed up and cut off no upload in any run that fit the disk. The 224 drops in the first run were a full disk | Pass for what ran |
| P8 | 8 hours, 2,000 slow clients | 30 minutes with 2,000 slow clients, 7.5 hours short | **Not met** |

## Setup

- **Machine:** cloud VM, 4 vCPU Intel Xeon (Sapphire Rapids class, AVX-512, GFNI, SHA, VPCLMULQDQ) at 2.1 GHz, 15 GB RAM, one virtual disk (ext4, `nobarrier`; about 2 GB/s for large writes). Linux 6.18. Noisy neighbours: single runs vary by up to 30%, so every comparison interleaves C and Blood.
- **Blood:** 0.0.19 (#5e13f0cd, store vintage #c0ae8ad1), built with `BLOOD_CPU=native`. The default build is much slower for CRC64NVME (900 MB/s).
- **C:** gcc 13.3 `-O3 -march=native`, ISA-L 2.31 (`crc64_rocksoft_refl`, `crc32_gzip_refl`, `ec_encode_data`), OpenSSL 3.0.13 (MD5).
- **8+4 code:** GF(2^8) with polynomial 0x11d, Cauchy matrix 1/(i xor j), the same as ISA-L's `gf_gen_cauchy1_matrix`. Blood and ISA-L produce byte-identical parity.
- **Server design, same in both:** 8 reactor threads on cores 0-2, each with its own epoll and `SO_REUSEPORT` listener. Own HTTP/1.1 framing (the 4 GiB limit in `pkg/http` from report 01 rules it out). Per 1 MiB stripe: CRC64NVME, CRC32, MD5, 8+4 encode, `pwrite` of 12 shards of 128 KiB to one file per object, `fdatasync` every 256 stripes and before the reply. Load generator and checker on core 3.
- **Checking:** each reply carries the server's three digests, compared with values computed in advance by ISA-L/OpenSSL. One object in 3 to 50 is kept; the checker drops 4 random shards of 12 in every stripe, rebuilds them with ISA-L, compares the CRC64NVME of the rebuilt data, and re-encodes the parity to compare it with the stored parity.
- **Harness self-test** (C server with `S0_FAULT`, 1 stripe in 97): a received byte flipped before hashing (35 of 72 uploads flagged), a stored byte flipped after hashing (12 flagged), wrong parity (28 flagged), a lost stripe (10 flagged). Only objects that contained a planted stripe can be flagged, so every planted fault that could be seen was seen.

## Results

### Each step, one core (measured, `results/kern.txt`)

256 MiB of input in 1 MiB steps, median of 6 interleaved runs of 5. MB/s.

| Step | C (fastest) | Blood | Blood / C | Notes |
|---|---|---|---|---|
| CRC64NVME | 10,122 | 2,552 | **25%** | Hand-written C with the same folding: 6,306. Blood with 8 lanes: 2,046 |
| CRC32 | 9,975 | 7,120 | 71% | Blood uses its own `pclmulqdq` intrinsic |
| MD5 | 622 | 624 | 100% | Streaming MD5 written for this spike; std has only one-shot MD5 (report 01, F8) |
| 8+4 encode | 9,367 | 6,622 | 71% | 512-bit lanes, four parities per data load. Same-algorithm C: 5,500 (Blood 120%). ISA-L likely uses GFNI, which Blood has no intrinsic for |

The C CRC64NVME and memcpy (10,588) are close, so the C side is limited by memory bandwidth on this VM. Blood's results equal C's on every run.

### Upload server (measured, `results/srv.txt`)

64 MiB objects, 20 s per run, two runs each, MB/s received.

| Connections | C, disk | Blood, disk | Ratio | C, no disk | Blood, no disk | Ratio |
|---|---|---|---|---|---|---|
| 1 | 298 | 249 | 83% | 549 | 410 | 75% |
| 16 | 860 | 719 | 84% | 1,608 | 1,161 | 72% |
| 256 | 902 | 787 | 87% | 1,682 | 1,268 | 75% |
| 2,000 | 1,017 | 978 | 96% | 1,625 | 1,266 | 78% |

- With disk, the disk and sync time hide part of the CPU gap. Without disk (`S0_NODISK=1`, a diagnostic, not a mark) Blood is at 72-78%, which still clears 70%, but not by much.
- Peak RSS: C 5-95 MiB up to 256 connections, Blood 8-72 MiB. Both about 2,035 MiB with 2,000 open uploads, almost all of it the 1 MiB stripe buffer each.
- 5 GiB upload: C 340 MB/s, Blood 291 MB/s. Peak RSS C 5 MiB, Blood 8 MiB, the same as for a 64 MiB upload.

### Slow clients (measured, `results/soak-*.txt`)

2,000 slow clients (16-256 KiB/s, 5% abort mid-body on purpose) plus 2 fast clients (5 GiB, 1 GiB and 512 MiB objects). 1 in 40 objects is kept and rebuilt from 8 of its 12 shards.

**Change from the plan:** slow objects are 4-19 MiB, not 16-64 MiB. With 2,000 uploads in flight at once, the planned sizes need about 60 GB of partly written files, and this machine has 61 GB free. The first runs used the planned sizes and filled the disk (see below). Fast-client sizes and all pass marks are unchanged.

| | C, 540 s | Blood, 540 s | Blood, long run |
|---|---|---|---|
| Uploads completed, digests correct | 11,462 | 11,177 | 40,215 |
| Bad digests | 0 | 0 | 0 |
| Objects rebuilt from 8 of 12 shards, correct / wrong | 286 / 0 | 277 / 0 | 1,008 / 0 |
| Planned aborts | 577 | 616 | 2,113 |
| Uploads the server cut off | 0 | 0 | 0 |
| Average MB/s | 582 | 392 | 522 |
| Peak RSS | 1,983 MiB | 2,055 MiB | 2,100 MiB |
| Server alive at the end | yes | yes | yes (stopped by hand) |

- The long run was planned for 2 hours and **stopped by hand after 1,822 s (30 minutes)** at the owner's request, so its last line is a 10-second sample rather than a final summary. RSS peaked at 2,052 MiB in the first quarter and 2,100 MiB in the last quarter (+2.3%). Rebuild checks were still running when it was stopped (0 pending at the last sample).

- **Throughput under this mix:** Blood moved 67% as many bytes as C in the same 9 minutes. Most bytes come from the two fast clients, whose uploads share reactor threads with 2,000 slow connections. This is a diagnostic, not P2, which was measured separately above and passed.

**Why the first runs cut off uploads.** With the planned 16-61 MiB slow objects, the Blood server closed 224 uploads in 9 minutes while the C server closed none in 3. Logging each drop showed every one was `pwrite` failing with errno 28 (no space left on device): about 56 GB of partly written objects had filled the disk. The C run was too short to fill it. Neither Blood nor the server code was at fault. Raw output from those runs is kept in `results/soak-blood.*` and `results/soak-c.*`.

## Decision

- **Blocker for Blood, needs the owner:** a full 128-bit carry-less multiply (or a CRC64 intrinsic like the one Blood already has for CRC32). Without it, CRC64NVME stays near a quarter of C. Nothing has been filed with the Blood project. A request could read: *"`std.u64.clmul` returns only the low 64 bits of the carry-less product. Please add the high half (for example `clmul_hi`, or a `u64 x u64 -> (lo, hi)` form that lowers to one `pclmulqdq`/`pmull`), so CRC-64 folding needs one multiply per 64-bit word instead of three. Measured effect: CRC-64/NVME at 25% of ISA-L on a Sapphire Rapids VM."* SDKs send CRC32 by default (report 06), so CRC32 matters more today, but S3 computes CRC64NVME itself when a client sends no checksum.
- **8+4 and CRC32 pass by 1 point.** On a quieter machine they could land on either side. A GFNI intrinsic would likely put 8+4 well clear.
- **The reactor design works in Blood** with `std.sys.Poll`, `std.os` sockets and one pool thread per reactor (`BLOOD_THREADS`). It held 2,000 connections with no special work. Report 01's blocked-thread limit was not hit, because nothing blocks except `fdatasync`.
- **Still owed for spike 2:** the 8-hour run on a machine that stays up (P5, P8), and a rerun of P1 after any CRC64 fix.

## Rejected

- Thread per connection: 2,000 blocking tasks exceed Blood's pool limit (report 01, F1).
- `pkg/http` for the body: refuses bodies of 4 GiB and more (report 01, F3).
- Slicing-by-8 tables for CRC64NVME: 1.8 GB/s in report 01, slower than the carry-less version.

## Blood issues found

| Issue | Workaround | Blocker? |
|---|---|---|
| `std.u64.clmul` gives only the low 64 bits | Karatsuba with three products | **Yes** for P1 |
| No GFNI intrinsic | Nibble tables with `swizzle` | No, but costs about 30% on 8+4 |
| No streaming MD5 in std | Copied std's block function into a streaming wrapper | No |
| A manifest without `version` (or whose `entry` doesn't exist) makes every build fail with `[solve] unsupported generics`, which names the wrong cause | Add `version` | No |
| `needs { std.sys.Host }` on `main` also failed the same way here, before the manifest fix; not retested | Name the services instead | No |
| `mut x.view_of_mut()[a..b]` isn't accepted as an argument | Bind `slice_mut` to a local first | No |

## How to repeat

```sh
cd docs/spikes/02-uploads
gcc -O3 -march=native c/kern_ref.c -lisal -lcrypto -o c/kern_ref
gcc -O3 -march=native c/srv_ref.c -lisal -lcrypto -lpthread -o c/srv_ref
gcc -O2 -march=native c/load.c -lisal -lcrypto -lpthread -o c/load
(cd blood && blood pkg fetch && blood test && BLOOD_CPU=native blood build up.bench.main -o kb-native && BLOOD_CPU=native blood build up.srv.main -o srv)
./run_kern.sh; ./run_srv.sh
SLOW_MIB_MIN=4 SLOW_MIB_STEP=1 ./run_soak.sh blood 28800 blood-8h
```

Needs `libisal-dev` and `libssl-dev`. Writes to `/home/user/s0data`.

## Architecture changes

None yet. If the CRC64 gap stays, consider computing CRC64NVME only when the client asks for it, since CRC32 and MD5 already pass.

## Reopen if

Blood adds a 128-bit carry-less multiply or GFNI, the 8-hour run shows growing memory or corruption, or a quieter machine puts CRC32 or 8+4 under 70%.
