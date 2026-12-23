# Durability: protection tiers, placement and repair

Lens: durability. Date: 2026-12-23. Models and raw output: `docs/research/models/durability/` (`results.txt` holds every number marked [derived: file]).

## 1. Verdict

- **8+3 on 12 machines misses eleven nines on hard disks, even with independent failures: 9.8 nines** in our model. NVMe reaches 11.0. At 100 machines the same model gives 14.7.
- With shared causes added, every scheme lands between **3.6 and 5 nines at every size** under our mid assumptions. Rack loss, bad disk batches and software bugs dominate. Eleven nines is the wrong pass mark.
- **The tiers are the weakest part of the design.** They cost 3× where MinIO's default costs 1.33×, re-encode all data at 7 and 12 machines, and 8+3 cannot survive losing one of three racks or zones.
- **Use one code: RS 8+4 from 6 machines up, shortened to 4+4 below that.** Place shards on disks, with a cap per machine.
- Spend the effort on delete quarantine, metadata snapshots and placement checks. More parity does not address the largest risks.

## 2. Flaws found

| # | Flaw and failing scenario | Severity | Fix |
|---|---|---|---|
| 1 | **3× on 3–6 machines buys little that is promised.** Data survives 2 losses, but 3 metadata copies hold a guarantee of 1, as the table itself says. On 4 machines × 4 × 24 TB, MinIO's 12+4 gives 288 TB usable and s0 gives 128 TB. A MinIO user over 44% full cannot move to the same hardware [derived]. | Serious | Put several shards on one machine: 4+4 (2.0×) or 8+4 (1.5×) |
| 2 | **8+3 fails on three racks or zones.** With 12 machines in 3 racks, 11 shards land 4+4+3, so losing a rack **loses 67% of the data** while metadata (3+2+2) survives. Section 5.8 lets a cluster span zones [derived: correlated.py]. | Serious | 8+4 places 4 per rack and survives |
| 3 | **Tier changes contradict spike 5's "fair share" rule.** Going from 11 to 12 machines should move 8.3% of the data. Converting to 8+3 reads all of it and writes 1.375× the user data, about 11 times the fair share. | Serious | One code at all sizes, so growth only moves shards |
| 4 | **Repair on a 95% full cluster is impossible below 20 machines.** At 12 machines the survivors have room for 58% of a lost machine. Self-healing needs fill below 1 − 1/N: 91.7% at 12, 85.7% at 7, 75% at 4 [derived: misc.py]. | Serious | Show "can heal" headroom. Refuse new writes above it. Repair the worst groups first |
| 5 | **Promise 1 and the write rule disagree.** With 2 of 12 machines down, 5.4 accepts an 8+2 write. That confirmed write survives 2 losses, not the 3 listed. | Serious | State two levels: a full guarantee and a minimum guarantee. The owner must choose |
| 6 | **Waiting for all 11 shards ruins the tail.** If each machine is slow 1% of the time, 10.5% of writes hit a slow one. Confirming at 10 of 11 cuts that to 0.5% but weakens the guarantee. | Serious | On 12+ machines, confirm 8+4 at 11 of 12: 0.6%, and it still survives 3 losses. Smaller clusters must wait for all 12 |
| 7 | **The small-object log breaks spike 3's limit.** Surviving 3 losses needs 4 log copies. 4 + 1.375 = 5.4 bytes per user byte before compaction. The limit, read as 3× the 1.375× protected size, is 4.1. | Serious | Redefine the limit, or code the log. Decide with the storage-engine lens |
| 8 | **Repair by moving a group's disk leaves a write hole.** On 12 machines, one dead machine is in 11 of 12 groups. Until each group is remapped, full-width writes fit only in the remaining twelfth. | Serious | Versioned group map: new segments use the new member at once, old segments backfill |
| 9 | **Losing the control group loses everything.** It holds the only group-to-disk map. Segment headers carry just the object key and version. | Serious | Add group, shard number and map version to every header |
| 10 | **Rebuilding metadata from segments can bring back deleted objects** and lose locks, because deletes and policies are not in the segments. That breaks promises 3 and 7. | Serious | Regular range snapshots plus log tails, stored in the coded data tier |
| 11 | Uneven machines strand space. With 6 × 100 TB and 6 × 288 TB machines, 8+3 can use 57% of raw capacity. 8+4 with two shards allowed per machine can use 100% [derived: misc.py]. | Minor | Cap per machine, not exactly one |
| 12 | "Machine losses survived" ignores bad sectors. After 3 losses on 12 machines, 75% of stripes have no margin. Rebuilding them reads 1,508 TB and meets about 12 bad sectors at the datasheet limit. | Minor | Promise "M machines plus D disks", never the bare maximum |

