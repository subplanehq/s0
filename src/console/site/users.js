// Users, groups, policies and access keys, over the same user API that AWS tools speak.
import * as api from "./api.js"
import { button, check, confirm, dialog, field, h, head, later, note, pick, row, secret, table, tabs, tag, time } from "./ui.js"
import { edit, pretty } from "./buckets.js"

const iam = api.iam
const views = (on) => tabs([["Users", "#/users", on === "users"], ["Groups", "#/groups", on === "groups"], ["Policies", "#/policies", on === "policies"]])
const members = (x, list) => { const l = api.all(x, list)[0]; return l ? Array.from(l.children) : [] }
const fields = (e) => Object.fromEntries(Array.from(e.children, (k) => [k.localName, k.textContent]))
const items = async (signal, action, list, args) => members(await iam(action, args, signal), list).map(fields)
const names = async (signal, action, list, args) => members(await iam(action, args, signal), list).map((m) => m.textContent)
const userHref = (name) => `#/users/${encodeURIComponent(name)}`

export function usersPage(c) {
  const list = later(async (signal) => {
    const all = await items(signal, "ListUsers", "Users")
    return table(["Name", "Created"], all.map((u) => row([h("a", { href: userHref(u.UserName) }, u.UserName), u.Arn.endsWith(":root") && [" ", tag("May do everything")]], time(u.CreateDate))), "There are no users.")
  }, c.signal)
  return [head("Users", button("Create user", () => createUser(c), { kind: "main" })), views("users"), list]
}

async function createUser(c) {
  // Whoever may create users can't always see the policies.
  const policies = await items(c.signal, "ListPolicies", "Policies", { Scope: "Local" }).catch(() => [])
  const name = h("input", { required: true, maxlength: "64", pattern: "[A-Za-z0-9+=,.@_\\-]+", title: "Letters, digits and +=,.@_-", spellcheck: "false", autocapitalize: "none" })
  const policy = pick([["", "None yet"], ...policies.map((p) => [p.Arn, p.PolicyName])], "")
  const key = h("input", { type: "checkbox", checked: true })
  let made
  const ok = await dialog("Create a user", [field("Name", name), field("Policy", policy, policies.length ? "Without one, the user may do nothing." : "There are no policies yet. Without one, the user may do nothing. Create one under Policies."), check("Create an access key", key, "Its secret is shown once, right after this.")], {
    yes: "Create user",
    act: async () => {
      await iam("CreateUser", { UserName: name.value })
      try {
        if (policy.value) await iam("AttachUserPolicy", { UserName: name.value, PolicyArn: policy.value })
        if (key.checked) made = await iam("CreateAccessKey", { UserName: name.value })
      } catch (e) { note(`${name.value} is there, but not all went well: ${e.message}`, true) }
    },
  })
  if (made) await showKey(made)
  if (ok) location.hash = userHref(name.value)
}

function showKey(x) {
  const k = fields(api.all(x, "AccessKey")[0])
  return dialog(`Access key for ${k.UserName}`, [h("p", null, h("strong", null, "Copy the secret key now."), " It is never shown again."), secret("Access key", k.AccessKeyId), secret("Secret key", k.SecretAccessKey)], { yes: "", no: "I have copied it" })
}

