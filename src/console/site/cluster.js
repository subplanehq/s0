// Health, machines, disks, jobs and settings of the cluster, over the admin commands of docs/build-plan.md.
import * as api from "./api.js"
import { button, confirm, count, dialog, field, fill, h, head, later, meter, note, num, pick, row, secret, size, span, table, tag, time } from "./ui.js"

const EVERY = 5000

// Like `later`, and then again every few seconds while somebody looks at the page. A failure later on leaves the last
// answer on the page and says how old it is, because "all is well" from ten minutes ago must not look current.
function live(c, load) {
  const box = later(async (signal) => {
    let good = Date.now()
    const inner = h("div", null, await load(signal))
    const stale = h("p.wrong", { role: "alert", hidden: true })
    const again = async () => {
      if (signal.aborted) return
      const typing = inner.contains(document.activeElement) && document.activeElement.matches("input, select, textarea")
      if (!document.hidden && !document.querySelector("dialog") && !typing) {
        try {
          const now = await load(signal)
          if (signal.aborted) return
          // The page changes only if something did, so that focus and marked text stay.
          const next = h("div", null, now)
          if (next.innerHTML !== inner.innerHTML) fill(inner, ...next.childNodes)
          good = Date.now()
          stale.hidden = true
        } catch (e) {
          if (signal.aborted) return
          stale.textContent = `This is ${span((Date.now() - good) / 1000)} old. ${e.message}`
          stale.hidden = false
        }
      }
      setTimeout(again, EVERY)
    }
    setTimeout(again, EVERY)
    return [stale, inner]
  }, c.signal)
  return box
}

const missing = (what) => (e) => {
  if (e.status === 501) throw new Error(`This server can't show ${what} yet.`)
  throw e
}

// Every job is tried first. The server says what it would do, or why not, and only then can it be started.
async function job(title, command, args, yes, done, kind = "main") {
  const plan = await api.admin(command, { ...args, "dry-run": "true" })
  const facts = plan.move_bytes === undefined ? null : h("dl", null, h("dt", null, "Data to move"), h("dd", null, size(plan.move_bytes)), h("dt", null, "Takes about"), h("dd", null, span(plan.seconds)),
    h("dt", null, "Lost machines that cost nothing"), h("dd", null, `${plan.promise_before} now, ${plan.promise_during} during the job, ${plan.promise_after} after it`))
  const ok = await confirm(title, [h("p", null, plan.note), facts, plan.promise_during < plan.promise_before && h("p.wrong", null, "Protection is lower until the job ends.")], yes, () => api.admin(command, args), kind)
  if (ok) { note(command === "config.set" ? "Saved" : "Started"); done?.() }
}

const HEALTH = { ok: ["Healthy", "good"], working: ["Working", "busy"], trouble: ["Needs you", "bad"] }

export function overviewPage(c) {
  return [head("Overview"), live(c, async (signal) => {
    const s = await api.admin("status", {}, signal).catch(missing("its health"))
    const [label, kind] = HEALTH[s.health] ?? [s.health, "bad"]
    const fact = (name, value, more) => h("div.card.fact", null, h("span.label", null, name), h("strong", null, value), more && h("span.hint", null, more))
    return [h(`section.card.state.${kind}`, null, h("div.row", null, tag(label, kind), h("strong", null, s.line)), s.todo.length > 0 && h("ul", null, s.todo.map((t) => h("li", null, t)))),
      h("div.facts", null,
        fact("Machines", `${s.up} of ${s.machines} up`, s.machines > 1 && `${s.leader} leads`),
        fact("Protection", s.promise === 0 ? "No lost machine" : `${count(s.promise, "lost machine")}`, s.promise === 0 ? "Losing a machine can cost objects" : s.up < s.machines ? "can't cost a confirmed object, counting any that is down now" : "can't cost a confirmed object"),
        fact("How data is kept", s.code, s.machines === 1 ? "On this machine only" : s.can_heal ? "Can make up for a lost machine by itself" : "A lost machine must be replaced"),
        fact("Data on the move", s.groups_moving === 0 ? "None" : `${s.groups_moving} of ${count(s.groups, "group")}`)),
      h("section.card", null, h("h2", null, "Space"), meter(s.used_bytes, s.size_bytes, "Space used"), h("p", null, `${size(s.used_bytes)} of ${size(s.size_bytes)} on disks used`), h("p.hint", null, `Room for ${size(s.usable_bytes)} of objects in all. Protection takes the rest. New data is refused at 80%.`))]
  })]
}