## 3. What the math says

### Assumptions

| Input | Value | Basis |
|---|---|---|
| Hard disk failure rate | 1.30%/yr | [source] Backblaze Q3 2026 fleet. Its 20 TB+ disks: 0.94%; worst such model: 4.75% |
| SSD failure rate | 0.90%/yr | [source] Backblaze boot SSDs, 2018 to mid-2023. Old, and not data drives |
| Machine and all its data lost | 1%/yr | [judgment] The most influential input |
| Machine | 12 × 24 TB HDD or 12 × 15.36 TB NVMe, 80% full | [judgment] |
| Repair speed | 50 MB/s per HDD, 500 MB/s per NVMe, 25% of one 25 GbE port | [judgment] |
| Wait before repair | 15 minutes | [source] Ford 2010 |

The Markov chain repairs the worst stripes first. An event simulation at accelerated failure rates gave results 1.4 to 2.7 times lower, so the chain is slightly pessimistic [measured: `python3 montecarlo.py`].

### Independent failures only (hard disks) [derived: independent.py]

| Code | Machines | Disk rebuild | Machine rebuild | Nines per object-year | Nines, machine loss at 5%/yr | Nines, machines never lost |
|---|---|---|---|---|---|---|
| 3 copies | 4 | 5.9 h | 71 h | 9.2 | 7.4 | 12.2 |
| 4+2 | 7 | 7.4 h | 89 h | 7.6 | 5.8 | 10.7 |
| 8+3 | 12 | 7.3 h | 87 h | **9.8** | 7.3 | 15.2 |
| 8+3 | 100 | 0.8 h | 9.7 h | 14.7 | 12.4 | 16.6 |
| 8+4 | 13 | 6.7 h | 80 h | 13.0 | 9.8 | 20.6 |
| 8+4 | 100 | 0.8 h | 9.7 h | 20.0 | 17.0 | 22.0 |

One guess, how often a whole machine's data dies, moves the 12-machine answer by 8 nines. Rebuild times assume perfect spreading; section 5 uses the busiest disk.

### With shared causes (mid case) [derived: correlated.py; event rates are judgment]

Assumed: a site power event every 10 years that destroys each machine's data with 0.5% chance; a firmware fault hitting a third of the disks at 1e-4/yr; a rack destroyed at 1e-4/yr; a bug or operator error at 1e-3/yr destroying 1% of data.

| Layout | Independent | Power | Bad batch | Rack | Software | Total nines |
|---|---|---|---|---|---|---|
| 8+3, 12 machines, 3 racks | 1e-10 | 2e-8 | 5e-5 | 2e-4 | 1e-5 | 3.6 |
| 8+4, 12 machines, 3 racks | 3e-12 | 2e-10 | 4e-5 | 0 | 1e-5 | 4.3 |
| 8+3, 100 machines, 10 racks | 2e-15 | 2e-8 | 5e-5 | 0 | 1e-5 | 4.2 |

The low and high cases move totals to about 5 and 3 nines. Published evidence agrees that shared causes dominate:
- Google measured stripe MTTF for RS(8,4) at 5.11e7 days with correlated failures and 1.80e16 without: a factor of 350 million [source: Ford 2010, table 3]. That study counts unavailability, not permanent loss.
- 0.5–1% of nodes typically stay down after a power outage [source: Copysets 2013].
- An HPE firmware fault killed SSDs at 32,768 hours of use, so disks installed together could fail together [source: Irish NCSC advisory].
- Kyoto University lost about 77 TB to a backup software fault [source: TechXplore].

**Break-even:** eleven nines requires software and operators to destroy under 1e-11 of the data per year, such as one event losing 1% every billion cluster-years. Nobody can show that.

### What should replace "eleven nines"

Backblaze publishes an eleven-nines calculation, then calls anything past about the eighth nine "purely academic" [source]. Replace the mark with five checks:

1. **Exact guarantee.** Enumerate every allowed set of M machines + D disks, and every single rack, against the real placement map. Zero groups lost.
2. **Burst curve.** Publish the chance and share of loss when 1%, 5% and 10% of machines die together.
3. **Time at risk.** Groups that can take only one more failure are repaired within 1 hour at 100 machines and 48 hours at 12. On hard disks, the model needs about 31 hours at 13 machines with half of disk time.
4. **Shared causes.** No stripe has more than 4 shards on one disk model and firmware version, wherever the hardware mix allows it. No upgrade step or cleanup run can destroy more than 4 shards of any stripe.
5. **Published model** at or below 1e-11 for 12+ machines, labelled "independent failures only".

