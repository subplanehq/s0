// The objects of a bucket: looking around, uploading, and everything about one object.
import * as api from "./api.js"
import { crc32 } from "./sign.js"
import { button, confirm, count, dialog, field, fill, h, later, note, num, pick, problem, row, secret, size, span, table, tag, time } from "./ui.js"
import { readTags, tagEditor, tagsXml } from "./buckets.js"

export function objectsPage(c, bucket, prefix, old) {
  const here = (p) => `#/${old ? "v" : "b"}/${encodeURIComponent(bucket)}/${p}`
  const steps = prefix.split("/")
  const last = steps.pop()
  const trail = h("nav.trail", { "aria-label": "Folder" }, h("a", { href: here("") }, "All objects"), steps.map((s, i) => [h("span", null, "/"), h("a", { href: here(steps.slice(0, i + 1).join("/") + "/") }, api.nameText(s) || "(no name)")]))
  const folder = steps.length ? steps.join("/") + "/" : ""

  const find = h("input", { type: "search", placeholder: "Name begins with…", "aria-label": "Name begins with", value: api.nameText(last), spellcheck: "false" })
  const search = h("form.row", { onsubmit: (e) => { e.preventDefault(); location.hash = here(folder + api.nameOf(find.value)) } }, find, h("button", { type: "submit" }, "Find"))

  const chosen = new Map()
  const bar = h("div.row")
  const body = h("tbody")
  const more = h("div.row")
  const empty = h("p.empty", { hidden: true }, prefix ? "Nothing here begins with this name." : old ? "This bucket has no versions." : "This bucket is empty. Drop files here to upload them.")
  const every = h("input", { type: "checkbox", "aria-label": "Choose all shown", onchange: () => { body.querySelectorAll("input[type=checkbox]").forEach((b) => { if (b.checked !== every.checked) b.click() }) } })
  const showBar = () => fill(bar, chosen.size > 0 && [button(`Delete ${count(chosen.size, "item")}`, () => dropMany(c, bucket, [...chosen.values()], old, reload), { kind: "danger" })])

  const choose = (id, item, label) => h("input", { type: "checkbox", "aria-label": `Choose ${label}`, onchange: (e) => { if (e.target.checked) chosen.set(id, item); else chosen.delete(id); showBar() } })
  const lines = (page) => [
    ...page.folders.map((p) => {
      const label = api.nameText(p.slice(folder.length))
      return row(choose("/" + p, { folder: p }, label), h("a.folder", { href: here(p) }, label), old && "", num("–"), "")
    }),
    ...page.objects.map((o) => {
      const label = api.nameText(o.name.slice(folder.length)) || "(this folder)"
      return row(choose(o.name + "\n" + (o.version ?? ""), o, label), h("button.link", { type: "button", onclick: () => about(c, bucket, o, reload) }, label),
        old && [o.latest && tag("Current", "good"), o.deleted && tag("Deleted here", "bad"), h("span.code", null, o.version === "null" ? "no version" : o.version)], num(o.deleted ? "–" : size(o.size)), time(o.modified))
    }),
  ]
  async function load(token) {
    const page = old ? await api.versions(bucket, { prefix, from: token }, c.signal) : await api.list(bucket, { prefix, token }, c.signal)
    if (c.signal.aborted) return
    body.append(...lines(page))
    empty.hidden = body.children.length > 0
    fill(more, page.next && button("Show more", () => load(page.next)))
  }
  async function reload() {
    chosen.clear()
    showBar()
    every.checked = false
    body.replaceChildren()
    await load()
  }
  const box = later(async () => {
    body.replaceChildren()
    await load()
    return [h("div.scroll", null, h("table", null, h("thead", null, h("tr", null, h("th.pick", null, every), h("th", null, "Name"), old && h("th", null, "Version"), h("th.num", null, "Size"), h("th", null, "Changed"))), body)), empty, more]
  }, c.signal)

  const files = h("input", { type: "file", multiple: true, hidden: true, onchange: () => { uploadAll(bucket, folder, [...files.files].map((f) => [f.name, f]), done); files.value = "" } })
  const whole = h("input", { type: "file", webkitdirectory: true, hidden: true, onchange: () => { uploadAll(bucket, folder, [...whole.files].map((f) => [f.webkitRelativePath || f.name, f]), done); whole.value = "" } })
  const done = () => { if (!c.signal.aborted) reload().catch(problem) }
  const area = h("div.drop", null, trail, h("div.row.tools", null, search, bar, h("span.gap"), !old && [button("Upload files", () => files.click(), { kind: "main" }), button("Upload folder", () => whole.click())]), files, whole, box)
  if (!old) {
    area.addEventListener("dragover", (e) => { if (e.dataTransfer.types.includes("Files")) { e.preventDefault(); area.classList.add("over") } })
    area.addEventListener("dragleave", (e) => { if (!area.contains(e.relatedTarget)) area.classList.remove("over") })
    area.addEventListener("drop", async (e) => {
      e.preventDefault()
      area.classList.remove("over")
      // Entries are gone after the first wait, so all are taken at once.
      const entries = [...e.dataTransfer.items].map((i) => i.webkitGetAsEntry?.()).filter(Boolean)
      try { uploadAll(bucket, folder, (await Promise.all(entries.map(walk))).flat(), done) } catch (x) { problem(x) }
    })
  }
  return area
}

