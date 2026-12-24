// The list of buckets, and what belongs to one bucket as a whole.
import * as api from "./api.js"
import { button, check, confirm, dialog, field, h, head, later, note, row, table, tabs, tag, time } from "./ui.js"

const at = (page, bucket) => `#/${page}/${encodeURIComponent(bucket)}`

export function bucketsPage(c) {
  const open = h("input", { type: "text", placeholder: "Bucket name", "aria-label": "Bucket name", spellcheck: "false" })
  const list = later(async (signal) => {
    let all
    try { all = await api.buckets(signal) } catch (e) {
      if (e.code !== "AccessDenied") throw e
      // A key for one bucket often can't list them all.
      return h("form.card", { onsubmit: (x) => { x.preventDefault(); if (open.value.trim()) location.hash = at("b", open.value.trim()) } },
        h("p", null, "Your key isn't allowed to list all buckets. You can still open one by its name."), h("div.row", null, open, h("button.main", { type: "submit" }, "Open")))
    }
    return table(["Name", "Created", ""], all.map((b) => row(h("a", { href: at("b", b.name) }, b.name), time(b.created),
      h("td.end", null, button("Delete", () => drop(b.name, list.reload), { "aria-label": `Delete ${b.name}` })))), "There are no buckets yet. Create one to store your first object.")
  }, c.signal)
  return [head("Buckets", button("Create bucket", () => create(list.reload), { kind: "main" })), list]
}

async function create(done) {
  const name = h("input", { required: true, minlength: "3", maxlength: "63", pattern: "[a-z0-9][a-z0-9.\\-]*[a-z0-9]", spellcheck: "false", autocapitalize: "none", title: "Small letters, digits, dots and hyphens" })
  const versioned = h("input", { type: "checkbox" })
  const locks = h("input", { type: "checkbox", onchange: () => { if (locks.checked) versioned.checked = true; versioned.disabled = locks.checked } })
  const made = await dialog("Create a bucket", [
    field("Name", name, "3 to 63 small letters, digits, dots and hyphens"),
    check("Keep old versions", versioned, "Deleted and replaced objects can be brought back. They keep using space."),
    check("Allow locking objects", locks, "Needed for retention and legal holds. Can only be chosen now."),
  ], {
    yes: "Create bucket",
    act: async () => {
      await api.call("PUT", api.objectPath(name.value), { headers: locks.checked ? { "x-amz-bucket-object-lock-enabled": "true" } : {} })
      if (versioned.checked && !locks.checked) {
        try { await api.putSetting(name.value, "versioning", versioningXml("Enabled")) } catch (e) { throw new Error(`The bucket is there, but old versions aren't kept: ${e.message}`) }
      }
    },
  })
  if (made) note(`Created ${name.value}`)
  done()
}
const versioningXml = (status) => `<VersioningConfiguration><Status>${status}</Status></VersioningConfiguration>`

async function drop(name, done) {
  const typed = h("input", { required: true, spellcheck: "false", autocapitalize: "none" })
  const gone = await confirm(`Delete ${name}?`, [h("p", null, "Only an empty bucket can be deleted. Its settings go with it."), field("Type the bucket's name to confirm", typed)], "Delete bucket", async () => {
    if (typed.value !== name) throw new Error("That isn't the bucket's name.")
    try { await api.call("DELETE", api.objectPath(name)) } catch (e) {
      throw e.code === "BucketNotEmpty" ? new Error("The bucket isn't empty. Delete its objects first, old versions and unfinished uploads included.") : e
    }
  })
  if (gone) { note(`Deleted ${name}`); done() }
}

export function bucketPage(c, bucket, view, content) {
  return [h("nav.trail", { "aria-label": "Where you are" }, h("a", { href: "#/buckets" }, "Buckets")), head(bucket),
    tabs([["Objects", at("b", bucket), view === "objects"], ["Versions", at("v", bucket), view === "versions"], ["Unfinished uploads", at("p", bucket), view === "unfinished"], ["Settings", at("s", bucket), view === "settings"]]), content]
}