### Metadata against data [derived: misc.py]

| Copies | Quorum lost, per year | All copies lost, per year |
|---|---|---|
| 3 | 7e-8 | 4e-14 |
| 5 | 4e-13 | 2e-25 |
| 7 | 3e-18 | 3e-36 |

- On 3–6 machines, **metadata is the weaker side**: 7.2 nines against 9.2 for 3 copies of data, unless a surviving minority can be recovered.
- On 12+, **data is weaker** by many orders. The seventh copy is there for the 3-machine guarantee, not for probability. Losing one 256 MB range hides about 640,000 objects.
- Seven Raft copies do not help if every replica applies the same bug or one SSD model fails together. Snapshots do.

## 4. Codes

[derived: misc.py, with repair figures from the cited papers]

| Code | Raw per usable | Survives | Shards read per repair | Risk |
|---|---|---|---|---|
| RS 4+2 | 1.50 | 2 | 4 | Low |
| RS 8+3 | 1.38 | 3 | 8 | Low |
| **RS 8+4** | 1.50 | 4 | 8 | Low; the only layout the README measured |
| RS 10+4 (SeaweedFS default) | 1.40 | 4 | 10 | Low |
| Azure LRC (12,2,2) | 1.33 | 3, and 86% of 4 | 6.75 | Medium |
| Hitchhiker 10+4 | 1.40 | 4 | about 6.5 | Medium |
| Clay 10+4 | 1.40 | 4 | 3.25 | High; 256 sub-chunks |
| Google wide LRC 96-of-105 | 1.09 | Not computed | 25.2 | High; needs 100+ domains |

- **Repair-saving codes solve a small problem.** Average repair traffic is 151 MB/s at 100 machines, and a 30-day scrub reads 59 times more. They would mainly shorten the 87-hour machine rebuild at 12 machines.
- **Ceph is dropping Clay.** It cut recovery network use by about 50% but slowed client I/O, and support ends in the V release [source: Ceph blog].
- Record a code number in each stripe header so an LRC can be added later. It would save 11% of raw disk.

## 5. Placement

[derived: placement.py, RS 8+4, 12 × 24 TB per machine. Rebuild time is set by the busiest disk]

| Machines | Groups per disk | Groups | Disk rebuild | Chance that a burst loses anything |
|---|---|---|---|---|
| 100 | 10 | 1,000 | 10.8 h | 1.0% (5 machines) |
| 100 | 100 | 10,000 | 2.6 h | 10% |
| 100 | 300 | 30,000 | 1.4 h | 27% |
| 1,000 | 10 | 10,000 | 10.7 h | 0.02% (10 machines) |
| 1,000 | 100 | 100,000 | 1.1 h | 0.2% |

- For a given burst, the **expected** loss is the same however many groups there are. More groups mean more frequent, smaller losses.
- **At 12 machines, limiting combinations does nothing.** Any 4 dead machines lose 67% of 8+3 data, whatever the group count.
- Use about **100 groups per disk**. It is also Ceph's default target [source]. The map is about 100,000 entries at 1,000 machines, which one control group can hold.

| Method | Verdict |
|---|---|
| Explicit group map, balanced by a solver | **Use.** Exact balance, checkable guarantees, small moves |
| CRUSH | Reject. Its gain is avoiding a map, and we already have a consistent one |
| Consistent hashing (Dynamo style) | Reject. Poor control of racks, caps and mixed sizes. Garage itself now computes an optimal layout |
| Power of two choices | Use inside the map: put each new segment in the emptier of two groups |
| Shuffled copysets (Tectonic keeps about 100 shuffles) | Use as the way to generate groups |

**Scrubbing.** A 30 TB disk takes 30–42 hours to read or write in full, so never rebuild onto one disk. Scrub every 30 days (12 MB/s, 6% of the disk). NetApp typically used two weeks, which would cost 12%. Once a month, also decode a 1% sample across machines, because per-disk checksums cannot see a stripe whose parity was computed wrongly.

**Repair priority.** Order by failures left, then age. Give groups with no margin up to half of disk time, even if latency suffers. Limit everything else to 20–25%.

## 6. Options

