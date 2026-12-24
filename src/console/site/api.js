// Calls to s0: the S3 API, the user API and the admin commands. Every request is signed here.
import { bytes, encode, hex, presign, sha256, sign, sorted } from "./sign.js"

export class Refused extends Error {
  constructor(status, code, message) {
    super(message || code || `The server answered ${status}`)
    this.status = status
    this.code = code
  }
}

// Keys live in this variable only. Browsers share every kind of storage between pages of one address, and stored
// objects are served from the same address, so an HTML file in a bucket could read them there.
let keys = null
let skew = 0
export const signedIn = () => keys !== null
export const signIn = (access, secret) => { keys = { access, secret } }
export const signOut = () => { keys = null }
export const accessKey = () => keys?.access ?? ""
export const now = () => Date.now() + skew

// Object names are bytes, not text. The console keeps them percent-encoded, with plain slashes, and decodes them only to show.
export const nameBytes = (enc) => {
  const out = []
  for (let i = 0; i < enc.length; i++) {
    if (enc[i] === "%") { out.push(parseInt(enc.slice(i + 1, i + 3), 16)); i += 2 } else out.push(...bytes(enc[i]))
  }
  return new Uint8Array(out)
}
export const nameText = (enc) => new TextDecoder().decode(nameBytes(enc))
export const nameOf = (text) => encode(text, "/")
// Listings come with encoding-type=url, where a space is a plus.
export const nameOfListed = (s) => encode(nameBytes(s.replace(/\+/g, "%20")), "/")
// Browsers resolve `.` and `..` in addresses, whatever the encoding, so such names can't be asked for.
export const reachable = (enc) => !enc.split("/").some((p) => p === "." || p === "..")

export const objectPath = (bucket, enc = "") => `/${encode(bucket)}${enc ? "/" + enc : ""}`

function checkPath(path) {
  if (!reachable(path)) throw new Refused(0, "BrowserLimit", "Browsers can't ask for names with “.” or “..” between slashes. Use the command line for this object.")
}

