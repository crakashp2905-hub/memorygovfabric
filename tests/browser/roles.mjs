// Browser check that a server-assigned role restricts the page and the API,
// run by tests/test_control_center_browser.py.
//
// Env: MF_URL (base URL), MF_TOKEN (the token of an operator whose role is
// `individual`). Exits non-zero with the failed checks; prints a JSON line on success.
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.MF_PLAYWRIGHT || "playwright");

const base = process.env.MF_URL;
const failures = [];
const check = (ok, what) => { if (!ok) failures.push(what); };

const browser = await chromium.launch();
try {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await ctx.newPage();
  const entry = new URL(base + "/");
  entry.searchParams.set("token", process.env.MF_TOKEN);
  await page.goto(entry.href);
  await page.waitForFunction(() => document.getElementById("role-select").disabled, null,
                             { timeout: 15000 });
  check(await page.$eval("#role-select", (s) => s.value) === "individual", "selector not locked to individual");
  const hidden = await page.$$eval("#nav button[data-tab]", (bs) =>
    Object.fromEntries(bs.map((b) => [b.dataset.tab, b.hidden])));
  check(hidden.posture === true && hidden.audit === true, "restricted tabs are visible");
  check(hidden.memories === false, "an allowed tab is hidden");
  // The page hiding a tab is not the restriction; the server refusing it is.
  const status = await page.evaluate(async () => (await fetch("/api/posture")).status);
  check(status === 403, `/api/posture from the page -> ${status}, want 403`);
  const allowed = await page.evaluate(async () => (await fetch("/api/agents")).status);
  check(allowed === 200, `/api/agents from the page -> ${allowed}, want 200`);
  await ctx.close();
} finally {
  await browser.close();
}
if (failures.length) {
  console.error(failures.join("\n"));
  process.exit(1);
}
console.log(JSON.stringify({ ok: true, checks: 6 }));