| | A. README tiers | B. One code, capped shards | C. MinIO-style fixed sets | D. B plus LRC at scale |
|---|---|---|---|---|
| Overhead, 4 machines | 3.0× | 2.0× (1.5× optional) | **1.33×** | as B |
| Overhead, 12+ | **1.38×** | 1.5× | 1.5× at 12, 1.33× at 16 | 1.33× from 17 machines |
| Survives, 4 machines | 1 (metadata limit) | 2 for data, 1 for metadata | 1, with nothing spare | as B |
| Survives, 12+ | 3 | 4 for data, 3 for metadata | 4 | 3 |
| One of 3 racks lost | **Fails** | Survives | Survives at 12 machines | Fails |
| Growth | Re-encodes twice | Moves shards | Adds a whole pool | Re-encodes cold data |
| Heals without a new disk | Yes | Yes | No; the new disk is the limit, 24+ h | Yes |
| Code paths to test | 3 | **1** | 1, with many shapes | 2 |
| Fails if | Users compare capacity | Solver is wrong | Disks are mixed or slow to be replaced | Extra complexity hides bugs |
| Fit with Blood | Good | **Best; 8+4 is measured** | Good | Later |

**Best case for C.** It needs no placement map or rebalancing, and it wins on capacity at 4 machines. But 12+4 on 4 machines leaves nothing spare after one loss: 3.3 nines against 7.7 for 4+4 [derived: layouts.py]. With fixed sets, it also cannot rebuild until someone replaces the disk [judgment]. Its lesson, several shards per machine, is what B borrows.

## 7. Recommendation: option B

| Machines | Code | Max shards per machine | Data survives (machines + disks) | Overhead | Metadata |
|---|---|---|---|---|---|
| 1 | 8+4 with 12+ disks, 4+4 below that | all | 0 + 4 | 1.5–2.0× | up to 3 disks |
| 2 | Not supported without a third voter. With a small witness: 4+4 | 4 | 1 + 0 | 2.0× | 2 + witness |
| 3 | 4+4 | 3 | 1 + 1 | 2.0× | 3 |
| 4–5 | 4+4; **8+4 as a capacity option** | 2; 3 | 2 + 0 or 1 + 2; 1 + 1 | 2.0×; 1.5× | 3; 5 at 5 machines |
| 6–11 | 8+4 | 2 | 2 + 0 or 1 + 2 (3 + 0 at 11) | 1.5× | 5 |
| 12+ | 8+4 | 1; 2 while a machine is down | 4 + 0 or 3 + 1 | 1.5× | 7 |

- The promise is always the weaker of data and metadata, so publish "3 machines" at 12+, not 4.
- **4+4 is 8+4 with four data shards set to zero.** One kernel serves both. Two 4+4 stripes merge into one 8+4 stripe by XORing their parity, so data shards are not rewritten. All 495 survivor sets decode, and 10,000 random merges matched [measured: `python3 mother_code.py`]. The two stripes must be written with different column halves and on disks that respect the cap.
- "One machine more than the stripe width" is no longer needed. On 11 survivors, 8+4 puts two shards on one machine and still survives 3 more losses.
- It costs 9% more raw disk than 8+3. In return it survives a rack loss at 3 racks, tolerates a slow machine on writes, and keeps one format.
- At 3 machines, 4+4 is honestly weaker than 3 copies if two machines' data is destroyed (4.7 against 8.9 nines). Offer 3 copies for clusters with 1–2 disks per machine.
- **Quarantine deletes.** Cleanup marks segments dead, then waits at least 24 hours before freeing them. Garage traced critical bug #39 to faulty cleanup, and now delays table cleanup by 24 hours [source].

**Rejected:** 8+3 (racks), 4+2 (7.6 nines at 7 machines), 10+4 (needs 14 domains), Clay and Hitchhiker (little gain), wide codes (too few machines).

**Rivals on 2 machines:** Garage with 2 copies becomes read-only when one is down. MinIO's design document shows a 2-host layout. SeaweedFS offers 2 copies without erasure coding.

## 8. Spikes