// `query` is an object of plain values, or of { enc } for ones that are encoded already.
const pairs = (query) => Object.entries(query).filter(([, v]) => v !== undefined && v !== null).map(([k, v]) => [encode(k), typeof v === "object" ? v.enc.replace(/\//g, "%2F") : encode(String(v))])

export function prepare(method, path, { query = {}, headers = {}, body, service } = {}) {
  checkPath(path)
  if (!keys) throw new Refused(403, "SignedOut", "Sign in first.")
  const q = pairs(query)
  const hash = body === undefined ? hex(sha256("")) : body instanceof Uint8Array || typeof body === "string" ? hex(sha256(body)) : "UNSIGNED-PAYLOAD"
  const all = sign(keys, { method, host: location.host, path, query: q, headers, hash: headers["x-amz-content-sha256"] ?? hash, service, now: now() })
  return { url: path + (q.length ? "?" + sorted(q) : ""), headers: all }
}

export const link = (bucket, enc, seconds, query) => {
  const path = objectPath(bucket, enc)
  checkPath(path)
  return location.origin + presign(keys, { host: location.host, path, query: pairs(query), seconds, now: now() })
}

export function refusal(status, body) {
  let code = ""
  let message = ""
  if (body.startsWith("{")) {
    try { message = JSON.parse(body).error ?? "" } catch { /* not JSON after all */ }
  } else if (body) {
    const x = new DOMParser().parseFromString(body, "application/xml")
    code = x.querySelector("Code")?.textContent ?? ""
    message = x.querySelector("Message")?.textContent ?? ""
  }
  if (code === "AccessDenied" && (!message || message === "Access Denied")) message = "Your key isn't allowed to do this."
  if (status === 503 && !message) message = "The cluster is busy or has no leader right now. Try again in a moment."
  return new Refused(status, code, message)
}

export async function call(method, path, options = {}) {
  for (let again = false; ; again = true) {
    const r = prepare(method, path, options)
    let answer
    try {
      answer = await fetch(r.url, { method, headers: r.headers, body: options.body, signal: options.signal, cache: "no-store", credentials: "omit", redirect: "error", referrerPolicy: "no-referrer" })
    } catch (e) {
      if (e.name === "AbortError") throw e
      throw new Refused(0, "Unreachable", "The server didn't answer. Check that it is running.")
    }
    if (answer.ok) return answer
    const bad = refusal(answer.status, method === "HEAD" ? "" : await answer.text())
    // This computer's clock is wrong. The server's own is what counts.
    const date = Date.parse(answer.headers.get("date") ?? "")
    if (!again && bad.code === "RequestTimeTooSkewed" && date) { skew = date - Date.now(); continue }
    if (method === "HEAD" && !bad.code) bad.message = answer.status === 404 ? "It isn't there any more." : answer.status === 403 ? "Your key isn't allowed to do this." : bad.message
    throw bad
  }
}

export async function xml(method, path, options) {
  const x = new DOMParser().parseFromString(await (await call(method, path, options)).text(), "application/xml")
  if (x.querySelector("parsererror")) throw new Refused(0, "BadAnswer", "The server's answer can't be read.")
  return x
}
export const leaf = (node, name) => {
  for (const k of node?.children ?? []) if (k.localName === name) return k.textContent
  return ""
}
export const all = (node, name) => Array.from(node.getElementsByTagNameNS("*", name))
export const escape = (s) => String(s).replace(/[<>&"\r]/g, (c) => `&#${c.charCodeAt(0)};`)

// ---- users

async function form(service, version, action, args, signal) {
  const body = new URLSearchParams({ Action: action, Version: version, ...args }).toString()
  return xml("POST", "/", { service, body, signal, headers: { "content-type": "application/x-www-form-urlencoded" } })
}
export const iam = (action, args = {}, signal) => form("iam", "2010-05-08", action, args, signal)
export const sts = (action, args = {}, signal) => form("sts", "2011-06-15", action, args, signal)

// ---- commands

export async function admin(name, args = {}, signal) {
  const answer = await call("POST", `/s0/admin/v1/${name}`, { body: JSON.stringify(args), signal, headers: { "content-type": "application/json" } })
  return answer.json()
}

// ---- buckets and objects

export async function buckets(signal) {
  const out = []
  let token
  do {
    const x = await xml("GET", "/", { signal, query: { "max-buckets": 1000, "continuation-token": token } })
    for (const b of all(x, "Bucket")) out.push({ name: leaf(b, "Name"), created: leaf(b, "CreationDate") })
    token = leaf(x.documentElement, "ContinuationToken") || undefined
  } while (token)
  return out
}

export async function list(bucket, { prefix = "", token, delimiter = "/", max = 200 }, signal) {
  const x = await xml("GET", objectPath(bucket), { signal, query: { "list-type": 2, "encoding-type": "url", prefix: { enc: prefix }, delimiter: delimiter || undefined, "max-keys": max, "continuation-token": token } })
  return {
    folders: all(x, "CommonPrefixes").map((p) => nameOfListed(leaf(p, "Prefix"))),
    objects: all(x, "Contents").map((o) => ({ name: nameOfListed(leaf(o, "Key")), size: Number(leaf(o, "Size")), modified: leaf(o, "LastModified") })),
    next: leaf(x.documentElement, "IsTruncated") === "true" ? leaf(x.documentElement, "NextContinuationToken") : "",
  }
}

export async function versions(bucket, { prefix = "", from, delimiter = "/", max = 200 }, signal) {
  const x = await xml("GET", objectPath(bucket), { signal, query: { versions: "", "encoding-type": "url", prefix: { enc: prefix }, delimiter: delimiter || undefined, "max-keys": max, "key-marker": from?.key === undefined ? undefined : { enc: from.key }, "version-id-marker": from?.id || undefined } })
  const top = x.documentElement
  return {
    folders: all(x, "CommonPrefixes").map((p) => nameOfListed(leaf(p, "Prefix"))),
    objects: Array.from(top.children).filter((o) => o.localName === "Version" || o.localName === "DeleteMarker").map((o) => ({
      name: nameOfListed(leaf(o, "Key")), size: Number(leaf(o, "Size") || 0), modified: leaf(o, "LastModified"), version: leaf(o, "VersionId"), latest: leaf(o, "IsLatest") === "true", deleted: o.localName === "DeleteMarker",
    })),
    next: leaf(top, "IsTruncated") === "true" ? { key: nameOfListed(leaf(top, "NextKeyMarker")), id: leaf(top, "NextVersionIdMarker") } : null,
  }
}

// Deletes one by one, a few at a time. Unlike a bulk request in XML this works for every name a browser can ask for.
export async function removeAll(bucket, items, onDone, signal) {
  const failed = []
  let at = 0
  const worker = async () => {
    while (at < items.length) {
      const o = items[at++]
      try { await call("DELETE", objectPath(bucket, o.name), { signal, query: { versionId: o.version } }) } catch (e) {
        if (e.name === "AbortError") throw e
        failed.push([o, e])
      }
      onDone?.()
    }
  }
  await Promise.all(Array.from({ length: 6 }, worker))
  return failed
}

// A bucket setting as text, or null if there is none.
export async function setting(bucket, name, signal) {
  try { return await (await call("GET", objectPath(bucket), { signal, query: { [name]: "" } })).text() } catch (e) {
    if (e.status === 404 && e.code !== "NoSuchBucket") return null
    throw e
  }
}
export const putSetting = (bucket, name, body) => call("PUT", objectPath(bucket), { query: { [name]: "" }, body, headers: { "content-type": name === "policy" ? "application/json" : "application/xml", "x-amz-checksum-sha256": btoa(String.fromCharCode(...sha256(body))) } })
export const dropSetting = (bucket, name) => call("DELETE", objectPath(bucket), { query: { [name]: "" } })