const STATE = { up: "good", down: "bad", out: "bad", leaving: "busy", waiting: "busy", blank: "" }

export function machinesPage(c) {
  const box = live(c, async (signal) => {
    const [machines, disks, tokens] = await Promise.all([api.admin("machine.list", {}, signal), api.admin("disk.list", {}, signal), api.admin("token.list", {}, signal).catch((e) => { if (e.name === "AbortError") throw e; return [] })]).catch(missing("its machines"))
    const again = () => box.reload()
    return [h("section.card", null, h("h2", null, "Machines"), table(["Name", "State", "Address", "Zone", "Release", ">Disks", ""], machines.map((m) => row([m.name, m.leader && [" ", tag("Leader")], m.voter && !m.leader && [" ", tag("Voter")]],
      [tag(m.state, STATE[m.state]), m.state === "down" && h("div.hint", null, `Silent for ${span(m.silent_seconds)}`)], h("span.code", null, m.address), m.zone, m.release, num(m.disks),
      h("td.end", null, m.state === "up" && button("Stop", () => job(`Stop ${m.name}?`, "machine.stop", { machine: m.name }, "Stop machine", again, "danger")),
        m.state !== "leaving" && machines.length > 1 && [button("Replace", () => replace(m, machines, again)),
          m.state === "down" ? button("Remove for good", () => job(`Remove ${m.name} for good?`, "machine.remove", { machine: m.name, dead: "true" }, "Remove machine", again, "danger")) : button("Remove", () => job(`Remove ${m.name}?`, "machine.remove", { machine: m.name }, "Remove machine", again, "danger"))]))))),
    h("section.card", null, h("h2", null, "Disks"), table(["Disk", "Machine", "State", "Used", ">Damaged parts", ">Delay", ""], disks.map((d) => row([h("span.code", null, d.path), h("div.hint", null, `Number ${d.id}`, d.serial && `, serial ${d.serial}`)], d.machine,
      [tag(d.state, STATE[d.state]), d.shards_moving > 0 && h("div.hint", null, `${d.shards_moving} parts still to move away`)], [meter(d.used_bytes, d.size_bytes, `Space used on disk ${d.id}`), h("div.hint", null, `${size(d.used_bytes)} of ${size(d.size_bytes)}`)], num(d.damaged), num(`${d.slow_ms} ms`),
      h("td.end", null, d.state === "up" && button("Empty and swap", () => job(`Empty disk ${d.id} on ${d.machine}?`, "disk.replace", { disk: String(d.id) }, "Empty disk", again)),
        d.state === "out" && button("Erase and reuse", () => job(`Erase ${d.path} on ${d.machine}?`, "disk.wipe", { disk: String(d.id) }, "Erase disk", again, "danger"))))))),
    h("section.card", null, h("h2", null, "Join tokens"), h("p.hint", null, "A new machine needs a token to join. It works for one hour."), table(["Token", ">Machines left", "Works until", ""], tokens.map((t) => row(h("span.code", null, t.token), num(t.left), time(t.until_ms), h("td.end", null, button("Drop", () => api.admin("token.drop", { token: t.token }).then(again))))), "No token is open."),
      button("Add a machine", () => addMachine().then(again)))]
  })
  return [head("Machines and disks"), box]
}

