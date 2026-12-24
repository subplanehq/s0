// Answers to admin commands, in the shapes of src/control/status.blood and src/control/admin.blood.
const GiB = 2 ** 30
const TiB = 2 ** 40

export const fresh = () => ({
  admin: true, commands: [], health: "trouble", limit: "",
  jobs: [{ id: 41, what: "removing s0-5", done: 30, total: 108, paused: false, note: "" }, { id: 44, what: "scrubbing", done: 0, total: 0, paused: false, note: "" }],
  tokens: [{ token: "9f2c41aa07be", left: 2, until_ms: Date.now() + 3000000 }],
})

const forecast = (dry, note) => ({ ok: true, dry_run: dry, note, move_bytes: 1.4 * TiB, seconds: 3100, promise_before: 1, promise_during: 1, promise_after: 1 })
const said = (dry, note) => ({ ok: true, dry_run: dry, note })

export function recorded(s, name, args) {
  const dry = args["dry-run"] === "true"
  const ids = [1, 2, 3, 4, 5]
  switch (name) {
    case "status": return [200, {
      health: s.health, line: s.health === "ok" ? "All is well" : "Something needs you, see below",
      todo: s.health === "ok" ? [] : ["Disk 7 on s0-2 failed: /mnt/disk3, serial WD-<b>7781</b>. Swap it and mount the new one at the same path", "s0-5 is leaving. Keep it running"],
      machines: 5, up: 4, voters: 3, promise: 1, code: "4+4", used_bytes: 21 * TiB, size_bytes: 60 * TiB, usable_bytes: 30 * TiB, groups: 108, groups_moving: 12, can_heal: true, version: 812, leader: "s0-1",
    }]
    case "machine.list": return [200, ids.map((id) => ({ id, name: `s0-${id}`, address: `10.0.0.${id}:9010`, zone: `rack-${(id % 3) + 1}`, state: id === 5 ? "leaving" : id === 4 ? "down" : "up", release: "0.1.0", disks: 3, voter: id < 4, leader: id === 1, silent_seconds: id === 4 ? 400 : 0 }))]
    case "disk.list": return [200, ids.flatMap((id) => [1, 2, 3].map((d) => ({ id: id * 3 + d - 3 + 1, machine: `s0-${id}`, path: `/mnt/disk${d}`, serial: `WD-${id}${d}`, state: id === 2 && d === 3 ? "out" : "up", size_bytes: 4 * TiB, used_bytes: (d === 1 ? 3.2 : 1.1) * TiB, damaged: id === 2 && d === 3 ? 14 : 0, slow_ms: 3 + d, shards_moving: id === 5 ? 9 : 0 })))]
    case "job.list": return [200, s.jobs]
    case "token.list": return [200, s.tokens]
    case "token.create":
      s.tokens.push({ token: "0011223344aa", left: Number(args.count), until_ms: Date.now() + 3600000 })
      return [200, { ok: true, token: "s0join1-RECORDED-TOKEN", left: Number(args.count), until_ms: Date.now() + 3600000 }]
    case "token.drop": s.tokens = s.tokens.filter((t) => t.token !== args.token); return [200, said(dry, "The token no longer works")]
    case "machine.stop": return args.machine === "s0-1" ? [409, { error: "s0-4 is down. Two missing machines could stop the cluster" }] : [200, said(dry, `${args.machine} stops. Start it again within 15 minutes, or its data is rebuilt elsewhere`)]
    case "machine.remove": case "machine.replace": return [200, forecast(dry, `${args.machine} gives its data away first, so keep it running`)]
    case "disk.replace": return [200, { ...forecast(dry, `Disk ${args.disk} is emptied`), move_bytes: 900 * GiB }]
    case "disk.wipe": return [200, said(dry, "Everything there is erased. Then it is taken as a new disk")]
    case "job.cancel": if (!dry) s.jobs = s.jobs.filter((j) => String(j.id) !== args.job); return [200, said(dry, "Cancelled")]
    case "scrub.start": return [409, { error: "a scrub is already running" }]
    case "config.get": return [200, [["promise", "1"], ["code", ""], ["repair-limit", ""], ["rebalance-limit", s.limit], ["rebalance-paused", ""], ["upgrade-hold", ""]].map(([n, value]) => ({ name: n, value }))]
    case "config.set":
      if (args.name === "rebalance-limit" && !(Number(args.value) >= 1e6)) return [400, { error: "rebalance-limit is in bytes per second, and at least 1000000" }]
      if (!dry) s.limit = args.value
      return [200, said(dry, `${args.name} is set`)]
    case "upgrade.status": return [200, { level: 1, releases: ids.map((id) => ({ name: `s0-${id}`, value: "0.1.0" })), held: false, new_formats_at_ms: 0, note: "No new formats are waiting" }]
  }
  return [404, { error: `there is no command ${name}` }]
}
