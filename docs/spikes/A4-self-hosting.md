# Spike A4: how easy are the rivals to self-host?

**Date:** 2026-12-23
**Question:** What does it take to install, add a machine, replace a disk and upgrade, on the rivals s0 wants to beat?
**Status:** rival baseline done. The s0 half waits until s0 has a server. s0's own mark, a working cluster in under 10 minutes (README section 13), was not tested and not changed.

## Answer

1. **Installing is already easy.** Scripted clusters served signed requests 3 to 16 seconds after the first command, with images already downloaded. "Under 10 minutes" will not set s0 apart.
2. **Day-two work is where the rivals are weak.** Each one has a job that surprises the operator:
   - **RustFS can't grow by one machine like the others.** On a cluster of 4 machines with 4 disks, the newest version refuses it, and because the documented cold expansion stops every machine first, the cluster stays down until the setting is undone. The previous release accepted it, and then losing that one machine took every object offline.
   - **Garage's written disk-swap steps fail on a blank disk.** It won't start until a file, `data_layout`, is deleted.
   - **SeaweedFS did not restore lost copies by itself** in the 30 seconds watched. Its [wiki](https://github.com/seaweedfs/seaweedfs/wiki/Replication) says to run a command.
3. **RustFS has the best disk swap.** It refilled a blank disk with no command.
4. **All three upgraded one machine at a time**, and every confirmed write was still readable. SeaweedFS clients also saw a few errors on machines that were not being upgraded.

## Measured

Two versions were tested per rival: the previous release, upgraded to the newest.

| | Garage 2.5.0 to 2.6.0 | RustFS 1.0.7 to 1.1.0 | SeaweedFS 4.58 to 4.59 |
|---|---|---|---|
| Cluster | 3 machines, 3 copies | 4 machines, 4 disks each, 12+4 code | 3 machines, 2 copies |
| **Install** | 3.3 to 3.7 s | 4.6 to 8.8 s | 15.7 s |
| Setup work | Config file per machine, connect, lay out, create key and bucket | One settings file, same on every machine | One key file, one long command per machine |
| Memory per machine, idle after load | 7 to 12 MiB | 45 to 50 MiB | 145 to 236 MiB |
| **Add one machine** | Works, no client errors. Old data moved after about 10 minutes | 1.1.0: refused, cluster down until undone. 1.0.7: accepted, but unsafe | Works, no client errors. Old data moves only on command |
| **Replace a disk:** noticed? | Not in `status` after 12 s | Yes, disk shown as failed | Disk disappears from the list, with no alert seen |
| Refilled by itself? | No | Yes, 53 s after the swap began | Not within 30 s |
| Refilled after a command | About 5 minutes | Not needed | 30 s |
| Client errors on *other* machines during the swap | 0 | 0 | 2 of 1,568 requests |
| **Upgrade,** per machine | 9 s | 8 to 12 s | 11 to 16 s |
| Client errors on *other* machines during upgrade | 0 | 0 | 5 of about 1,300 requests |
| Confirmed writes lost | 0 of 2,776 | 0 of 1,486 | 0 of 2,589 |

Client errors on the machine being worked on are expected, and a load balancer would hide most of them.

### RustFS expansion in detail

| Case | Result |
|---|---|
| 1.0.7, add 1 machine with 4 disks | Accepted as a second pool. Clients failed for about 8 s |
| Then stop the added machine, wait 30 s | 0 of 200 new and 0 of 200 old objects readable, no writes. All back after restart |
| Then stop an original machine, wait 30 s | All readable, but 79 of 200 writes failed. Before expansion, 0 of 200 failed. Cause not found |
| 1.1.0, add 1 machine with 4 disks | Refused: "stripe width mismatch across storage pools". All machines restart in a loop. Undoing the setting restored service in 7.8 s with all data intact |
| 1.1.0, add 4 machines with 4 disks | Works. About 15 s of client errors. Losing a new machine then has no effect |

RustFS's [expansion page](https://docs.rustfs.com/en/operations/scaling/storage-pool-expansion) requires every pool to use the same stripe width. Its example adds a single machine to a single machine. It also offers a beta "hot" expansion through the web console, which was not tested.

## Setup

- One cloud machine: 4 virtual cores, 15 GB memory, Linux 6.18, Docker 29.10.1. Each "machine" is a container and each disk is a 2 GB XFS image.
- Disk death is an XFS forced shutdown, which returns I/O errors.
- One client per original machine wrote and read back 4 KB objects, without retries.
- 260 test objects (61 MB before compression) were loaded first. The plan is in [pass-marks.md](A4-self-hosting/pass-marks.md); logs are in `A4-self-hosting/results/`.

```sh
cd docs/spikes/A4-self-hosting && mkdir -p log && docker network create a4 --subnet 10.77.0.0/24
bash garage/install.sh && bash garage/upgrade.sh       # disk swap and add: garage/day2.sh
bash rustfs/install.sh && bash rustfs/day2.sh
bash rustfs/install.sh 1.1.0 && VER=1.1.0 bash rustfs/add.sh 5 'http://rustfs5:9000/data/d{1...4}'
bash seaweed/install.sh && bash seaweed/day2.sh
```

Run `. ./lib.sh; cleanup <name>` between rivals.

## Limits

- **Most jobs ran once**, on one computer, with very little data. Seconds are script time, not a person's time. Compare steps and failures, not seconds.
- The number of machines and copies differs between rivals, so speeds are not a ranking.
- Garage: two early runs failed, first because this computer has no IPv6 (its example config listens on `[::]`), then on the disk swap. The working fix was applied by hand. `day2.sh` now contains it but was not rerun from the start.
- Garage's 2,776 confirmed writes come from two runs, 2,330 and 446.
- Not tested: MinIO (its image can no longer be pulled from Docker Hub here), Ceph, Kubernetes, major-version upgrades, losing a whole machine for good.

## What this suggests for s0 (judgment)

- **Let people add one machine of any size**, as Garage and SeaweedFS do.
- **Adding a machine must never lower protection or stop the cluster.** Check the change before anything restarts, and refuse with a reason.
- **Refill a blank replacement disk without a command**, as RustFS does, and say clearly when a disk has failed.
- **Aim the "easy" promise at these jobs**, with proposed marks: no client errors on other machines, and no hand-edited files. The owner has not approved these.

**Reopen if:** s0 has a server to test, or a rival changes its expansion or repair behavior.
