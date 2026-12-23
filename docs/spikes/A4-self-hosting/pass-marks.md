# A4 rival baseline: plan (written before any run)
Pass marks: none for rivals. The only mark in the project is s0's own: working cluster < 10 min (README s13). It is not adjusted here.
Machines = containers on one docker network; disks = 2 GB XFS loop images. Versions: old N-1 -> new N.
Measured per rival: operator steps, config lines, scripted seconds.
1 INSTALL  images already pulled (pull time reported apart). Clock: first command -> signed PUT+GET of 1 object OK via every node. Preload 60 x 1 MiB + 200 x 4 KiB, sha256 kept.
2 ADD MACHINE  smallest documented step that adds one equal machine. Steps, seconds, client errors, does old data move by itself?
3 REPLACE DISK  kill one disk with an XFS shutdown (I/O errors), then swap in a blank one the documented way. Is the fault visible to the operator? Does it heal alone? Seconds until full redundancy, checked independently, not by status output.
4 UPGRADE  one machine at a time to N, each waiting for documented readiness.
Clients during 2-4: one prober per original node, PUT 4 KiB + GET it back, 5 s timeout, no SDK retries, ~5/s. Errors are split: on the node being worked on (a load balancer hides these) and on other nodes (a real outage).
At the end all preloaded objects and every acknowledged probe write are read back.
