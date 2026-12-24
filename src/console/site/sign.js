// AWS Signature V4 and the checksums it needs. In plain JavaScript, because browsers offer crypto.subtle only over
// HTTPS and on localhost, and s0 may also run on a private network without TLS.

const text = new TextEncoder()
export const bytes = (x) => (typeof x === "string" ? text.encode(x) : x)
export const hex = (b) => Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("")
export const base64 = (b) => btoa(String.fromCharCode(...b))

const K = new Uint32Array(64)
const START = new Uint32Array(8)
{
  // The first bits of the cube and square roots of the first primes.
  const part = (x) => ((x - Math.floor(x)) * 4294967296) | 0
  let n = 0
  for (let p = 2; n < 64; p++) {
    let prime = true
    for (let d = 2; d * d <= p; d++) if (p % d === 0) prime = false
    if (!prime) continue
    if (n < 8) START[n] = part(Math.sqrt(p))
    K[n++] = part(Math.cbrt(p))
  }
}

export function sha256(input) {
  const data = bytes(input)
  const size = ((data.length + 8) >> 6) * 64 + 64
  const all = new Uint8Array(size)
  all.set(data)
  all[data.length] = 128
  const view = new DataView(all.buffer)
  view.setUint32(size - 8, Math.floor(data.length / 536870912))
  view.setUint32(size - 4, (data.length << 3) >>> 0)
  const h = new Uint32Array(START)
  const w = new Uint32Array(64)
  const turn = (x, n) => (x >>> n) | (x << (32 - n))
  for (let at = 0; at < size; at += 64) {
    for (let i = 0; i < 16; i++) w[i] = view.getUint32(at + i * 4)
    for (let i = 16; i < 64; i++) {
      const a = w[i - 15]
      const b = w[i - 2]
      w[i] = w[i - 16] + (turn(a, 7) ^ turn(a, 18) ^ (a >>> 3)) + w[i - 7] + (turn(b, 17) ^ turn(b, 19) ^ (b >>> 10))
    }
    let [a, b, c, d, e, f, g, k] = h
    for (let i = 0; i < 64; i++) {
      const t = (k + (turn(e, 6) ^ turn(e, 11) ^ turn(e, 25)) + ((e & f) ^ (~e & g)) + K[i] + w[i]) | 0
      const u = ((turn(a, 2) ^ turn(a, 13) ^ turn(a, 22)) + ((a & b) ^ (a & c) ^ (b & c))) | 0
      k = g; g = f; f = e; e = (d + t) | 0; d = c; c = b; b = a; a = (t + u) | 0
    }
    h[0] += a; h[1] += b; h[2] += c; h[3] += d; h[4] += e; h[5] += f; h[6] += g; h[7] += k
  }
  const out = new Uint8Array(32)
  const o = new DataView(out.buffer)
  h.forEach((x, i) => o.setUint32(i * 4, x))
  return out
}

export function hmac(key, message) {
  let k = bytes(key)
  if (k.length > 64) k = sha256(k)
  const m = bytes(message)
  const inner = new Uint8Array(64 + m.length).fill(0x36, 0, 64)
  const outer = new Uint8Array(96).fill(0x5c, 0, 64)
  k.forEach((x, i) => { inner[i] ^= x; outer[i] ^= x })
  inner.set(m, 64)
  outer.set(sha256(inner), 64)
  return sha256(outer)
}

const CRC = Array.from({ length: 8 }, () => new Uint32Array(256))
for (let i = 0; i < 256; i++) {
  let c = i
  for (let j = 0; j < 8; j++) c = c & 1 ? (c >>> 1) ^ 0xedb88320 : c >>> 1
  CRC[0][i] = c
}
for (let i = 0; i < 256; i++) for (let t = 1; t < 8; t++) CRC[t][i] = (CRC[t - 1][i] >>> 8) ^ CRC[0][CRC[t - 1][i] & 255]

