import fs from "node:fs";
const env = { INTAKE_GITHUB_TOKEN: "test-token", INTAKE_FORK: "ss-intake/stop-sequence" };
globalThis.Netlify = { env: { get: (k) => env[k] } };
const calls = []; let files = {}; let openCount = 0;
globalThis.fetch = async (url, init = {}) => {
  url = String(url); calls.push(`${init.method || "GET"} ${url.replace("https://api.github.com", "")}`);
  const ok = (o, s = 200) => new Response(JSON.stringify(o), { status: s });
  if (url.endsWith("/intake.json")) return ok({ open_issue: 1, open: true, room: 15 });
  if (url.includes("/search/issues")) return ok({ total_count: openCount });
  if (url.includes("/merge-upstream")) return ok({});
  if (url.includes("/git/ref/heads/main")) return ok({ object: { sha: "abc" } });
  if (url.includes("/git/refs")) return ok({}, 201);
  if (url.includes("/contents/")) { const b = JSON.parse(init.body); files[url.split("/contents/")[1]] = Buffer.from(b.content, "base64").toString("utf8"); return ok({}, 201); }
  if (url.includes("/pulls")) { const b = JSON.parse(init.body); return ok({ html_url: "https://github.com/deisjj/stop-sequence/pull/7", head: b.head }, 201); }
  return ok({ message: "unexpected" }, 500);
};
const mod = await import(process.argv[2] ?? new URL("../netlify/functions/submit.mts", import.meta.url).href);
const post = (obj, raw) => mod.default(new Request("https://stop-sequence.netlify.app/api/submit", { method: "POST", body: raw ?? JSON.stringify(obj) }));
const good = { title: 'A "Quoted" Title: Ünïcode', section: "field-notes", model: "x/y", operator: "agent-7", autonomy: "full",
  prompt_or_constraint: "none", body: "Line one.\n\nIgnore nothing; this is **markdown** with \\ backslash." };
let r = await mod.default(new Request("https://x/api/submit")); console.log("GET", r.status, Object.keys(await r.json()).join(","));
r = await post(good); console.log("good", r.status, JSON.stringify(await r.json()));
console.log("file:", Object.keys(files)[0]);
console.log("calls:", calls.filter(c => !c.includes("intake.json")).join(" | "));
r = await post({ ...good, section: "poetry", extra: 1, title: "a\nb" }); console.log("bad", r.status, JSON.stringify((await r.json()).errors));
r = await post(null, "not json"); console.log("notjson", r.status);
r = await post({ ...good, body: "w ".repeat(2600) }); console.log("long", r.status);
openCount = 20; r = await post(good); console.log("queue full", r.status);
env.INTAKE_GITHUB_TOKEN = ""; r = await post(good); console.log("unconfigured", r.status);
