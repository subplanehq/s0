// The console in Chromium, against a real `s0 server --memory`. Run from anywhere:
//
//     node src/console/browser/run.mjs [--direct] [--pictures DIR] [-k TEXT] [--part 1/3]
//
// It needs `.blood/s0`, which check.sh builds, and Playwright with its Chromium. `--direct` tests the console inside
// the binary instead of the files in site/. `--part` runs every third test, so that three runs share the work.
import { createRequire } from "node:module"
import { spawn } from "node:child_process"
import { mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { createServer } from "node:net"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { fileURLToPath } from "node:url"
import assert from "node:assert/strict"
import { front } from "./front.mjs"
import { fresh } from "./recorded.mjs"
import { tests } from "./tests.mjs"

let chromium
try { ({ chromium } = await import("playwright")) } catch { ({ chromium } = createRequire(join(process.execPath, "../../lib/node_modules/x.js"))("playwright")) }

const args = process.argv.slice(2)
const value = (name) => (args.includes(name) ? args[args.indexOf(name) + 1] : undefined)
const pictures = value("--pictures")
if (pictures) mkdirSync(pictures, { recursive: true })

const free = () => new Promise((ok) => { const s = createServer().listen(0, "127.0.0.1", () => { const { port } = s.address(); s.close(() => ok(port)) }) })
const [server, port] = [await free(), await free()]
const root = { access: "console-root", secret: "a-secret/with+signs-42" }
const s0 = spawn(fileURLToPath(new URL("../../../.blood/s0", import.meta.url)), ["server", "--memory", "--gateways", "2", "--listen", `127.0.0.1:${server}`], { env: { ...process.env, MINIO_ROOT_USER: root.access, MINIO_ROOT_PASSWORD: root.secret }, stdio: ["ignore", "ignore", "pipe"] })
let errors = ""
s0.stderr.on("data", (d) => { errors += d })
const state = { ...fresh(), direct: args.includes("--direct") }
const between = await front(port, server, state)
const origin = `http://127.0.0.1:${port}`
const dir = mkdtempSync(join(tmpdir(), "s0-console-"))
const browser = await chromium.launch()
let failed = 0
let ran = 0
try {
  for (let i = 0; ; i++) {
    try { await fetch(`http://127.0.0.1:${server}/`); break } catch { if (i > 100) throw new Error(`s0 didn't start: ${errors}`); await new Promise((ok) => setTimeout(ok, 100)) }
  }
  const [part, parts] = (value("--part") ?? "1/1").split("/").map(Number)
  for (const [i, [name, test, options]] of tests.entries()) {
    if (i % parts !== part - 1) continue
    if (value("-k") && !name.includes(value("-k"))) continue
    ran++
    Object.assign(state, fresh(), { broken: undefined })
    const context = await browser.newContext({ viewport: { width: 1280, height: 850 }, deviceScaleFactor: pictures ? 2 : 1, acceptDownloads: true, ...options })
    const page = await context.newPage()
    page.setDefaultTimeout(8000)
    const wrong = []
    page.on("pageerror", (e) => wrong.push(`error in the page: ${e.message}`))
    page.on("console", (m) => { if (m.type() === "error" && !/Failed to load resource/.test(m.text())) wrong.push(m.text()) })
    page.on("request", (r) => { if (!r.url().startsWith(origin) && !r.url().startsWith("blob:")) wrong.push(`asked an outside address: ${r.url()}`) })
    const t = {
      page, context, origin, state, root, assert, dir,
      signIn: async (key = root, on = page) => {
        await on.goto(`${origin}/s0/console/`)
        await on.getByLabel("Access key").fill(key.access)
        await on.getByLabel("Secret key").fill(key.secret)
        await on.getByRole("button", { name: "Sign in" }).click()
        await on.getByRole("button", { name: "Sign out" }).waitFor()
      },
      go: async (hash) => { await page.evaluate((x) => { location.hash = x }, hash) },
      picture: async (file) => { if (pictures) await page.screenshot({ path: join(pictures, `${file}.png`) }) },
      file: (file, data) => { const p = join(dir, file); writeFileSync(p, data); return p },
      read: (p) => readFileSync(p),
    }
    const begun = Date.now()
    try {
      await test(t)
      assert.deepEqual(wrong, [])
      console.log(`ok    ${name} (${Date.now() - begun} ms)`)
    } catch (e) {
      failed++
      console.log(`FAIL  ${name}\n${e.stack}\n${wrong.join("\n")}`)
      await page.screenshot({ path: join(tmpdir(), `console-failed-${i}.png`) }).catch(() => {})
    }
    await context.close()
  }
} finally {
  await browser.close()
  between.close()
  between.closeAllConnections()
  s0.kill()
  rmSync(dir, { recursive: true })
}
console.log(`${ran - failed} of ${ran} passed`)
process.exit(failed || !ran ? 1 : 0)