export function unfinishedPage(c, bucket) {
  const list = later(async (signal) => {
    const all = []
    let more = {}
    while (more) {
      const x = await api.xml("GET", api.objectPath(bucket), { signal, query: { uploads: "", "encoding-type": "url", ...more } })
      for (const u of api.all(x, "Upload")) all.push({ name: api.nameOfListed(api.leaf(u, "Key")), id: api.leaf(u, "UploadId"), begun: api.leaf(u, "Initiated") })
      more = api.leaf(x.documentElement, "IsTruncated") === "true" && all.length < 5000 ? { "key-marker": { enc: api.nameOfListed(api.leaf(x.documentElement, "NextKeyMarker")) }, "upload-id-marker": api.leaf(x.documentElement, "NextUploadIdMarker") } : null
    }
    const stop = (u) => api.call("DELETE", api.objectPath(bucket, u.name), { query: { uploadId: u.id } })
    return [h("p.hint", null, "Large files arrive in parts. Uploads that never ended keep using space until they are removed."),
      all.length > 1 && button(`Remove all ${all.length}`, () => confirm("Remove all unfinished uploads?", "Uploads that are still running will fail.", "Remove all", async () => { for (const u of all) await stop(u) }).then(list.reload)),
      table(["Object", "Begun", ""], all.map((u) => row(api.nameText(u.name), time(u.begun), h("td.end", null, button("Remove", () => stop(u).then(list.reload))))), "No uploads are unfinished.")]
  }, c.signal)
  return list
}

// ---- settings

const RULES = {
  lifecycle: ["Lifecycle rules", "Delete objects, old versions and unfinished uploads by age.", `<LifecycleConfiguration>
  <Rule>
    <ID>clean-up</ID>
    <Status>Enabled</Status>
    <Filter><Prefix>tmp/</Prefix></Filter>
    <Expiration><Days>30</Days></Expiration>
    <AbortIncompleteMultipartUpload><DaysAfterInitiation>7</DaysAfterInitiation></AbortIncompleteMultipartUpload>
  </Rule>
</LifecycleConfiguration>`],
  cors: ["Access from web pages (CORS)", "Which other sites may read or write this bucket from a browser.", `<CORSConfiguration>
  <CORSRule>
    <AllowedOrigin>https://app.example.com</AllowedOrigin>
    <AllowedMethod>GET</AllowedMethod>
    <AllowedHeader>*</AllowedHeader>
    <MaxAgeSeconds>3600</MaxAgeSeconds>
  </CORSRule>
</CORSConfiguration>`],
  encryption: ["Encryption", "Encrypt new objects, even if the client doesn't ask for it. The server needs a key file for this.", `<ServerSideEncryptionConfiguration>
  <Rule>
    <ApplyServerSideEncryptionByDefault><SSEAlgorithm>AES256</SSEAlgorithm></ApplyServerSideEncryptionByDefault>
  </Rule>
</ServerSideEncryptionConfiguration>`],
  "object-lock": ["Default retention", "How long new objects can't be deleted. Only for buckets that were created with locking.", `<ObjectLockConfiguration>
  <ObjectLockEnabled>Enabled</ObjectLockEnabled>
  <Rule>
    <DefaultRetention><Mode>GOVERNANCE</Mode><Days>30</Days></DefaultRetention>
  </Rule>
</ObjectLockConfiguration>`],
}

export function settingsPage(c, bucket) {
  return [versioning(c, bucket), access(c, bucket), tagsCard(c, bucket), Object.entries(RULES).map(([name, [title, about, sample]]) => ruleCard(c, bucket, name, title, about, sample))]
}
const card = (title, about, ...rest) => h("section.card", null, h("h2", null, title), h("p.hint", null, about), rest)

function versioning(c, bucket) {
  const box = later(async (signal) => {
    const x = await api.setting(bucket, "versioning", signal)
    const now = /<Status>Enabled</.test(x) ? "on" : /<Status>Suspended</.test(x) ? "paused" : "off"
    const set = (status) => api.putSetting(bucket, "versioning", versioningXml(status)).then(box.reload)
    return h("div.row", null, tag(now === "on" ? "On" : now === "paused" ? "Paused" : "Off", now === "on" ? "good" : ""),
      now === "on" ? button("Pause", () => confirm("Stop keeping old versions?", "Versions that exist already stay. From now on, replaced and deleted objects are gone.", "Pause", () => api.putSetting(bucket, "versioning", versioningXml("Suspended"))).then(box.reload)) : button("Turn on", () => set("Enabled")))
  }, c.signal)
  return card("Old versions", "While this is on, deleted and replaced objects can be brought back.", box)
}

