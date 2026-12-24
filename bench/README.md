# s0 speed against its rivals

`run.sh` runs the loads of spikes [1](../docs/spikes/01-small-objects.md), [2](../docs/spikes/02-uploads.md) and [A1](../docs/spikes/A1-ai-workloads.md) against s0, RustFS and SeaweedFS on one machine. `report.py` sets the results against the targets of [the architecture](../docs/architecture.md) and [the AI page](../docs/ai-performance.md).

**Results:** the first full run is under way and lands here next.

## Run it

Needs Linux, root, 4 cores, 25 GB of free disk, Blood, Docker, Go, gcc, `libisal-dev` and `libssl-dev`.

```sh
bench/setup.sh /tmp/b                            # builds everything, once for each version of s0
for r in 1 2 3; do
  for s in s0 rustfs seaweedfs; do bench/run.sh /tmp/b out $r $s; done    # 3 to 5 minutes each
  bench/run.sh /tmp/b out $r c upload
done
bench/report.py out
```

One part alone, about a minute: `bench/run.sh /tmp/b out 1 s0 small`. The parts are `small`, `ai`, `upload` and `slow`.