export function userPage(c, name) {
  const card = (title, load) => { const box = later(async (signal) => load(signal, () => box.reload()), c.signal); return h("section.card", null, h("h2", null, title), box) }
  const target = { UserName: name }
  const keys = card("Access keys", async (signal, again) => {
    const all = await items(signal, "ListAccessKeys", "AccessKeyMetadata", target)
    const mine = (k) => k.AccessKeyId === api.accessKey()
    return [table(["Access key", "State", "Created", ""], all.map((k) => row(h("span.code", null, k.AccessKeyId), [tag(k.Status === "Active" ? "Active" : "Turned off", k.Status === "Active" ? "good" : ""), mine(k) && [" ", tag("You are using it")]], time(k.CreateDate),
      h("td.end", null, !mine(k) && [button(k.Status === "Active" ? "Turn off" : "Turn on", () => iam("UpdateAccessKey", { ...target, AccessKeyId: k.AccessKeyId, Status: k.Status === "Active" ? "Inactive" : "Active" }).then(again)),
        button("Delete", () => confirm("Delete this access key?", `Every program that uses ${k.AccessKeyId} stops working.`, "Delete key", () => iam("DeleteAccessKey", { ...target, AccessKeyId: k.AccessKeyId })).then(again))]))), "This user has no access key, so nobody can sign in with it."),
      button("Create access key", async () => { await showKey(await iam("CreateAccessKey", target)); await again() })]
  })
  const policies = card("Policies", async (signal, again) => {
    const [attached, inline] = await Promise.all([items(signal, "ListAttachedUserPolicies", "AttachedPolicies", target), names(signal, "ListUserPolicies", "PolicyNames", target)])
    return [table(["Policy", ""], [
      ...attached.map((p) => row(p.PolicyName, h("td.end", null, button("Take away", () => iam("DetachUserPolicy", { ...target, PolicyArn: p.PolicyArn }).then(again))))),
      ...inline.map((p) => row([p, " ", tag("Only this user")], h("td.end", null, button("Edit", () => inlinePolicy(target, p).then(again)), button("Delete", () => confirm(`Delete the policy ${p}?`, "What only it allows ends at once.", "Delete", () => iam("DeleteUserPolicy", { ...target, PolicyName: p })).then(again)))))], "No policy of its own. The user may only do what its groups allow."),
      button("Give a policy", () => attach("AttachUserPolicy", target, attached).then(again))]
  })
  const groups = card("Groups", async (signal, again) => {
    const all = await items(signal, "ListGroupsForUser", "Groups", target)
    return [table(["Group", ""], all.map((g) => row(g.GroupName, h("td.end", null, button("Leave", () => iam("RemoveUserFromGroup", { ...target, GroupName: g.GroupName }).then(again))))), "Not in any group."),
      button("Add to a group", async () => {
        const free = (await items(c.signal, "ListGroups", "Groups")).filter((g) => !all.some((a) => a.GroupName === g.GroupName))
        if (!free.length) throw new Error(all.length ? "The user is in every group already." : "There are no groups yet. Create one first.")
        const group = pick(free.map((g) => [g.GroupName, g.GroupName]), free[0].GroupName)
        await dialog(`Add ${name} to a group`, field("Group", group), { yes: "Add", act: () => iam("AddUserToGroup", { ...target, GroupName: group.value }) })
        await again()
      })]
  })
  const root = name === "root"
  const remove = button("Delete user", async () => {
    const gone = await confirm(`Delete ${name}?`, "Its access keys stop working and its own policies are deleted. Objects stay.", "Delete user", async () => {
      // The server only deletes a user that nothing belongs to any more.
      for (const k of await items(undefined, "ListAccessKeys", "AccessKeyMetadata", target)) await iam("DeleteAccessKey", { ...target, AccessKeyId: k.AccessKeyId })
      for (const p of await items(undefined, "ListAttachedUserPolicies", "AttachedPolicies", target)) await iam("DetachUserPolicy", { ...target, PolicyArn: p.PolicyArn })
      for (const p of await names(undefined, "ListUserPolicies", "PolicyNames", target)) await iam("DeleteUserPolicy", { ...target, PolicyName: p })
      for (const g of await items(undefined, "ListGroupsForUser", "Groups", target)) await iam("RemoveUserFromGroup", { ...target, GroupName: g.GroupName })
      await iam("DeleteUser", target)
    })
    if (gone) { note(`Deleted ${name}`); location.hash = "#/users" }
  })
  return [h("nav.trail", { "aria-label": "Where you are" }, h("a", { href: "#/users" }, "Users")), head(name, !root && name !== c.who && remove), root ? h("p.card", null, "Root may do everything. Its key is set where the server is started, not here.") : [keys, policies, groups]]
}

async function inlinePolicy(target, name) {
  const x = await iam("GetUserPolicy", { ...target, PolicyName: name })
  await edit(name, pretty(decodeURIComponent(api.all(x, "PolicyDocument")[0].textContent)), (doc) => iam("PutUserPolicy", { ...target, PolicyName: name, PolicyDocument: doc }))
}

async function attach(action, target, have) {
  const free = (await items(undefined, "ListPolicies", "Policies", { Scope: "Local" })).filter((p) => !have.some((a) => a.PolicyArn === p.Arn))
  if (!free.length) throw new Error(have.length ? "It has every policy already." : "There are no policies yet. Create one under Policies.")
  const policy = pick(free.map((p) => [p.Arn, p.PolicyName]), free[0].Arn)
  await dialog("Give a policy", field("Policy", policy), { yes: "Give", act: () => iam(action, { ...target, PolicyArn: policy.value }) })
}