| Spike | Question | Smallest experiment | Pass mark | Needs | Decision it flips |
|---|---|---|---|---|---|
| **5a Placement solver** (new, run first) | Can a map meet every cap at 1–1,000 machines with mixed disks? | Blood solver plus exhaustive failure check; add and remove machines | Zero groups lost in the guaranteed set; moves at most 1.1× fair share; strands under 5% where a layout exists | This machine | B or C |
| **5b Code kernel** | Is one 8+4 kernel fast enough, including repair and 4+4? | Encode, decode 1–4 losses, merge | At least 90% of the README's 8+4 speed; all 495 sets decode | This machine | Final code. Merge into spike 1, and **change its 8+3 to 8+4** |
| **5c Repair policy** | How much client latency does each hour of rebuild cost? | Simulate queues; then lose a machine, also at 88% and 95% full | No-margin groups done first; otherwise p99 rises under 50% | Simulation here; real run needs 4+ machines with hard disks | Repair share, fill limit |
| **5d Total metadata loss drill** (new, **before spike 3 fixes the format**) | Can we rebuild after losing the control group or a range? | Wipe metadata; restore from snapshots, log tails and headers | Every confirmed object back, no deleted object returns, all locks hold | This machine | Segment header, snapshot design |
| **5e Quorum confirm** | Is confirming at 11 of 12 safe? | Add it to spike 2's model | No promise broken | This machine | Tail design |

Change in spike 5: replace "eleven nines" with section 3's five checks. Replace the 95% test on 12 machines with "88% heals fully; 95% repairs the worst groups first, then alarms".

## 9. Challenges to fixed decisions

1. **Decision 4 says "1 to 1,000 machines", but 5.4 refuses 2.** Either allow 2 plus a witness, or say "1, or 3 to 1,000".
2. **Promise 1 conflicts with degraded writes** (flaw 5). The owner should choose between refusing writes earlier and publishing two guarantee levels. I recommend two levels, returned in a response header and a metric.

## 10. Sources and limits

**Opened:** [Backblaze Q3 2026](https://www.backblaze.com/blog/backblaze-drive-stats-for-q3-2026/), [Backblaze SSD 2023](https://www.backblaze.com/blog/ssd-edition-2023-mid-year-drive-stats-review/), [Backblaze durability](https://www.backblaze.com/blog/cloud-storage-durability/), [Ford 2010](https://www.cs.princeton.edu/courses/archive/spring13/cos598C/Ford.pdf), [Copysets](https://www.usenix.org/system/files/conference/atc13/atc13-cidon.pdf), [Tectonic](https://www.usenix.org/system/files/fast21-pan.pdf), [Azure LRC](https://www.usenix.org/system/files/conference/atc12/atc12-final181_0.pdf), [Google wide LRC](https://www.usenix.org/system/files/fast23-kadekodi.pdf), [Clay](https://www.usenix.org/system/files/conference/fast18/fast18-vajha.pdf), [Hitchhiker](https://research.facebook.com/file/237476094961438/publication00049_download0001.pdf), [Scrubbing, FAST'10](https://www.usenix.org/legacy/event/fast10/tech/full_papers/schroeder.pdf), [Seagate Exos](https://www.seagate.com/content/dam/seagate/en/content-fragments/products/datasheets/exos-m-v1-2/exos-v1-2-DS2045-4-2511-en_US.pdf), [Ceph plugin removal](https://www.ceph.io/en/news/blog/2025/ending-support-for-ec-plugins/), [Ceph placement groups](https://raw.githubusercontent.com/ceph/ceph/main/doc/rados/operations/placement-groups.rst), [MinIO sizing](https://raw.githubusercontent.com/minio/minio/master/docs/distributed/SIZING.md) and [design](https://raw.githubusercontent.com/minio/minio/master/docs/distributed/DESIGN.md), [RustFS parity](https://docs.rustfs.com/installation/requirement/ec-configuration), [SeaweedFS EC](https://github.com/seaweedfs/seaweedfs/wiki/Erasure-Coding-for-warm-storage), [Garage internals](https://garagehq.deuxfleurs.fr/documentation/design/internals/), [configuration](https://garagehq.deuxfleurs.fr/documentation/reference-manual/configuration/) and [layout](https://garagehq.deuxfleurs.fr/documentation/operations/layout/), [HPE SSD advisory](https://ncsc.gov.ie/pdfs/HPE_Advisory.pdf), [Kyoto loss](https://techxplore.com/news/2022-01-bug-backup-software-results-loss.html).

**Not verified**
- Rates for rack loss, bad batches, software faults and whole-machine loss are guesses. No public data was found for clusters of this size.
- Papers were searched for the cited figures, not read end to end. Shuffle sharding isolates tenants, so I left it out of the placement comparison.
- Repair speeds and client impact are assumed. This machine has no hard disk.
- Current failure rates for data-centre NVMe drives were not found.
- Sector error counts use the datasheet limit. Real rates may be much lower.
