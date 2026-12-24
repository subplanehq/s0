// Stands in front of a real `s0 server` for the browser tests: gives out the console from site/, with the headers of
// console.blood, and answers the admin commands from recorded.mjs, because one machine alone has little to show.
import { createServer, request } from "node:http"
import { readFileSync } from "node:fs"
import { recorded } from "./recorded.mjs"

const here = new URL("..", import.meta.url)
const source = readFileSync(new URL("console.blood", here), "utf8")
const headers = Object.fromEntries([...source.split("HEADERS: ")[1].split("\n]\n")[0].matchAll(/^ {4}\("([^"]+)", "([^"]+)"\)/gm)].map((m) => [m[1], m[2]]))
const types = Object.fromEntries([...source.matchAll(/^ {4}\("(\/[^"]*)", (?:"([^"]+)"|SCRIPT)/gm)].map((m) => [m[1], m[2] ?? "text/javascript; charset=utf-8"]))

// `broken(req)` may answer in place of the server, to try failures.
export function front(port, server, state) {
  return new Promise((ok) => {
    const s = createServer((req, res) => {
      const path = req.url.split("?")[0]
      if (state.broken?.(req, res)) return
      if (!state.direct && path.startsWith("/s0/console/")) {
        const p = path.slice(11)
        if (!types[p]) { res.writeHead(404); return res.end() }
        res.writeHead(200, { ...headers, "content-type": types[p] })
        return res.end(readFileSync(new URL("site" + (p === "/" ? "/index.html" : p), here)))
      }
      if (state.admin && path.startsWith("/s0/admin/v1/")) {
        let body = ""
        req.on("data", (d) => { body += d })
        req.on("end", () => {
          const args = JSON.parse(body || "{}")
          const [status, json] = recorded(state, path.slice(13), args)
          state.commands.push([path.slice(13), args])
          res.writeHead(status, { "content-type": "application/json" })
          res.end(JSON.stringify(json))
        })
        return
      }
      const on = request({ port: server, host: "127.0.0.1", method: req.method, path: req.url, headers: req.headers }, (r) => { res.writeHead(r.statusCode, r.headers); r.pipe(res) })
      on.on("error", () => { res.destroy() })
      res.on("close", () => on.destroy())
      req.pipe(on)
    })
    s.listen(port, "127.0.0.1", () => ok(s))
  })
}
