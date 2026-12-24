// The console's cluster pages against a real cluster: three `s0 server` processes on this machine, which grow from
// one with a token from the console. Needs `.blood/s0`, built after the last change of site/.
//
//     node src/console/browser/cluster.mjs [--pictures DIR]
import { createRequire } from "node:module"
import { spawn } from "node:child_process"
import { mkdirSync, mkdtempSync, rmSync } from "node:fs"
import { createServer } from "node:net"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { fileURLToPath } from "node:url"
import assert from "node:assert/strict"

let chromium
try { ({ chromium } = await import("playwright")) } catch { ({ chromium } = createRequire(join(process.execPath, "../../lib/node_modules/x.js"))("playwright")) }

const pictures = process.argv.includes("--pictures") ? process.argv[process.argv.indexOf("--pictures") + 1] : ""
if (pictures) mkdirSync(pictures, { recursive: true })
const free = () => new Promise((ok) => { const s = createServer().listen(0, "127.0.0.1", () => { const { port } = s.address(); s.close(() => ok(port)) }) })
const root = { access: "console-root", secret: "a-secret/with+signs-42" }
const dir = mkdtempSync(join(tmpdir(), "s0-cluster-"))
const machines = {}
for (const name of ["m1", "m2", "m3"]) machines[name] = { name, port: await free(), inner: await free(), log: "" }

async function start(m, ...more) {
  const folders = ["a", "b"].flatMap((d) => { const p = join(dir, m.name + d); mkdirSync(p, { recursive: true }); return ["--data", p] })
  m.left = false
  m.process = spawn(fileURLToPath(new URL("../../../.blood/s0", import.meta.url)), ["server", ...folders, "--listen", `127.0.0.1:${m.port}`, "--internal", `127.0.0.1:${m.inner}`, "--name", m.name, "--gateways", "1", ...more], { env: { ...process.env, MINIO_ROOT_USER: root.access, MINIO_ROOT_PASSWORD: root.secret } })
  m.process.stdout.on("data", (d) => { m.log += d })
  m.process.stderr.on("data", (d) => { m.log += d })
  m.process.on("exit", () => { m.left = true })
}
const until = async (what, test, ms = 20000) => {
  for (const end = Date.now() + ms; Date.now() < end;) { if (await test()) return; await new Promise((ok) => setTimeout(ok, 100)) }
  throw new Error(`never happened: ${what}`)
}

