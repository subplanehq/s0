# coding: speed on one core

**Measured 2026-12-23** with `src/coding/speed.sh`: Blood 0.0.19, 4-vCPU cloud VM (Intel Xeon, Sapphire Rapids class, 2.1 GHz, AVX-512), core 2. Input fed in 1 MiB steps through 256 MiB, so it comes from memory, as in spike 2. Median MB/s of input. The VM is noisy: the same run varies by up to 30%, so ranges are over 2 to 4 runs.

| Step | Default build | `BLOOD_CPU=native` | Spike 2 (native) | Stand-in |
|---|---|---|---|---|
| CRC32 (std, `pclmulqdq`) | 6,000–7,900 | 7,000–7,900 | 7,120 | same code |
| CRC32C (std, tables) | 2,100–3,200 | 2,400–3,200 | not measured | same code |
| CRC64NVME | 2,000–3,000 | 2,000–3,100 | 2,552 | bit by bit |
| MD5, one stream | 520–580 | 560–580 | 624 | buffers everything |
| **MD5, 8 streams** (`Md5Many`) | 2,400–2,500 | 3,000–3,050 | not measured | — |
| Parity 8+4 | 5,100–6,900 | 5,200–7,600 | 6,622 | bit by bit |
| Parity 4+4 | 5,000–6,000 | 5,200–6,200 | not measured | bit by bit |
| Rebuild one shard, 8+4 | 2,000 | 1,200–2,300 | not measured | bit by bit |

- **Against spike 2:** CRC32, MD5 and parity are within the noise of spike 2's numbers, with the same code. CRC64NVME now uses tables in four lanes instead of carry-less folding, which ran at 750–820 MB/s in a default build (each `clmul` is a call behind a CPU check there) and 1,200–2,100 here with `BLOOD_CPU=native`. It is still about 30% of C (10,122 in spike 2).
- **`Md5Many`** is 4–5x one stream, when eight streams arrive together in pieces of up to 128 KiB (the bench feeds 128 KiB per stream in turn). It holds at most 1 MiB per stream, and a pool from `with_limit` at most its limit (8 MiB suggested) for all streams together; streams open and close with `start`, `end` and `drop`. With fewer streams, or one stream far ahead of the rest, it falls back to one stream's speed.
- **In the server** (measured by the S3 part, 2 GiB upload in 16 MiB parts, 8 at once, 2 gateway cores): with 1 MiB per stream and an 8 MiB pool, most bytes were hashed in groups of 2 to 7 and the upload took 6.4 s of CPU instead of 7.6. With 256 KiB, 97% were hashed alone. 2 MiB was no better.
- **Rebuild** counts copying the eight 128 KiB shards into the call, as a reader would. Parity and rebuild use 64-byte nibble tables; Blood has no GFNI intrinsic, which ISA-L uses.
- `s0` is built with the default settings today (`check.sh`), so the first column is what it gets.

**Not measured:** other CPUs (AMD, ARM), several cores at once, 4 KiB block sums on their own, `split` and small blobs.