const BLOCKS = ["BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets"]
function access(c, bucket) {
  const box = later(async (signal) => {
    const [policy, block] = await Promise.all([api.setting(bucket, "policy", signal), api.setting(bucket, "publicAccessBlock", signal)])
    const open = policy !== null && /<IsPublic>true</.test((await api.setting(bucket, "policyStatus", signal)) ?? "")
    const blocked = BLOCKS.slice(2).every((b) => new RegExp(`<${b}>true<`).test(block ?? ""))
    const setBlock = async (on) => {
      if (on) await api.putSetting(bucket, "publicAccessBlock", `<PublicAccessBlockConfiguration>${BLOCKS.map((b) => `<${b}>true</${b}>`).join("")}</PublicAccessBlockConfiguration>`)
      else await api.dropSetting(bucket, "publicAccessBlock")
      box.reload()
    }
    const sample = JSON.stringify({ Version: "2012-10-17", Statement: [{ Effect: "Allow", Principal: "*", Action: ["s3:GetObject"], Resource: [`arn:aws:s3:::${bucket}/public/*`] }] }, null, 2)
    return [h("div.row", null, tag(open && !blocked ? "Public" : "Not public", open && !blocked ? "bad" : "good"), blocked && tag("Public access blocked", "good")),
      h("div.row", null, button(policy === null ? "Add a policy" : "Edit policy", () => edit(`Policy of ${bucket}`, policy === null ? sample : pretty(policy), (x) => api.putSetting(bucket, "policy", x), policy === null).then(box.reload)),
        policy !== null && button("Remove policy", () => confirm("Remove the policy?", "Access that only this policy gives ends at once.", "Remove", () => api.dropSetting(bucket, "policy")).then(box.reload)),
        blocked ? button("Allow public policies", () => confirm("Allow public policies?", "A policy may then open this bucket to everyone.", "Allow", () => setBlock(false))) : button("Block public access", () => setBlock(true)))]
  }, c.signal)
  return card("Who may use it", "Users have their own policies. A bucket policy can let in others, or keep some out.", box)
}
export const pretty = (json) => { try { return JSON.stringify(JSON.parse(json), null, 2) } catch { return json } }

export function edit(title, text, act, isNew, hint) {
  const area = h("textarea.code", { rows: "16", spellcheck: "false", "aria-label": title })
  area.value = text
  return dialog(title, [isNew && h("p.hint", null, "This is an example. Change it before you save."), hint && h("p.hint", null, hint), area], { wide: true, act: async () => { await act(area.value.trim()); note("Saved") } })
}

function ruleCard(c, bucket, name, title, about, sample) {
  const box = later(async (signal) => {
    const now = await api.setting(bucket, name, signal)
    const set = now !== null && now.trim() !== ""
    return [set && h("pre", null, indent(now)), h("div.row", null, button(set ? "Edit" : "Set up", () => edit(title, set ? indent(now) : sample, (x) => api.putSetting(bucket, name, x), !set).then(box.reload)),
      set && name !== "object-lock" && button("Remove", () => confirm(`Remove: ${title}?`, "This takes effect at once.", "Remove", () => api.dropSetting(bucket, name)).then(box.reload)))]
  }, c.signal)
  return card(title, about, box)
}
function indent(xml) {
  const x = new DOMParser().parseFromString(xml, "application/xml")
  if (x.querySelector("parsererror")) return xml
  const line = (e, deep) => {
    const pad = "  ".repeat(deep)
    if (!e.children.length) return `${pad}<${e.localName}>${api.escape(e.textContent)}</${e.localName}>`
    return `${pad}<${e.localName}>\n${Array.from(e.children, (k) => line(k, deep + 1)).join("\n")}\n${pad}</${e.localName}>`
  }
  return line(x.documentElement, 0)
}

// ---- tags, of buckets and of objects

function tagsCard(c, bucket) {
  const box = later(async (signal) => {
    const now = readTags(await api.setting(bucket, "tagging", signal))
    return tagEditor(now, async (tags) => {
      if (tags.length) await api.putSetting(bucket, "tagging", tagsXml(tags))
      else await api.dropSetting(bucket, "tagging")
      box.reload()
    })
  }, c.signal)
  return card("Tags", "Names and values of your own, for example to sort costs.", box)
}
export const readTags = (xml) => (xml ? api.all(new DOMParser().parseFromString(xml, "application/xml"), "Tag").map((t) => [api.leaf(t, "Key"), api.leaf(t, "Value")]) : [])
export const tagsXml = (tags) => `<Tagging><TagSet>${tags.map(([k, v]) => `<Tag><Key>${api.escape(k)}</Key><Value>${api.escape(v)}</Value></Tag>`).join("")}</TagSet></Tagging>`

export function tagEditor(tags, save) {
  const rows = h("div.tags")
  const add = (k = "", v = "") => {
    const line = h("div.row", null, h("input", { type: "text", value: k, placeholder: "Name", "aria-label": "Tag name", maxlength: "128" }), h("input", { type: "text", value: v, placeholder: "Value", "aria-label": "Tag value", maxlength: "256" }), h("button.plain", { type: "button", "aria-label": "Remove tag", onclick: () => line.remove() }, "×"))
    rows.append(line)
  }
  tags.forEach(([k, v]) => add(k, v))
  return [rows, h("div.row", null, button("Add tag", () => add()), button("Save tags", async () => {
    await save(Array.from(rows.children, (l) => Array.from(l.querySelectorAll("input"), (i) => i.value)).filter(([k]) => k))
    note("Tags saved")
  }))]
}
