// The few things every page is made of. Text goes in as text nodes, never as HTML.

export function h(tag, props, ...kids) {
  const [name, ...classes] = tag.split(".")
  const e = document.createElement(name || "div")
  if (classes.length) e.className = classes.join(" ")
  for (const [k, v] of Object.entries(props ?? {})) {
    if (v === undefined || v === null || v === false) continue
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v)
    else if (k in e && k !== "list" && typeof v !== "string") e[k] = v
    else e.setAttribute(k, v === true ? "" : v)
  }
  put(e, kids)
  return e
}
function put(e, kids) {
  for (const k of kids.flat(Infinity)) if (k !== undefined && k !== null && k !== false && k !== "") e.append(k instanceof Node ? k : String(k))
}
export function fill(e, ...kids) { e.replaceChildren(); put(e, kids); return e }

const UNITS = ["bytes", "KiB", "MiB", "GiB", "TiB", "PiB", "EiB"]
export function size(n) {
  let u = 0
  while (n >= 1024 && u < UNITS.length - 1) { n /= 1024; u++ }
  if (u === 0) return n === 1 ? "1 byte" : `${n} bytes`
  return `${n < 10 ? n.toFixed(1) : Math.round(n)} ${UNITS[u]}`
}
export const count = (n, one, many = one + "s") => `${n.toLocaleString("en")} ${n === 1 ? one : many}`
export function when(t) {
  const d = new Date(t)
  return isNaN(d) ? "" : d.toLocaleString("en-GB", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" })
}
export const time = (t) => h("time", { datetime: new Date(t).toISOString?.() ?? "", title: new Date(t).toString() }, when(t))
export function span(seconds) {
  if (seconds < 90) return count(Math.round(seconds), "second")
  if (seconds < 5400) return count(Math.round(seconds / 60), "minute")
  if (seconds < 172800) return count(Math.round(seconds / 3600), "hour")
  return count(Math.round(seconds / 86400), "day")
}

export function note(message, bad = false) {
  const e = h(bad ? "div.note.bad" : "div.note", { role: bad ? "alert" : undefined }, h("span", null, message), h("button.plain", { type: "button", "aria-label": "Dismiss", onclick: () => e.remove() }, "×"))
  const notes = document.getElementById("notes")
  notes.append(e)
  // Shown again each time, which puts it above a dialog that opened meanwhile.
  if (notes.matches(":popover-open")) notes.hidePopover()
  notes.showPopover()
  setTimeout(() => e.remove(), bad ? 12000 : 5000)
}
export const problem = (e) => { if (e.name !== "AbortError") note(e.message, true) }

// A button that can't be pressed twice, and says what went wrong.
export function button(label, act, { kind = "", ...props } = {}) {
  const b = h("button" + (kind ? "." + kind : ""), { type: "button", ...props }, label)
  b.addEventListener("click", async () => {
    b.disabled = true
    try { await act() } catch (e) { problem(e) } finally { b.disabled = false }
  })
  return b
}

export async function copy(value, e) {
  try { await navigator.clipboard.writeText(value); note("Copied") } catch {
    // Without HTTPS there is no clipboard, so the text is selected for the keyboard.
    e.focus()
    e.select()
    note("Press Ctrl+C to copy")
  }
}
export function secret(label, value) {
  const box = h("input.code", { readonly: true, value, "aria-label": label, spellcheck: "false" })
  return h("div.field", null, h("span.label", null, label), h("div.row", null, box, button("Copy", () => copy(value, box))))
}

export function field(label, input, hint) {
  return h("label.field", null, h("span.label", null, label), input, hint && h("span.hint", null, hint))
}
export const check = (label, input, hint) => h("label.check", null, input, h("span", null, label, hint && h("span.hint", null, hint)))
export const pick = (options, value, props) => h("select", props, options.map(([v, label]) => h("option", { value: v, selected: v === value }, label)))

// A dialog that ends with the answer of `act`, or null if it was closed. `act` may refuse by throwing.
export function dialog(title, body, { yes = "Save", act, kind = "main", no = "Cancel", wide = false } = {}) {
  return new Promise((done) => {
    const wrong = h("p.wrong", { role: "alert", hidden: true })
    const go = yes && h("button." + kind, { type: "submit" }, yes)
    let result = null
    const form = h("form", { method: "dialog", novalidate: false }, h("h2", { id: "dialog-title" }, title), h("div.body", null, body), wrong, h("div.row.end", null, h("button", { type: "button", onclick: () => d.close() }, no), go))
    const d = h(wide ? "dialog.wide" : "dialog", { "aria-labelledby": "dialog-title" }, form)
    form.addEventListener("submit", async (e) => {
      e.preventDefault()
      if (!go || go.disabled) return
      go.disabled = true
      wrong.hidden = true
      try { result = (await act?.()) ?? true; d.close() } catch (x) {
        wrong.textContent = x.message
        wrong.hidden = false
      } finally { go.disabled = false }
    })
    d.addEventListener("close", () => { d.remove(); done(result) })
    document.body.append(d)
    d.showModal()
  })
}
export const confirm = (title, body, yes, act, kind = "danger") => dialog(title, body, { yes, act, kind })

export function table(heads, rows, empty) {
  if (!rows.length && empty) return h("p.empty", null, empty)
  return h("div.scroll", null, h("table", null, h("thead", null, h("tr", null, heads.map((x) => (x instanceof Node ? h("th", null, x) : h("th" + (x.startsWith(">") ? ".num" : ""), { scope: "col" }, x.replace(/^>/, "")))))), h("tbody", null, rows)))
}
export const row = (...cells) => h("tr", null, cells.filter((c) => c !== false).map((c) => (c instanceof HTMLTableCellElement ? c : h("td", null, c))))
export const num = (...x) => h("td.num", null, x)

export function meter(part, whole, label) {
  const share = whole > 0 ? Math.min(1, part / whole) : 0
  const bar = h("span", null)
  bar.style.width = `${share * 100}%`
  return h("div.meter" + (share >= 0.75 ? ".high" : ""), { role: "progressbar", "aria-valuemin": "0", "aria-valuemax": "100", "aria-valuenow": String(Math.round(share * 100)), "aria-label": label }, bar)
}
export const tag = (label, kind = "") => h("span.tag" + (kind ? "." + kind : ""), null, label)
export const head = (title, ...actions) => h("header.head", null, h("h1", null, title), h("div.row", null, actions))
export const tabs = (items) => h("nav.tabs", { "aria-label": "Views" }, items.map(([label, href, on]) => h("a", { href, "aria-current": on ? "page" : undefined }, label)))
export const waiting = () => h("p.empty", { "aria-busy": "true" }, "Loading…")
export const failure = (e, again) => h("div.card.failed", { role: "alert" }, h("p", null, e.message), again && button("Try again", again))

// Runs `load` and shows what it returns in place of a waiting line.
export function later(load, signal) {
  const box = h("div")
  const run = async () => {
    if (!box.hasChildNodes()) fill(box, waiting())
    try { const e = await load(signal); if (!signal.aborted) fill(box, e) } catch (e) {
      if (!signal.aborted && e.name !== "AbortError") fill(box, failure(e, run))
    }
  }
  box.reload = run
  run()
  return box
}
