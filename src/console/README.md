# Web console

Plain HTML, CSS and JavaScript in `site/`, without a build step or outside code. `embed.sh` copies the files into `site.blood`, which becomes part of the binary. A test fails if that was forgotten.

`console.answer(path)` gives the whole answer to `GET /s0/console...`, with its security headers. `console.file(path)` gives only type and bytes.

## How it works

- **Signing in:** the page signs every request with the key a person types in, as any S3 client does. The server keeps no sessions, and a user can do exactly what their policies allow.
- **Keys stay in memory.** Objects are served from the console's own address, so an HTML file in a bucket could read `localStorage` or cookies. That is why a reload signs out, and why links to objects always download.
- **Hashes are in JavaScript,** because browsers offer `crypto.subtle` only over HTTPS and on localhost.
- **Uploads** carry a CRC32. Files over 16 MiB go in parts, three at a time. An existing object is replaced only after asking.
- **Jobs on the cluster** run with `dry-run` first. The console shows the forecast or the refusal before anything starts.

## Limits

- Browsers can't ask for names with `.` or `..` between slashes, so the console lists such objects but can't open or delete them.
- Lifecycle, CORS, encryption and retention are edited as XML.
- Only recorded answers have tested removing or replacing a machine and emptying or erasing a disk. Joining, stopping, settings and checking all data ran on a real cluster.

## Tests

```sh
./check.sh console                                          # what the binary holds
for i in 1 2 3; do node src/console/browser/run.mjs --part $i/3 & done; wait
node src/console/browser/cluster.mjs                       # three real machines, about 45 seconds
```

The second one starts `.blood/s0 server --memory` and uses the console in Chromium. The third one grows a real cluster from one machine to three, from the console in `.blood/s0`. Both need Playwright. `--pictures DIR` keeps screenshots, and `--direct` tests the console inside the binary.