async function walk(entry) {
  if (entry.isFile) return [[entry.fullPath.slice(1), await new Promise((ok, no) => entry.file(ok, no))]]
  const reader = entry.createReader()
  const out = []
  // One call gives at most 100 entries.
  for (;;) {
    const some = await new Promise((ok, no) => reader.readEntries(ok, no))
    if (!some.length) return out
    for (const e of some) out.push(...(await walk(e)))
  }
}

// ---- deleting

async function dropMany(c, bucket, items, old, done) {
  const objects = items.filter((i) => !i.folder)
  for (const f of items.filter((i) => i.folder)) {
    let token
    do {
      const page = old ? await api.versions(bucket, { prefix: f.folder, delimiter: "", from: token, max: 1000 }, c.signal) : await api.list(bucket, { prefix: f.folder, delimiter: "", token, max: 1000 }, c.signal)
      objects.push(...page.objects)
      token = page.next
      if (objects.length > 100000) throw new Error("That is more than 100,000 objects. Use a lifecycle rule or the command line for so many.")
    } while (token)
  }
  const kept = !old && /<Status>Enabled</.test((await api.setting(bucket, "versioning").catch(() => "")) ?? "")
  const total = objects.reduce((n, o) => n + (o.size || 0), 0)
  const bar = h("p.hint", { role: "status" })
  let ended = 0
  let failed = []
  await confirm(`Delete ${count(objects.length, old ? "version" : "object")}?`, [
    h("p", null, `${size(total)} in all. `, old ? "Versions can't be brought back." : kept ? "Their versions stay, so you can bring them back." : "They can't be brought back."),
    h("ul.names", null, objects.slice(0, 5).map((o) => h("li", null, api.nameText(o.name))), objects.length > 5 && h("li", null, `and ${count(objects.length - 5, "other")}`)), bar,
  ], old || !kept ? "Delete for good" : "Delete", async () => {
    failed = await api.removeAll(bucket, objects, () => { bar.textContent = `${++ended} of ${objects.length}` })
  })
  if (failed.length) note(`${count(failed.length, "item")} couldn't be deleted. ${api.nameText(failed[0][0].name)}: ${failed[0][1].message}`, true)
  else if (ended) note(`Deleted ${count(ended, old ? "version" : "object")}`)
  if (ended) await done()
}

// ---- one object

