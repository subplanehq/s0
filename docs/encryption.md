# Encryption at rest

**Status:** built in `src/crypt` and connected to the server. See [what is connected](#what-is-connected).

## Read this first

**s0's encryption is not ready to protect real secrets.** It uses the cryptography in Blood's standard library. Blood's authors call it unaudited and say not to use it in production. For s0 that means:

- Treat encryption in s0 as a preview, like the rest of s0. Don't count on it to meet a legal or contractual duty.
- If the data must be unreadable on a lost disk, also use the operating system's disk encryption, such as LUKS. The two work together.
- Clients that need certainty today can encrypt before they upload.
- A mistake in this code could also make data unreadable. So objects aren't encrypted unless a request, a bucket or the operator asks for it. Users' secret keys are sealed as soon as the server has a key file, and the [installers](../deploy/README.md#the-encryption-key) make one.
- This changes only when an outside audit of Blood's AES-GCM, HKDF and SHA-256, and of `src/crypt`, is done and its findings are fixed.

What we did check: published test vectors pass, and [a separate reader](encryption/read_object.py) built on Python's `cryptography` package reads s0's format. That shows the results are right. It doesn't show that no key leaks through timing or memory.

## What it protects

| Someone has | They learn |
|---|---|
| A disk, or a copy of one | Sizes, times, and everything in "not encrypted" below. Not the contents |
| A disk and the key file | Everything, except objects with customer keys |
| Write access to disks | They can destroy data, or put back an older version of an object with its metadata. Changed contents are noticed and refused |
| A running s0 machine | Everything it can read. Keys are in its memory |

**Not encrypted:** bucket and object names, sizes, tags, user metadata, checksums, and the ETag of objects that use the server key. A checksum or MD5 lets someone with the disk confirm a guess about a small object's contents. With named or customer keys the ETag is not an MD5 of the contents (it is random, or for a part with a customer key an HMAC under that key, so that a part sent again keeps its ETag), but client-requested checksums are still stored.

## Turning it on

**The installers do this for you.** Each new install gets a key file, unless you decline it. It seals users' secret keys, and objects only when you ask. Where the file is, how a machine that joins gets its copy, and how to go without: [the encryption key](../deploy/README.md#the-encryption-key) in the install guide.

Without an installer:

```sh
umask 077
printf 's0-keys 1\ns0 1 raw %s\n' "$(openssl rand -base64 32)" > /etc/s0/keys
s0 server --data /mnt/disk1 --keys /etc/s0/keys
```

**Do this before the first start of a new cluster.** If `--keys` comes later, secret keys that were stored before, the root user's included, stay readable on the disks. New secrets are then sealed.

| Setting | Does |
|---|---|
| `--keys FILE` | Loads the server's keys. A full path. s0 refuses a file that other users can read |
| `--encrypt-all` | Encrypts every new object with the key `s0`, unless the request or the bucket asks for another kind. Needs `--keys` |
| `--lost-keys` | Starts although the key file that sealed the stored secrets is gone. See [below](#if-the-key-file-is-lost) |
| `--customer-keys-over-http` | Accepts customer keys without TLS. Only for a private network |
| `--block-customer-keys` | Refuses customer keys unless the bucket's setting allows them |
| `VAULT_ADDR`, `VAULT_TOKEN` | In the environment, for keys that Vault wrapped. The address must be `https://`, unless Vault runs on the same machine |

At the start s0 prints the name, version and a short print of each key, never the key. All keys load, or s0 doesn't start.

**A missing or wrong key file stops s0.** At each start, every machine compares its keys with the stored secrets: users' secret keys, settings, and the targets of events. If one was sealed with a key that this machine doesn't have, s0 prints which key and version, and ends with status 2. It also never stores the root key from the environment over one that it can't open, so a start without `--keys` doesn't leave it on the disks as plain text.

- The comparison needs the metadata. A machine that can't reach it within 3 seconds opens its port, and compares as soon as it can.
- Expired and damaged secrets don't count, and neither do encrypted objects: s0 answers 503 for an object whose key is missing.
- A cluster that has stored nothing sealed still starts without keys.

## Three kinds of keys

| Client asks for | Key | Who keeps it |
|---|---|---|
| `AES256` | The key `s0` | The operator's key file |
| `aws:kms` with a key ID | The key with that name. Without an ID, the one in the bucket's setting | The operator's key file, or Vault |
| Customer key headers | Sent with every request | The client. s0 stores only a salted check value and the key's MD5, which it must repeat in answers |

- **A bucket's default** applies when a request says nothing. `--encrypt-all` covers the rest.
- **Anything unclear is refused,** never stored plainly: unknown methods, contradicting or repeated headers, unknown key IDs.
- **Customer keys need TLS,** unless `--customer-keys-over-http` is set.
- **Anyone who may write to a bucket may use any named key.** To limit that, use a bucket policy on `s3:x-amz-server-side-encryption-aws-kms-key-id`.
- **Not supported:** `aws:kms:dsse`, encryption contexts, and AWS KMS itself.

## The key file

Every machine has the same file. Only the user that runs s0 may be able to read it:

```text
s0-keys 1
# name version source ...
s0      1 raw   BASE64-OF-32-BYTES
payroll 1 vault my-transit-key vault:v1:...
```

**Back it up away from the cluster.** Without a key, what it encrypted is gone for good, and no copy of the disks helps. A restore after losing all metadata needs the file too.

### If the key file is lost

Users' secret keys, and all encrypted objects, are gone for good. Objects that weren't encrypted are fine. To get them out:

1. Make a new key file, and give the same one to every machine.
2. Stop all machines. Start them with `--keys` and the new file, `--lost-keys`, and a root key in `MINIO_ROOT_USER` and `MINIO_ROOT_PASSWORD`.
3. Sign in with that root key, and copy the objects to a new cluster.

Other users can't sign in, and managing users may fail. Nothing that can't be opened is deleted, except the root key, which the new one replaces. If the file turns up again, start all machines with it and `--lost-keys` once more, with the root key set. From the next start on, the option isn't needed.

### Replacing a key


1. Add version 2 with the word `next` at the end, on every machine, and restart each. They can now read version 2 but don't write it.
2. Remove `next` on every machine.
3. Keep version 1. Objects and secrets stored with it still need it, and without it s0 may not start. A job that wraps old objects' keys again doesn't exist yet. The format allows it without rewriting any data.

Each key's print in the start-up lines is the same on every machine that has the same key.

**Vault** (or OpenBao) can hold the key that wraps the lines of source `vault`. Make a line's value with `vault write transit/encrypt/my-transit-key plaintext=$(openssl rand -base64 32)`. s0 asks Vault only while it reads the file. If Vault is down, running machines go on, but s0 doesn't start: it prints the reason and exits, so whatever runs it must try again. Disabling a key in Vault therefore takes effect at the next restart.

## How it works

```text
key file ─► key `s0` ──HKDF, salt──► wrapping key ──AES-GCM──► data key, one per object
                                                                  ├─HKDF─► body key ──► chunks
                                                                  └─HKDF, part number, salt─► part key ──► chunks
```

- **Chunks:** the body is cut into pieces of 64 KiB, each sealed with AES-256-GCM, which adds 16 bytes. A range read fetches only the chunks it touches. Nothing leaves s0 before its chunk was checked. An empty body is stored as nothing.
- **Nonce:** 3 zero bytes, the chunk's number (8 bytes, big-endian), and 1 for the last chunk or 0. So chunks can't be swapped, and a body can't be cut short. No nonce repeats under one key, because each key seals one body.
- **Fresh keys:** each object and part gets a new key from 32 random bytes of the server.
- **Copies** are opened and sealed again with a new key.
- **The CRC of stored bytes** stays the blob's, so repair and scrubbing need no keys.

### Format, version 1

Numbers are little-endian. The CRC32 covers everything before it.

| Object envelope | Bytes |
|---|---|
| `s0E`, version 1 | 4 |
| Kind: 1 server, 2 named, 3 customer | 1 |
| Name length, then the name | 1 + n |
| Key version | 4 |
| MD5 of the customer key, or zeros | 16 |
| Salt | 16 |
| Check value | 32 |
| Data key, sealed with a zero nonce. All of the above is authenticated with it | 48 |
| CRC32 | 4 |

| Part envelope | Bytes |
|---|---|
| `s0P`, version 1 | 4 |
| Part number | 4 |
| Salt | 16 |
| CRC32 | 4 |

HKDF-SHA256 makes these keys:

| Result | Salt | Secret | Info |
|---|---|---|---|
| Wrapping key (32), then check value (32) | The envelope's | Server or customer key | `s0 wrap v1` |
| Body key | None | Data key | `s0 body v1` |
| Part key | The part's | Data key | `s0 part v1`, part number (4) |

The check value ties an envelope to one key. AES-GCM alone doesn't.

**Documents with secrets,** such as users' secret keys, have a form of their own: `s0S`, version 1, envelope length (2), an envelope of kind 1, and the document sealed as a single last chunk. Its space, a zero byte and its name are authenticated with it, so one user's key can't be put in another's place. Documents stored before stay readable.

## Speed

Measured on one core of a shared cloud machine (Xeon, 2.1 GHz) with `src/crypt/speed.sh`, once:

| Step | Speed |
|---|---|
| Sealing a stream | 1.7 GB/s |
| Checking and opening 1 MiB | 2.7 GB/s |
| A new 4 KB object, with its keys and envelope | 10 µs |

The effect on a whole server hasn't been measured.

## What is connected

On 2026-12-24:

| Piece | State |
|---|---|
| Uploads, downloads, HEAD and copies | Work with all three kinds of keys. Tested through the S3 part, and with the AWS client on simulated storage |
| Multipart uploads | The same. Completing an upload with a customer key needs that key only if the upload has a checksum algorithm, as in S3 |
| Key file and Vault | Loaded by the server at each start |
| Users' secret keys, temporary credentials, the root key and the seed of new secrets | Sealed with the key `s0` from the moment the server has it. **Without `--keys` they are stored as plain text,** and what was stored that way stays so |

## Tested, and not

- **Tested:** random ranges, sizes and piece lengths, for objects and parts. Flipped bits, swapped chunks and parts, cut bodies, changed envelopes, wrong and missing keys, contradicting headers, bad key files. The random tests each come with a planted mistake that they catch. They are evidence, not proof.
- **Tried on a real server, on one machine:** the steps on this page. With Vault 1.18.3, a key wrapped in Vault loads, objects stay readable while Vault is down, and a start without Vault fails with a clear message. With one data folder, replacing a key in the three steps keeps old objects readable. An encrypted object isn't found on the disk by searching for its contents, while a plain one is.
- **Starts with a missing or wrong key file,** on one machine and on three processes on one machine: refused each time, with and without the root key in the environment, while the other two went on. The root key was never on the disks as plain text. `--lost-keys` with a new root key read an unencrypted object.
- **The S3 suite's required encryption tests** pass, according to the [list of known failures](../tests/s3/known-failures.txt), which has none of them.
- **Not tested:** OpenBao, Vault over TLS, and expired Vault tokens. Timing leaks. Whether keys stay in memory after use: s0 wipes a body's key once an upload is complete, but copies elsewhere may remain.
