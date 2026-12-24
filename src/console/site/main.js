// Signing in, the frame around every page, and which page an address shows.
import * as api from "./api.js"
import { button, field, fill, h, note } from "./ui.js"
import { bucketPage, bucketsPage, settingsPage, unfinishedPage } from "./buckets.js"
import { busyUploads, objectsPage } from "./objects.js"
import { groupsPage, policiesPage, userPage, usersPage } from "./users.js"
import { jobsPage, machinesPage, overviewPage, settingsOfCluster } from "./cluster.js"

const app = document.getElementById("app")
let who = ""
let leaving = new AbortController()

// First part of the address after `#/`, the page, and its place in the menu.
const PAGES = {
  "": [overviewPage, ""],
  machines: [machinesPage, "machines"],
  jobs: [jobsPage, "jobs"],
  cluster: [settingsOfCluster, "cluster"],
  buckets: [bucketsPage, "buckets"],
  b: [(c, bucket, name) => bucketPage(c, bucket, "objects", objectsPage(c, bucket, name, false)), "buckets"],
  v: [(c, bucket, name) => bucketPage(c, bucket, "versions", objectsPage(c, bucket, name, true)), "buckets"],
  p: [(c, bucket) => bucketPage(c, bucket, "unfinished", unfinishedPage(c, bucket)), "buckets"],
  s: [(c, bucket) => bucketPage(c, bucket, "settings", settingsPage(c, bucket)), "buckets"],
  users: [(c, name) => (name ? userPage(c, name) : usersPage(c)), "users"],
  groups: [groupsPage, "users"],
  policies: [policiesPage, "users"],
}
const MENU = [["", "Overview"], ["buckets", "Buckets"], ["users", "Users"], ["machines", "Machines and disks"], ["jobs", "Jobs"], ["cluster", "Cluster settings"]]

function show() {
  leaving.abort()
  if (!api.signedIn()) return showSignIn()
  leaving = new AbortController()
  const [page = "", first = "", ...rest] = location.hash.replace(/^#\/?/, "").split("/")
  const [make, place] = PAGES[page] ?? PAGES[""]
  const main = h("main", { id: "main", tabindex: "-1" })
  fill(app, h("a.skip", { href: "#main", onclick: (e) => { e.preventDefault(); main.focus() } }, "Skip to content"),
    h("aside", null, h("a.brand", { href: "#/" }, h("img", { src: "icon.svg", alt: "", width: "26", height: "26" }), "s0"),
      h("nav", { "aria-label": "Main" }, MENU.map(([to, label]) => h("a", { href: `#/${to}`, "aria-current": to === place ? "page" : undefined }, label))),
      h("div.who", null, h("span", { title: who }, who), button("Sign out", () => leave()))),
    main)
  let name = first
  try { name = decodeURIComponent(first) } catch { /* shown as it is */ }
  fill(main, make({ signal: leaving.signal, refresh: show, who }, name, rest.join("/")))
  document.title = `${main.querySelector("h1")?.textContent ?? "s0"} · s0 console`
}

function leave(why) {
  if (busyUploads() && !window.confirm("Files are still uploading. Sign out and stop them?")) return
  api.signOut()
  who = ""
  // The reload clears whatever the pages still hold in memory, such as a new user's secret.
  if (why) { showSignIn(why) } else location.reload()
}

function showSignIn(why) {
  const access = h("input", { name: "username", autocomplete: "username", required: true, spellcheck: "false", autocapitalize: "none" })
  const secret = h("input", { name: "password", type: "password", autocomplete: "current-password", required: true })
  const wrong = h("p.wrong", { role: "alert", hidden: !why }, why)
  const go = h("button.main", { type: "submit" }, "Sign in")
  const form = h("form.card", null, h("img", { src: "icon.svg", alt: "", width: "44", height: "44" }), h("h1", null, "Sign in to s0"),
    field("Access key", access), field("Secret key", secret), wrong, go,
    h("p.hint", null, "Your secret key stays in this tab. Reloading the page signs you out."))
  form.addEventListener("submit", async (e) => {
    e.preventDefault()
    go.disabled = true
    wrong.hidden = true
    api.signIn(access.value.trim(), secret.value)
    try {
      const me = await api.sts("GetCallerIdentity")
      const arn = api.all(me, "Arn")[0]?.textContent ?? ""
      who = arn.endsWith(":root") ? "root" : arn.split("/").pop() || access.value
      show()
    } catch (x) {
      api.signOut()
      wrong.textContent = ["InvalidClientTokenId", "InvalidAccessKeyId", "SignatureDoesNotMatch"].includes(x.code) ? "This access key and secret key don't fit together." : x.message
      wrong.hidden = false
      go.disabled = false
    }
  })
  fill(app, h("main.signin", null, form))
  document.title = "Sign in · s0 console"
  access.focus()
}

window.addEventListener("hashchange", show)
window.addEventListener("beforeunload", (e) => { if (busyUploads()) e.preventDefault() })
window.addEventListener("unhandledrejection", (e) => { if (e.reason?.name !== "AbortError") note(e.reason?.message ?? "Something went wrong", true) })
show()
