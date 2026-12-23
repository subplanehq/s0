# Spike A4: how easy are the rivals to self-host?

**Date:** 2026-12-23
**Question:** What does it take to install, add a machine, replace a disk and upgrade, on the rivals s0 wants to beat?
**Status:** in progress. Garage and RustFS are partly done; SeaweedFS and the s0 half are not started. s0 has no server yet, so nothing here passes or fails s0's own mark (a working cluster in under 10 minutes, README section 13).

## Findings so far

1. **Installing is already easy.** A scripted cluster answers signed requests on every machine about 5 seconds after the first command, with images already downloaded. So "under 10 minutes" does not set s0 apart.
2. **Adding one machine to RustFS can remove its tolerance of a machine failure.** RustFS accepted a fifth machine with 4 disks as its own pool, the shape its [expansion page](https://docs.rustfs.com/en/operations/scaling/storage-pool-expansion) shows. Stopping that machine then made every object unavailable, including those written before it joined (0 of 200 new and 0 of 200 old readable, in a run that waited 30 s). They came back when it restarted. No warning was seen in the commands run.
3. **Garage's written disk-swap steps did not work.** With a blank data disk it refuses to start until its `data_layout` file is deleted. The [recovery page](https://garagehq.deuxfleurs.fr/documentation/operations/recovering/) (copy of 23 December) does not mention this; the startup error does.

## Measured

| Job | Garage 2.5.0 | RustFS 1.0.7 |
|---|---|---|
| Install | 3 machines, 2 disks each: 3.7 s | 4 machines, 4 disks each: 4.6 s |
| Memory after loading 61 MB, per machine | 7-12 MiB | 45-50 MiB |
| Add one machine | New machine joined in 1.7 s, no client errors. Old data began moving about 10 minutes later | All machines restart together. Clients failed for about 8 s. Old objects stay where they are |
| Lose the added machine | Not tested | All reads and writes fail |
| Lose one original machine after expansion | Not tested | All reads work. 39% of writes failed after 30 s; cause not found, and not yet compared with an unexpanded cluster |
| Replace a disk | Node was down until `data_layout` was removed. Old blocks then came back 4.8 to 5.1 minutes after the repair command. Clients on other machines saw no errors | Not run yet |
| Upgrade | 2.5.0 to 2.6.0 ran on all machines, but one was already down. Not a valid measurement | Not run yet |

After all of this, all 260 Garage test objects read back correctly from the three original machines, as did all 2,330 confirmed client writes.

## Setup

- One cloud machine: 4 virtual cores, 15 GB memory, Linux 6.18, Docker 29.10.1. Each "machine" is a container and each disk is a 2 GB XFS image.
- Disk death is an XFS forced shutdown, which returns I/O errors.
- Seconds are script time. A person also reads, types and prepares hardware, so compare steps and failures, not seconds.
- Garage's example config listens on `[::]`. This machine has no IPv6, so it was changed to `0.0.0.0`.
- Two earlier Garage runs failed on that setting and on the disk marker. Logs are in `results/`.

```sh
cd docs/spikes/A4-self-hosting && mkdir -p log
bash garage/install.sh && bash garage/day2.sh
bash rustfs/install.sh && bash rustfs/add.sh 5 'http://rustfs5:9000/data/d{1...4}'
. rustfs/env && SETTLE=30 python3 spof.py rustfs5
```

## What this suggests for s0 (judgment)

- **Adding a machine must never lower protection.** Refuse it, or say so and ask.
- **A blank replacement disk should be recognized and refilled** without editing files.
- Compete on day-two work, not on install time.

**Still to do:** Garage upgrade, RustFS disk swap and upgrade, all of SeaweedFS.