export function groupsPage(c) {
  const list = later(async (signal) => {
    const all = await items(signal, "ListGroups", "Groups")
    const about = await Promise.all(all.map(async (g) => {
      const target = { GroupName: g.GroupName }
      const [users, policies] = await Promise.all([items(signal, "GetGroup", "Users", target), items(signal, "ListAttachedGroupPolicies", "AttachedPolicies", target)])
      return { target, users, policies }
    }))
    return table(["Group", "Users", "Policies", ""], about.map(({ target, users, policies }) => row(target.GroupName, users.map((u, i) => [i > 0 && ", ", h("a", { href: userHref(u.UserName) }, u.UserName)]),
      policies.map((p) => h("span.tag", null, p.PolicyName, h("button.plain", { type: "button", "aria-label": `Take ${p.PolicyName} away`, onclick: () => iam("DetachGroupPolicy", { ...target, PolicyArn: p.PolicyArn }).then(list.reload) }, "×"))),
      h("td.end", null, button("Give a policy", () => attach("AttachGroupPolicy", target, policies).then(list.reload)), button("Delete", () => confirm(`Delete the group ${target.GroupName}?`, users.length ? `${users.map((u) => u.UserName).join(", ")} lose what only this group allows.` : "Nobody is in it.", "Delete group", async () => {
        for (const u of users) await iam("RemoveUserFromGroup", { ...target, UserName: u.UserName })
        for (const p of policies) await iam("DetachGroupPolicy", { ...target, PolicyArn: p.PolicyArn })
        for (const p of await names(undefined, "ListGroupPolicies", "PolicyNames", target)) await iam("DeleteGroupPolicy", { ...target, PolicyName: p })
        await iam("DeleteGroup", target)
      }).then(list.reload))))), "There are no groups. A group gives the same policies to several users.")
  }, c.signal)
  return [head("Users", button("Create group", async () => {
    const name = h("input", { required: true, maxlength: "64", pattern: "[A-Za-z0-9+=,.@_\\-]+", title: "Letters, digits and +=,.@_-", spellcheck: "false" })
    await dialog("Create a group", field("Name", name), { yes: "Create group", act: () => iam("CreateGroup", { GroupName: name.value }) })
    await list.reload()
  }, { kind: "main" })), views("groups"), list]
}

const doc = (...statements) => JSON.stringify({ Version: "2012-10-17", Statement: statements.map(([Action, Resource]) => ({ Effect: "Allow", Action, Resource })) }, null, 2)
const SAMPLES = {
  bucket: ["Read and write one bucket", () => doc([["s3:ListBucket", "s3:GetBucketLocation"], ["arn:aws:s3:::my-bucket"]], [["s3:GetObject", "s3:PutObject", "s3:DeleteObject"], ["arn:aws:s3:::my-bucket/*"]])],
  read: ["Read all buckets", () => doc([["s3:ListAllMyBuckets", "s3:ListBucket", "s3:GetBucketLocation", "s3:GetObject"], ["*"]])],
  storage: ["Everything with buckets and objects", () => doc([["s3:*"], ["*"]])],
  watch: ["See the cluster's health", () => doc([["s0:status", "s0:machine.list", "s0:disk.list", "s0:job.list"], ["*"]])],
  admin: ["Everything, users and machines included", () => doc([["s3:*", "iam:*", "sts:*", "s0:*"], ["*"]])],
}

export function policiesPage(c) {
  const list = later(async (signal) => {
    const all = await items(signal, "ListPolicies", "Policies", { Scope: "Local" })
    return table(["Policy", ">Used by", "Changed", ""], all.map((p) => row([p.PolicyName, p.Description && h("div.hint", null, p.Description)], h("td.num", null, p.AttachmentCount), time(p.UpdateDate), h("td.end", null,
      button("Edit", async () => {
        const x = await iam("GetPolicyVersion", { PolicyArn: p.Arn, VersionId: "v1" })
        await edit(p.PolicyName, pretty(decodeURIComponent(api.all(x, "Document")[0].textContent)), (d) => iam("CreatePolicyVersion", { PolicyArn: p.Arn, PolicyDocument: d, SetAsDefault: "true" }), false, "Changes hold at once for everyone who has this policy.")
        await list.reload()
      }), button("Delete", () => confirm(`Delete the policy ${p.PolicyName}?`, "This works only once no user and no group has it.", "Delete policy", () => iam("DeletePolicy", { PolicyArn: p.Arn })).then(list.reload))))), "There are no policies. A policy says what a user may do.")
  }, c.signal)
  return [head("Users", button("Create policy", async () => {
    const name = h("input", { required: true, maxlength: "64", pattern: "[A-Za-z0-9+=,.@_\\-]+", title: "Letters, digits and +=,.@_-", spellcheck: "false" })
    const area = h("textarea.code", { rows: "14", spellcheck: "false" })
    const sample = pick(Object.entries(SAMPLES).map(([k, [label]]) => [k, label]), "bucket", { onchange: () => { area.value = SAMPLES[sample.value][1]() } })
    area.value = SAMPLES.bucket[1]()
    await dialog("Create a policy", [field("Name", name), field("Start from", sample), field("What it allows", area, "In the language of AWS policies")], { wide: true, yes: "Create policy", act: () => iam("CreatePolicy", { PolicyName: name.value, PolicyDocument: area.value }) })
    await list.reload()
  }, { kind: "main" })), views("policies"), list]
}
