#!/usr/bin/env python3
"""Reads the format of docs/encryption.md without any s0 code, using the `cryptography` package.

usage: read_object.py SECRET ENVELOPE STORED [PART_ENVELOPE]     (all in hex, prints hex)

SECRET is the server's or the customer's key. With no arguments it reads the example that
src/crypt/crypt_tests.blood pins, and RFC 5869's third test case.
"""
import hashlib, re, struct, sys, zlib
from pathlib import Path
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

CHUNK, TAG = 65536, 16


def hkdf(salt, secret, info, n):
    return HKDF(hashes.SHA256(), n, salt or None, info).derive(secret)


def data_key(secret, e):
    assert e[:4] == b"s0E\x01" and struct.unpack("<I", e[-4:])[0] == zlib.crc32(e[:-4])
    at = 6 + e[5]
    salt, check, sealed = e[at + 20:at + 36], e[at + 36:at + 68], e[at + 68:at + 116]
    both = hkdf(salt, secret, b"s0 wrap v1", 64)
    assert both[32:] == check, "another key"
    return AESGCM(both[:32]).decrypt(bytes(12), sealed, e[:at + 68])


def body(key, stored):
    out, n = b"", (len(stored) + CHUNK + TAG - 1) // (CHUNK + TAG)
    for i in range(n):
        nonce = bytes(3) + struct.pack(">QB", i, i == n - 1)
        out += AESGCM(key).decrypt(nonce, stored[i * (CHUNK + TAG):(i + 1) * (CHUNK + TAG)], None)
    return out


def read(secret, envelope, stored, part=None):
    k = data_key(secret, envelope)
    if part is None:
        return body(hkdf(b"", k, b"s0 body v1", 32), stored)
    assert part[:4] == b"s0P\x01" and struct.unpack("<I", part[-4:])[0] == zlib.crc32(part[:-4])
    return body(hkdf(part[8:24], k, b"s0 part v1" + part[4:8], 32), stored)


def noise(seed, n):
    return b"".join(hashlib.sha256(f"{seed} {i}".encode()).digest() for i in range(n // 32 + 1))[:n]


def example():
    assert hkdf(b"", b"\x0b" * 22, b"", 42).hex().startswith("8da4e775a563c18f715f802a063c5a31b8a11f5c5ee1879ec3454e5f3c738d2d")
    tests = Path(__file__).parents[2] / "src/crypt/crypt_tests.blood"
    envelope, stored, part, tail, digest = re.search(r'GOLDEN: str = "([^"]+)"', tests.read_text())[1].split()
    secret = bytes(range(32, 64))
    assert read(secret, bytes.fromhex(envelope), bytes.fromhex(stored)) == b"hello, s0"
    # The part is 65,541 bytes, so seal it here too and compare.
    e, p = bytes.fromhex(envelope), bytes.fromhex(part)
    key = AESGCM(hkdf(p[8:24], data_key(secret, e), b"s0 part v1" + p[4:8], 32))
    plain = noise(4, CHUNK + 5)
    ours = key.encrypt(bytes(12), plain[:CHUNK], None) + key.encrypt(bytes(3) + struct.pack(">QB", 1, 1), plain[CHUNK:], None)
    assert ours[CHUNK:].hex() == tail and hashlib.sha256(ours).hexdigest() == digest
    assert read(secret, e, ours, p) == plain
    print("ok: both examples agree")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        example()
    else:
        print(read(*map(bytes.fromhex, sys.argv[1:])).hex())