async function addMachine() {
  const n = h("input", { type: "number", min: "1", max: "1000", value: "1", required: true })
  let made
  await dialog("Add machines", field("How many", n, "One token can let in several machines."), { yes: "Create token", act: async () => { made = await api.admin("token.create", { count: n.value }) } })
  if (made) await dialog("Start the new machine with this token", [h("p", null, h("strong", null, "Copy it now."), " It is never shown again, and whoever has it can join."), secret("Token", made.token), h("pre", null, "s0 server --data /mnt/disk1 --internal ITS-PRIVATE-ADDRESS:9001 --join TOKEN")], { yes: "", no: "I have copied it" })
}

async function replace(m, machines, done) {
  const free = machines.filter((x) => x.id !== m.id && x.state === "up")
  if (!free.length) throw new Error("There is no other machine that is up. Add the new one first.")
  const other = pick(free.map((x) => [x.name, x.name]), free[free.length - 1].name)
  if (await dialog(`Replace ${m.name}`, field("With", other, "The new machine must have joined already."), { yes: "Look what happens" })) await job(`Replace ${m.name} with ${other.value}?`, "machine.replace", { machine: m.name, with: other.value }, "Replace machine", done, "danger")
}

export function jobsPage(c) {
  const box = live(c, async (signal) => {
    const jobs = await api.admin("job.list", {}, signal).catch(missing("its jobs"))
    return table(["Job", "Progress", ""], jobs.map((j) => row([j.what, j.paused && [" ", tag("Paused")], j.note && h("div.hint", null, j.note)], j.total > 0 ? progress(j) : "Running",
      h("td.end", null, button("Cancel", () => job(`Cancel: ${j.what}?`, "job.cancel", { job: String(j.id) }, "Cancel job", () => box.reload(), "danger"))))), "No jobs are running.")
  })
  return [head("Jobs", button("Check all data", () => job("Read and compare all stored data?", "scrub.start", {}, "Start", () => box.reload()))), box]
}
const progress = (j) => { const share = Math.floor((j.done / j.total) * 100); return [h("progress", { max: 100, value: share, "aria-label": `Progress of ${j.what}` }), h("div.hint", null, `${share}%`)] }

const ABOUT = {
  promise: "How many machines may be lost at once without losing an object. Empty: as many as the number of machines allows.",
  code: "How new data is spread: 4+4 or 8+4. Empty: chosen by the number of machines.",
  "scrub-days": "How many days after one check of all stored data the next one begins, up to 365. 0 turns these checks off.",
  "repair-limit": "Most bytes per second and machine for rebuilding lost data.",
  "rebalance-limit": "Most bytes per second and machine for spreading data evenly.",
  "rebalance-paused": "1 stops spreading data evenly. Repairs go on.",
  "upgrade-hold": "1 keeps new formats off after an upgrade, so that you can still go back.",
}

export function settingsOfCluster(c) {
  const box = later(async (signal) => {
    const [all, up] = await Promise.all([api.admin("config.get", {}, signal), api.admin("upgrade.status", {}, signal)]).catch(missing("its settings"))
    return [h("section.card", null, table(["Setting", "Value", ""], all.map((s) => row([h("span.code", null, s.name), h("div.hint", null, ABOUT[s.name] ?? "")], s.value || h("span.hint", null, "not set"), h("td.end", null, button("Change", async () => {
      const value = h("input", { type: "text", value: s.value, spellcheck: "false" })
      if (await dialog(s.name, field("Value", value, ABOUT[s.name]), { yes: "Look what happens" })) await job(`Change ${s.name}?`, "config.set", { name: s.name, value: value.value.trim() }, "Change", () => box.reload())
    })))))),
    h("section.card", null, h("h2", null, "Release"), h("p", null, up.note + "."), up.new_formats_at_ms > 0 && !up.held && h("p", null, "New formats go on at ", time(up.new_formats_at_ms), "."), table(["Machine", "Release"], up.releases.map((r) => row(r.name, r.value))))]
  }, c.signal)
  return [head("Cluster settings"), box]
}
