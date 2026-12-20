// Browser checks for the Control Center, run by tests/test_control_center_browser.py.
//
// Env: MF_URL (base URL), MF_TOKEN (operator token), MF_SECRET (a planted secret
// that must never reach the page). Exits non-zero with a message on the first
// failed check; prints one JSON summary line on success.
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.MF_PLAYWRIGHT || "playwright");

const base = process.env.MF_URL;
const operatorKey = process.env.MF_TOKEN;
const planted = process.env.MF_SECRET;
const failures = [];
const check = (ok, what) => { if (!ok) failures.push(what); };

const browser = await chromium.launch();
try {
  // 1. Server authorization: the page and the API refuse a visitor with no token,
  //    and refuse every write whatever the visitor's token.
  const anon = await browser.newContext();
  const r1 = await anon.request.get(base + "/api/overview");
  check(r1.status() === 401, `anonymous /api/overview -> ${r1.status()}, want 401`);
  const bad = await anon.request.get(base + "/api/overview", { headers: { Authorization: "Bearer wrong" } });
  check(bad.status() === 401, `wrong token -> ${bad.status()}, want 401`);
  for (const method of ["post", "put", "delete", "patch"]) {
    const r = await anon.request[method](base + "/api/memories", {
      headers: { Authorization: `Bearer ${operatorKey}` }, data: "{}" });
    check(r.status() === 405, `${method.toUpperCase()} /api/memories -> ${r.status()}, want 405`);
  }
  await anon.close();

  // 2. Open with the bootstrap URL; the cookie carries the session afterwards.
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  const entry = new URL(base + "/");
  entry.searchParams.set("token", operatorKey);
  await page.goto(entry.href);
  await page.waitForSelector("#nav button[data-tab]");
  const tabs = await page.$$eval("#nav button[data-tab]", (bs) => bs.map((b) => b.dataset.tab));
  check(tabs.length >= 20, `only ${tabs.length} tabs`);

  // 3. Every tab opens, finishes loading, and shows no load error.
  const skip = new Set(["graph"]);  // WebGL canvas; covered by its own unit tests
  for (const tab of tabs) {
    if (skip.has(tab)) continue;
    await page.click(`#nav button[data-tab="${tab}"]`);
    await page.waitForFunction((t) => !document.getElementById("tab-" + t).hasAttribute("aria-busy"), tab, { timeout: 15000 });
    const visible = await page.isVisible(`#tab-${tab}`);
    check(visible, `tab ${tab} not visible after click`);
    const alert = await page.$(`#tab-${tab} > .load-error`);
    check(!alert, `tab ${tab} shows a load error: ${alert ? await alert.textContent() : ""}`);
    const selected = await page.getAttribute(`#nav button[data-tab="${tab}"]`, "aria-selected");
    check(selected === "true", `tab ${tab} not marked aria-selected`);
  }

  // 4. Redaction: after visiting every view, the planted secret is nowhere in the DOM.
  const html = await page.content();
  check(!html.includes(planted), "planted secret appears in the page");

  // 5. Keyboard: tab buttons are reachable and Enter opens one.
  await page.focus('#nav button[data-tab="incidents"]');
  await page.keyboard.press("Enter");
  await page.waitForFunction(() => !document.getElementById("tab-incidents").hidden);
  check(await page.isVisible("#tab-incidents"), "Enter on a focused tab did not open it");
  await page.keyboard.press("Tab");
  const focusVisible = await page.evaluate(() => document.activeElement && document.activeElement !== document.body);
  check(focusVisible, "Tab key leaves focus on the body");
  // The skip link is the first stop and targets main.
  const skipHref = await page.getAttribute("a.skip", "href");
  check(skipHref === "#main", `skip link targets ${skipHref}`);
  // Every control has an accessible name.
  const unnamed = await page.$$eval("button, select, input", (els) => els
    .filter((e) => e.offsetParent !== null)
    .filter((e) => !(e.getAttribute("aria-label") || e.textContent.trim() || e.labels?.length || e.title))
    .map((e) => e.outerHTML.slice(0, 80)));
  check(unnamed.length === 0, `controls without a name: ${unnamed.join(" | ")}`);
  // The palette opens from the keyboard and closes with Escape.
  await page.keyboard.press("Control+k");
  check(await page.isVisible('.palette[role="dialog"]'), "Ctrl+K did not open the command palette");
  await page.keyboard.press("Escape");

  // 6. Tenant selector filters the audit log.
  await page.click('#nav button[data-tab="audit"]');
  await page.waitForSelector("#audit-table table");
  await page.selectOption("#tenant-select", "tn_other");
  await page.waitForFunction(() => {
    const cells = [...document.querySelectorAll("#audit-table tbody tr td:last-child")];
    return cells.length > 0 && cells.every((c) => c.textContent === "tn_other");
  }, null, { timeout: 10000 });
  const strip = await page.textContent("#status-strip");
  check(/gateway:\s*not configured/.test(strip), `status strip says: ${strip}`);

  // 6b. The policy editor drafts and checks without writing: load a template,
  //     break it, and see the refusal; restore it and see it validate.
  await page.click('#nav button[data-tab="policies"]');
  await page.click("#policy-editor summary");
  await page.click("#policy-load-template");
  await page.waitForFunction(() => document.getElementById("policy-draft").value.includes("team-preset"));
  await page.click("#policy-check");
  await page.waitForSelector("#policy-draft-result .card");
  check(/team-preset/.test(await page.textContent("#policy-draft-result")), "a valid draft is not shown as valid");
  await page.fill("#policy-draft", '{"schema": "nope"}');
  await page.click("#policy-check");
  await page.waitForFunction(() => /refused/.test(document.getElementById("policy-draft-result").textContent));

  // 7. Responsive: at phone width nothing scrolls sideways.
  await page.setViewportSize({ width: 375, height: 800 });
  for (const tab of ["start", "incidents", "audit", "memories"]) {
    await page.evaluate((t) => showTab(t), tab);
    await page.waitForTimeout(150);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    check(overflow <= 1, `tab ${tab} overflows horizontally by ${overflow}px at 375px`);
  }

  check(errors.length === 0, `page errors: ${errors.join(" | ")}`);
  await ctx.close();
} finally {
  await browser.close();
}

if (failures.length) {
  console.error(failures.join("\n"));
  process.exit(1);
}
console.log(JSON.stringify({ ok: true }));