const { m1, m2, m3 } = machines
let browser
let page
const begun = Date.now()
const step = (text) => console.log(`${((Date.now() - begun) / 1000).toFixed(1).padStart(5)} s  ${text}`)
const picture = async (name) => { if (pictures) await page.screenshot({ path: join(pictures, `${name}.png`), fullPage: true }) }
try {
  await start(m1)
  await until("m1 is ready", () => m1.log.includes("ready on"))
  browser = await chromium.launch()
  const signIn = async (m) => {
    const p = await (await browser.newContext({ viewport: { width: 1280, height: 850 }, deviceScaleFactor: pictures ? 2 : 1 })).newPage()
    p.setDefaultTimeout(30000)
    p.on("pageerror", (e) => { throw e })
    await p.goto(`http://127.0.0.1:${m.port}/s0/console/`)
    await p.getByLabel("Access key").fill(root.access)
    await p.getByLabel("Secret key").fill(root.secret)
    await p.getByRole("button", { name: "Sign in" }).click()
    await p.getByRole("button", { name: "Sign out" }).waitFor()
    return p
  }
  page = await signIn(m1)
  const go = (name) => page.getByRole("navigation", { name: "Main" }).getByRole("link", { name }).click()
  const line = (name) => page.getByRole("row", { name: new RegExp(`^${name} `) }).first()
  const dialog = page.getByRole("dialog")
  await page.getByText("1 of 1 up").waitFor()
  await picture("1-one-machine")
  step("one machine shows its health")

  await go("Machines and disks")
  await page.getByRole("button", { name: "Add a machine" }).click()
  await dialog.getByLabel("How many").fill("2")
  await dialog.getByRole("button", { name: "Create token" }).click()
  const token = await dialog.getByLabel("Token", { exact: true }).inputValue()
  await dialog.getByRole("button", { name: "I have copied it" }).click()
  await start(m2, "--join", token)
  await start(m3, "--join", token)
  await line("m2").getByText("up", { exact: true }).waitFor()
  await line("m3").getByText("up", { exact: true }).waitFor()
  await go("Overview")
  await page.getByText("3 of 3 up").waitFor()
  await page.getByText("1 lost machine").waitFor()
  await page.getByText("Healthy").waitFor()
  await picture("2-three-machines")
  step("two machines joined with a token from the console, and one may now be lost")

  const other = await signIn(m3)
  await other.getByText("3 of 3 up").waitFor()
  step("a machine that doesn't lead shows the same")

  await go("Buckets")
  await page.getByRole("button", { name: "Create bucket" }).click()
  await dialog.getByLabel("Name").fill("cluster")
  await dialog.getByRole("button", { name: "Create bucket" }).click()
  await page.getByRole("link", { name: "cluster", exact: true }).click()
  const give = (name) => page.locator("input[type=file][multiple]:not([webkitdirectory])").setInputFiles({ name, mimeType: "text/plain", buffer: Buffer.alloc(3000000, name) })
  await give("before.txt")
  await page.getByRole("button", { name: "before.txt", exact: true }).waitFor()

  await go("Machines and disks")
  await picture("3-machines")
  await line("m3").getByRole("button", { name: "Remove" }).click()
  await page.locator(".note.bad").waitFor()
  const why = await page.locator(".note.bad span").innerText()
  await picture("4-refused")
  assert.equal(await dialog.count(), 0)
  step(`removing one of three is refused: ${why}`)

  await line("m3").getByRole("button", { name: "Stop" }).click()
  await dialog.getByText("Start it again within 15 minutes").waitFor()
  await dialog.getByRole("button", { name: "Stop machine" }).click()
  await until("m3 stops", () => m3.left)
  await line("m3").getByText("down", { exact: true }).waitFor()
  await picture("5-stopped")
  await go("Overview")
  await page.getByText("2 of 3 up").waitFor()
  await page.getByText("Needs you", { exact: true }).waitFor()
  await picture("6-one-down")
  step("m3 stopped itself, and the overview says so")

  await page.evaluate(() => { location.hash = "#/b/cluster/" })
  await give("during.txt")
  await page.getByRole("button", { name: "during.txt", exact: true }).waitFor()
  step("an upload works while it is away")

  await start(m3)
  await go("Overview")
  await page.getByText("3 of 3 up").waitFor()
  await page.getByText("Healthy").waitFor()
  step("m3 is back")

  await go("Cluster settings")
  await page.getByRole("row", { name: /rebalance-limit/ }).getByRole("button", { name: "Change" }).click()
  await dialog.getByLabel("Value").fill("50000000")
  await dialog.getByRole("button", { name: "Look what happens" }).click()
  await dialog.getByRole("button", { name: "Change" }).click()
  await page.getByRole("row", { name: /rebalance-limit/ }).getByText("50000000").waitFor()
  await picture("7-settings")
  await go("Jobs")
  await page.getByText("No jobs are running").waitFor()
  await page.getByRole("button", { name: "Check all data" }).click()
  await dialog.getByRole("button", { name: "Start" }).click()
  await page.getByText("scrubbing").waitFor()
  await picture("8-jobs")
  step("a setting changed and a check of all data started")

  m2.process.kill("SIGKILL")
  await go("Machines and disks")
  await line("m2").getByText("down", { exact: true }).waitFor()
  step("m2 was killed, and its row says so")
  console.log("passed")
} catch (e) {
  process.exitCode = 1
  console.log(`FAIL ${e.stack}`)
  await page?.screenshot({ path: join(tmpdir(), "console-cluster-failed.png") }).catch(() => {})
  for (const m of Object.values(machines)) console.log(`--- ${m.name}\n${m.log.slice(-1500)}`)
} finally {
  await browser?.close()
  for (const m of Object.values(machines)) m.process?.kill("SIGKILL")
  await new Promise((ok) => setTimeout(ok, 200))
  rmSync(dir, { recursive: true, force: true })
}
