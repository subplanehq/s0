# Web server: what was measured

2026-12-23, one cloud VM with 4 virtual cores, Blood 0.0.19. The server had cores 0 and 1 with two loops, the clients cores 2 and 3. Loopback only. A toy stood in for the S3 actor: no signatures, no storage.

## Small GETs against spike 1

4 KB answers, keep-alive, one request at a time per connection. Three rounds of 3 s, medians. "Spike 1" is its server with signature check and storage taken out, so both sides do sockets, framing and copying.

| Connections | Spike 1, GET/s | `web`, GET/s | Spike 1, CPU per GET | `web`, CPU per GET |
|---|---|---|---|---|
| 16 | 78,701 | 84,166 | 8.2 us | 11.6 us |
| 64 | 123,864 | 148,721 | 7.7 us | 10.1 us |
| 256 | 100,026 | 109,603 | 8.1 us | 10.9 us |

- **Requests per second:** not slower than spike 1 at any setting. The client was close to its limit, so these are lower bounds.
- **CPU per request is about a third higher**, 2.4 to 3.4 us more. A whole signed GET cost 14 us in spike 1, so that adds roughly a fifth. The parsing and answering in `flow.blood` take 1.2 us. The rest is mail, copies in the toy, and the system.
- Each request costs one read and one write call.

## Slow clients

2,000 connections at once for 45 s: half uploading, half downloading, 256 KiB to 1.25 MiB each at 16 to 255 KiB/s. Uploads were half chunked, and one request in 20 was cut off in the middle.

- 11,243 transfers finished with the right bytes or checksum. None was wrong or refused. 615 were cut off on purpose.
- Memory stayed between 23 and 24 MB from the 10th second to the end.

## Not measured

A real network, more than two loops, clients that attack on purpose, and `web` with the real `s3`. That is the `speed` part's job.