// CRC32 as S3 sends it: four bytes in base64.
export function crc32(b) {
  const [t0, t1, t2, t3, t4, t5, t6, t7] = CRC
  let c = -1
  let i = 0
  for (; i + 8 <= b.length; i += 8) {
    c ^= b[i] | (b[i + 1] << 8) | (b[i + 2] << 16) | (b[i + 3] << 24)
    c = t7[c & 255] ^ t6[(c >>> 8) & 255] ^ t5[(c >>> 16) & 255] ^ t4[c >>> 24] ^ t3[b[i + 4]] ^ t2[b[i + 5]] ^ t1[b[i + 6]] ^ t0[b[i + 7]]
  }
  for (; i < b.length; i++) c = (c >>> 8) ^ t0[(c ^ b[i]) & 255]
  c = ~c
  return base64(new Uint8Array([c >>> 24, c >>> 16, c >>> 8, c]))
}

// Percent-encodes everything but A-Z a-z 0-9 - . _ ~, and the bytes in `keep`.
export function encode(x, keep = "") {
  let out = ""
  for (const b of bytes(x)) {
    const c = String.fromCharCode(b)
    out += /[A-Za-z0-9\-._~]/.test(c) || keep.includes(c) ? c : "%" + b.toString(16).toUpperCase().padStart(2, "0")
  }
  return out
}

const stampOf = (ms) => new Date(ms).toISOString().replace(/[-:]|\.\d+/g, "")
const REGION = "us-east-1"


function signature(secret, stamp, service, canonical) {
  const day = stamp.slice(0, 8)
  const scope = `${day}/${REGION}/${service}/aws4_request`
  const key = [day, REGION, service, "aws4_request"].reduce((k, part) => hmac(k, part), bytes("AWS4" + secret))
  return hex(hmac(key, `AWS4-HMAC-SHA256\n${stamp}\n${scope}\n${hex(sha256(canonical))}`))
}
// `query` holds [name, value] pairs that are already percent-encoded.
export const sorted = (query) => query.map(([k, v]) => [k, v]).sort((a, b) => (a[0] === b[0] ? (a[1] < b[1] ? -1 : 1) : a[0] < b[0] ? -1 : 1)).map(([k, v]) => `${k}=${v}`).join("&")

// Returns the headers to send. `headers` have lower-case names. `hash` is the body's SHA-256 in hex, or UNSIGNED-PAYLOAD.
export function sign(keys, { method, host, path, query = [], headers = {}, hash, service = "s3", now }) {
  const stamp = stampOf(now)
  const all = { ...headers, "x-amz-date": stamp, "x-amz-content-sha256": hash }
  const covered = { host, ...all }
  const names = Object.keys(covered).sort()
  const canonical = [method, path, sorted(query), ...names.map((n) => `${n}:${String(covered[n]).trim().replace(/ +/g, " ")}`), "", names.join(";"), hash].join("\n")
  const sig = signature(keys.secret, stamp, service, canonical)
  all.authorization = `AWS4-HMAC-SHA256 Credential=${keys.access}/${stamp.slice(0, 8)}/${REGION}/${service}/aws4_request, SignedHeaders=${names.join(";")}, Signature=${sig}`
  return all
}

// A link that works without a key for `seconds`.
export function presign(keys, { host, path, query = [], seconds, now }) {
  const stamp = stampOf(now)
  const all = [...query,
    ["X-Amz-Algorithm", "AWS4-HMAC-SHA256"],
    ["X-Amz-Credential", encode(`${keys.access}/${stamp.slice(0, 8)}/${REGION}/s3/aws4_request`)],
    ["X-Amz-Date", stamp], ["X-Amz-Expires", String(seconds)], ["X-Amz-SignedHeaders", "host"]]
  const canonical = ["GET", path, sorted(all), `host:${host}`, "", "host", "UNSIGNED-PAYLOAD"].join("\n")
  return `${path}?${sorted(all)}&X-Amz-Signature=${signature(keys.secret, stamp, "s3", canonical)}`
}