const PREVIEW = 2 * 1024 * 1024
function about(c, bucket, o, done) {
  const path = api.objectPath(bucket, o.name)
  const query = { versionId: o.version }
  const stop = new AbortController()
  const name = api.nameText(o.name)
  const file = name.split("/").pop() || "object"
  // As a download only: shown in a tab, an HTML file would run with this address.
  const saved = { "response-content-disposition": `attachment; filename*=UTF-8''${encodeURIComponent(file).replace(/['()*]/g, (x) => "%" + x.charCodeAt(0).toString(16).toUpperCase())}` }
  const close = () => d.close()

  const facts = o.deleted ? h("p", null, "This marker hides the older versions. Remove it to bring the object back.") : later(async (signal) => {
    const x = (await api.call("HEAD", path, { query, signal, headers: { "x-amz-checksum-mode": "ENABLED" } })).headers
    const own = [...x].filter(([k]) => k.startsWith("x-amz-meta-"))
    const sums = [...x].filter(([k]) => /^x-amz-checksum-(?!type)/.test(k))
    const lines = [["Size", size(Number(x.get("content-length") ?? o.size))], ["Changed", time(x.get("last-modified"))], ["Type", x.get("content-type")], ["ETag", x.get("etag")?.replace(/"/g, "")],
      ["Version", x.get("x-amz-version-id")], ["Encrypted", x.get("x-amz-server-side-encryption")], ["Expires", x.get("x-amz-expiration")],
      ["Locked until", x.get("x-amz-object-lock-retain-until-date") && [time(x.get("x-amz-object-lock-retain-until-date")), ` (${x.get("x-amz-object-lock-mode").toLowerCase()})`]], ["Legal hold", x.get("x-amz-object-lock-legal-hold") === "ON" && "On"],
      ...sums.map(([k, v]) => [k.slice(15).toUpperCase(), v]), ...own.map(([k, v]) => [k.slice(11), v])]
    return h("dl", null, lines.filter(([, v]) => v).map(([k, v]) => [h("dt", null, k), h("dd", null, v)]))
  }, stop.signal)

  const view = h("div.view")
  const kind = /\.(png|jpe?g|gif|webp|avif|svg|ico)$/i.exec(name) ? "picture" : /\.(txt|md|json|jsonl|csv|tsv|xml|ya?ml|toml|log|html?|css|js|ts|py|sh|sql|ini|conf|blood)$/i.exec(name) ? "text" : ""
  const preview = async () => {
    const whole = o.size <= PREVIEW
    if (kind === "picture" && o.size > 8 * PREVIEW) throw new Error("The picture is too large to show here. Download it instead.")
    const r = await api.call("GET", path, { query, signal: stop.signal, headers: kind === "text" && !whole ? { range: `bytes=0-${PREVIEW - 1}` } : {} })
    if (kind === "text") return fill(view, h("pre", null, await r.text()), !whole && h("p.hint", null, `Only the first ${size(PREVIEW)} are shown.`))
    const data = new Blob([await r.arrayBuffer()], { type: /\.svg$/i.test(name) ? "image/svg+xml" : (r.headers.get("content-type") ?? "") })
    const url = URL.createObjectURL(data)
    stop.signal.addEventListener("abort", () => URL.revokeObjectURL(url))
    fill(view, h("img", { src: url, alt: file, onerror: () => fill(view, h("p.hint", null, "This isn't a picture that browsers can show.")) }))
  }
  const tagBox = !o.deleted && h("details", null, h("summary", null, "Tags"))
  tagBox && tagBox.addEventListener("toggle", () => {
    if (tagBox.open && tagBox.children.length === 1) tagBox.append(later(async (signal) => tagEditor(readTags(await (await api.call("GET", path, { signal, query: { tagging: "", ...query } })).text()), async (tags) => {
      const xml = tagsXml(tags)
      await api.call("PUT", path, { query: { tagging: "", ...query }, body: xml, headers: { "content-type": "application/xml" } })
    }), stop.signal))
  }, { once: false })

  const makeCurrent = async () => {
    await api.call("PUT", path, { headers: { "x-amz-copy-source": `${path}?versionId=${encodeURIComponent(o.version)}` } })
    note(`${file} is current again`)
    close()
    await done()
  }
  const d = h("dialog.side", { "aria-labelledby": "object-title" }, h("header.head", null, h("h2", { id: "object-title" }, file), h("button.plain", { type: "button", "aria-label": "Close", onclick: close }, "×")),
    h("p.hint.code", null, `${bucket}/${name}`),
    h("div.row", null, !o.deleted && [
      button("Download", () => h("a", { href: api.link(bucket, o.name, 300, { ...query, ...saved }), rel: "noopener noreferrer", download: file }).click(), { kind: "main" }),
      button("Share", () => share(bucket, o, { ...query, ...saved })),
      kind && button("Preview", preview)],
    o.version && !o.latest && !o.deleted && button("Make current", makeCurrent),
    button(o.deleted ? "Remove marker" : "Delete", async () => {
      close()
      if (!o.deleted) return dropMany(c, bucket, [o], Boolean(o.version), done)
      await api.call("DELETE", path, { query })
      note(o.latest ? `${file} is back` : "Marker removed")
      await done()
    }, { kind: o.deleted ? "main" : "danger" })), facts, view, tagBox)
  d.addEventListener("close", () => { stop.abort(); d.remove() })
  document.body.append(d)
  d.showModal()
}

const TIMES = [["900", "15 minutes"], ["3600", "1 hour"], ["86400", "1 day"], ["604800", "7 days"]]
async function share(bucket, o, query) {
  const life = pick(TIMES, "3600", { onchange: () => make() })
  const out = h("div")
  const make = () => fill(out, secret("Link", api.link(bucket, o.name, Number(life.value), query)), h("p.hint", null, `Everyone with this link can download the object for ${span(Number(life.value))}. It ends sooner if you delete the key you are signed in with.`))
  make()
  await dialog("Share a download link", [field("Works for", life), out], { yes: "", no: "Close" })
}

// ---- uploading

const PART = 16 * 1024 * 1024
const queue = []
let running = 0
let panel = null
export const busyUploads = () => queue.length > 0 || running > 0

function uploadAll(bucket, folder, files, done) {
  if (!files.length) return
  if (!panel) {
    panel = h("section.uploads", { "aria-label": "Uploads" }, h("header.head", null, h("h2", null, "Uploads"), h("button.plain", { type: "button", "aria-label": "Close", onclick: () => { if (busyUploads()) return note("Files are still uploading"); panel.remove(); panel = null } }, "×")), h("ul"))
    document.body.append(panel)
  }
  for (const [path, file] of files) {
    const u = { bucket, name: folder + api.nameOf(path.normalize("NFC")), file, stop: new AbortController(), replace: false, done, state: h("span.hint", null, "Waiting"), bar: h("progress", { max: 1, value: 0, "aria-label": path }), act: h("span") }
    fill(u.act, button("Stop", () => { u.stop.abort(); const i = queue.indexOf(u); if (i >= 0) { queue.splice(i, 1); u.state.textContent = "Stopped"; fill(u.act) } }))
    u.line = h("li", null, h("div.row", null, h("span.grow", { title: path }, path), u.act), u.bar, u.state)
    panel.querySelector("ul").append(u.line)
    queue.push(u)
  }
  next()
}

function next() {
  while (running < 3 && queue.length) {
    const u = queue.shift()
    running++
    send(u).then(() => { u.state.textContent = size(u.file.size); u.bar.value = 1; u.line.classList.add("done"); fill(u.act) }, (e) => {
      const again = (label, replace) => fill(u.act, button(label, () => { u.replace ||= replace; u.stop = new AbortController(); fill(u.act); u.state.textContent = "Waiting"; queue.push(u); next() }))
      if (e.name === "AbortError") { u.state.textContent = "Stopped"; again("Start again", false) }
      else if (e.code === "PreconditionFailed" || e.code === "Exists") { u.state.textContent = "There is an object with this name already."; again("Replace it", true) }
      else { u.state.textContent = e.message; u.state.classList.add("wrong"); again("Try again", false) }
    }).finally(() => {
      running--
      next()
      if (!busyUploads()) u.done()
    })
  }
}

// fetch can't tell how much was sent, so bodies go by XMLHttpRequest.
function push(method, path, options, data, signal, sent) {
  return new Promise((ok, no) => {
    const r = api.prepare(method, path, { ...options, body: undefined, headers: { ...options.headers, "x-amz-content-sha256": "UNSIGNED-PAYLOAD" } })
    const x = new XMLHttpRequest()
    x.open(method, r.url)
    for (const [k, v] of Object.entries(r.headers)) x.setRequestHeader(k, v)
    x.upload.onprogress = (e) => sent(e.loaded)
    const stop = () => x.abort()
    signal.addEventListener("abort", stop)
    x.onloadend = () => {
      signal.removeEventListener("abort", stop)
      if (signal.aborted) return no(new DOMException("Stopped", "AbortError"))
      if (x.status >= 200 && x.status < 300) return ok(x)
      no(x.status ? api.refusal(x.status, x.responseText) : new api.Refused(0, "Unreachable", "The connection broke."))
    }
    x.send(data)
  })
}

async function patiently(signal, work) {
  for (let turn = 0; ; turn++) {
    try { return await work() } catch (e) {
      if (signal.aborted || turn === 4 || !(e.status === 0 || e.status >= 500) || e.code === "BrowserLimit") throw e
      await new Promise((ok) => setTimeout(ok, 500 * 2 ** turn))
    }
  }
}

async function send(u) {
  const { file, bucket, stop: { signal } } = u
  const path = api.objectPath(bucket, u.name)
  const type = file.type || "application/octet-stream"
  const only = u.replace ? {} : { "if-none-match": "*" }
  const show = (n) => { u.bar.value = file.size ? n / file.size : 1; u.state.textContent = `${size(n)} of ${size(file.size)}` }
  const read = async (from, to) => {
    try { return new Uint8Array(await file.slice(from, to).arrayBuffer()) } catch { throw new Error("The file can't be read. Was it changed or moved?") }
  }
  show(0)
  if (file.size <= PART) {
    const data = await read(0, file.size)
    if (data.length !== file.size) throw new Error("The file changed while it was read.")
    let retried = false
    await patiently(signal, async () => {
      try { await push("PUT", path, { headers: { "content-type": type, "x-amz-checksum-crc32": crc32(data), ...only } }, data, signal, show) } catch (e) {
        // The first try may have arrived although its answer didn't. Then the object is ours.
        if (retried && e.code === "PreconditionFailed" && (await sameObject(path, data, signal))) return
        retried = true
        throw e
      }
    })
    return
  }
  if (!u.replace) {
    const there = await api.call("HEAD", path, { signal }).then(() => true, (e) => { if (e.name === "AbortError") throw e; return false })
    if (there) throw new api.Refused(412, "Exists", "")
  }
  const part = Math.max(PART, Math.ceil(file.size / 10000 / 1048576) * 1048576)
  const parts = new Array(Math.ceil(file.size / part))
  const made = await api.xml("POST", path, { signal, query: { uploads: "" }, headers: { "content-type": type, "x-amz-checksum-algorithm": "CRC32" } })
  const id = api.leaf(made.documentElement, "UploadId")
  try {
    const gone = new Array(parts.length).fill(0)
    let at = 0
    const worker = async () => {
      while (at < parts.length) {
        const i = at++
        const data = await read(i * part, Math.min(file.size, (i + 1) * part))
        if (data.length !== Math.min(part, file.size - i * part)) throw new Error("The file changed while it was read.")
        const sum = crc32(data)
        const x = await patiently(signal, () => push("PUT", path, { query: { partNumber: i + 1, uploadId: id }, headers: { "x-amz-checksum-crc32": sum } }, data, signal, (n) => { gone[i] = n; show(gone.reduce((a, b) => a + b, 0)) }))
        parts[i] = `<Part><PartNumber>${i + 1}</PartNumber><ETag>${api.escape(x.getResponseHeader("etag") ?? "")}</ETag><ChecksumCRC32>${sum}</ChecksumCRC32></Part>`
      }
    }
    await Promise.all([worker(), worker(), worker()])
    u.state.textContent = "Finishing"
    // This one can answer 200 and still carry an error.
    const end = await patiently(signal, () => api.xml("POST", path, { signal, query: { uploadId: id }, body: `<CompleteMultipartUpload>${parts.join("")}</CompleteMultipartUpload>`, headers: { "content-type": "application/xml", ...only } }))
    if (end.documentElement.localName === "Error") throw new api.Refused(500, api.leaf(end.documentElement, "Code"), api.leaf(end.documentElement, "Message"))
  } catch (e) {
    u.stop.abort()
    api.call("DELETE", path, { query: { uploadId: id } }).catch(() => {})
    throw e
  }
}

async function sameObject(path, data, signal) {
  const x = (await api.call("HEAD", path, { signal, headers: { "x-amz-checksum-mode": "ENABLED" } })).headers
  return x.get("x-amz-checksum-crc32") === crc32(data) && Number(x.get("content-length")) === data.length
}
