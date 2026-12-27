// Checks for the shared parts in a real browser, on preview.html and a few small pages made here.
//
//   node tools/check_parts.mjs [folder for screenshots]
//
// Needs playwright. Phone widths, both themes and both CSS files' shared block, the sign-in page, and Undo with a
// mouse, a keyboard and a failing server.
import http from "node:http";
import { readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import path from "node:path";

const { chromium } = createRequire(import.meta.url)("playwright");
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const shots = process.argv[2];
const TYPES = { ".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml" };
const css = '<!doctype html><html data-theme="dark"><meta name="viewport" content="width=device-width"><link rel="stylesheet" href="/css/uniform.css">';
const LONG = "£1,204,118.42";
const pages = {
  "/t/tiles": css + `<main class="main"><div class="grid-tiles">${["Left to spend", "Bills", "In", "Out"].map((n) => `<div class="card stat"><div class="stat-top"><div style="min-width:0"><div class="eyebrow">${n}</div><div class="stat-value">${LONG}</div><div class="stat-sub">Goes £42 overdrawn on 28 January, the day before payday</div></div><div class="stat-icon tone-accent"><svg class="h-5 w-5"></svg></div></div></div>`).join("")}</div></main>`,
  "/t/signin": css + '<body class="du-signin"><main class="card card-pad stack"><div class="du-signin-brand">My App</div><form class="stack"><div class="field"><label class="label" for="p">Password</label><input id="p" type="password" class="input"></div><button class="btn btn-primary">Sign in</button></form></main></body>',
  "/t/toast": css + '<body><button id="before">x</button><div id="toasts" class="toasts"></div><script type="module">import { toast } from "/js/toast.js"; window.toast = toast;</script></body>',
};
const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x").pathname;
  if (pages[url]) return res.setHeader("Content-Type", "text/html; charset=utf-8").end(pages[url]);
  const file = path.join(ROOT, path.normalize(url));
  try { res.setHeader("Content-Type", TYPES[path.extname(file)] || "application/octet-stream").end(await readFile(file)); }
  catch { res.writeHead(404).end(); }
}).listen(0, "127.0.0.1");
await new Promise((r) => server.once("listening", r));
const base = `http://127.0.0.1:${server.address().port}`;

let passed = 0, failed = 0;
const check = (name, ok, detail = "") => { ok ? passed++ : failed++; console.log(`  ${ok ? "ok  " : "FAIL"} ${name}${ok ? "" : " " + JSON.stringify(detail)}`); };
const browser = await chromium.launch(process.getuid?.() === 0 ? { args: ["--no-sandbox"] } : {});
const open = async (url, width, { wideFont, ...extra } = {}) => {
  const p = await browser.newPage({ viewport: { width, height: 780 }, reducedMotion: "reduce", ...extra });
  p.on("pageerror", (e) => check(`no script errors on ${url}`, false, e.message));
  await p.goto(base + url);
  // Wider letters than most fonts, so what only just fits here doesn't depend on this machine's fonts.
  if (wideFont) await p.addStyleTag({ content: "* { letter-spacing: 0.06em !important; }" });
  return p;
};
const wide = (p) => p.evaluate(() => {
  const inScroller = (e) => { for (e = e.parentElement; e && e !== document.body; e = e.parentElement) if (getComputedStyle(e).overflowX !== "visible") return true; return false; };
  const out = [...document.querySelectorAll("body *")].filter((e) => e.getClientRects().length && e.getBoundingClientRect().right > document.documentElement.clientWidth + 1 && !inScroller(e));
  return { page: document.documentElement.scrollWidth, screen: document.documentElement.clientWidth, first: out[0] && `${out[0].tagName}.${out[0].className}: ${out[0].textContent.trim().slice(0, 40)}` };
});

console.log("Phone widths, both themes");
await Promise.all([320, 375, 1280].flatMap((w) => ["dark", "light", "wide font"].map(async (theme) => {
  const p = await open("/preview.html", w, { isMobile: w < 1000, hasTouch: w < 1000, wideFont: theme === "wide font" });
  await p.evaluate((t) => { document.documentElement.dataset.theme = t; }, theme === "light" ? theme : "dark");
  const r = await wide(p);
  check(`${w}px ${theme}: nothing off the side`, r.page <= r.screen + 1 && !r.first, r);
  if (w < 1000 && theme === "dark") {
    const small = await p.$$eval("#parts button, #parts a.du-chip", (els) => els.filter((e) => e.classList.contains("du-chip") && e.getBoundingClientRect().height < 44).length);
    check(`${w}px: chips are 44px tall to a thumb`, small === 0, small);
  }
  if (shots && theme !== "wide font") await (await p.$("#parts")).screenshot({ path: `${shots}/parts-${w}-${theme}.png` });
  await p.close();
})));

console.log("Stat tiles (7.5)");
for (const wideFont of [false, true]) {
  const p = await open("/t/tiles", 375, { isMobile: true, wideFont });
  const r = await p.evaluate(() => [...document.querySelectorAll(".stat")].map((t) => {
    const sub = t.querySelector(".stat-sub"), value = t.querySelector(".stat-value"), icon = t.querySelector(".stat-icon");
    const range = document.createRange(); range.selectNodeContents(value);
    return { cut: sub.scrollWidth > sub.clientWidth + 1 || getComputedStyle(sub).whiteSpace === "nowrap",
             over: range.getBoundingClientRect().right > t.getBoundingClientRect().right, icon: icon.getClientRects().length > 0 };
  }));
  check("the line under the figure isn't cut off", r.every((t) => !t.cut), r);
  check(`a long value stays in its tile${wideFont ? ", wide font" : ""}`, r.every((t) => !t.over), r);
  check("no icon on a phone's two-wide tiles", r.every((t) => !t.icon), r);
  if (shots) await p.screenshot({ path: `${shots}/tiles${wideFont ? "-wide" : ""}.png` });
  await p.setViewportSize({ width: 1280, height: 780 });
  check("the icon's back on a desktop", await p.$eval(".stat-icon", (e) => e.getClientRects().length > 0));
  await p.close();
}

console.log("Sign-in page");
for (const w of [320, 1280]) {
  const p = await open("/t/signin", w);
  const b = await p.$eval("main", (e) => { const r = e.getBoundingClientRect(); return { l: r.left, r: innerWidth - r.right, w: r.width, scrolls: document.documentElement.scrollHeight > innerHeight + 1 }; });
  check(`${w}px: centred, up to 380px, no scrolling`, Math.abs(b.l - b.r) <= 1 && b.l >= 15 && b.w <= 381 && !b.scrolls, b);
  if (shots) await p.screenshot({ path: `${shots}/signin-${w}.png` });
  await p.close();
}

console.log("Toasts");
{
  const p = await open("/t/toast", 375);
  await p.waitForFunction(() => window.toast);
  await p.clock.install();
  const n = () => p.$$eval(".toast", (e) => e.map((x) => x.textContent));
  check("the box is announced", await p.$eval("#toasts", (e) => e.getAttribute("aria-live") === "polite"));
  await p.evaluate(() => toast("<b>Saved</b>"));
  check("a plain one is text, not HTML", (await n())[0] === "<b>Saved</b>");
  await p.clock.runFor(5000);
  check("and goes after 4.5 seconds", (await n()).length === 0, await n());
  const undo = (fn) => p.evaluate(`window.done = 0; toast("Moved", "ok", { action: "Undo", onAction: ${fn} })`);
  await undo("() => { done++ }");
  await p.clock.runFor(8000);
  check("one with Undo is still there at 8 seconds", (await n()).length === 1);
  await p.clock.runFor(3000);
  check("and gone at 11", (await n()).length === 0);
  await undo("() => { done++ }");
  await p.focus("#before");
  await p.keyboard.press("Tab");
  check("Tab reaches Undo", await p.evaluate(() => document.activeElement.className === "du-toast-action"));
  await p.clock.runFor(30000);
  check("it stays while the keyboard is on it", (await n()).length === 1);
  await p.keyboard.press("Enter");
  await p.keyboard.press("Enter");
  await p.clock.runFor(400);
  check("Enter runs it, once, and it goes", await p.evaluate(() => done === 1) && (await n()).length === 0);
  await undo("() => { done++ }");
  await p.hover(".toast");
  await p.clock.runFor(30000);
  check("it stays while the mouse is on it", (await n()).length === 1);
  await p.mouse.move(5, 5);
  await p.clock.runFor(11000);
  check("and goes once it's off", (await n()).length === 0);
  await undo('async () => { throw new Error("It\'s gone from Trash.") }');
  await p.click(".du-toast-action");
  await p.clock.runFor(400);
  const said = await n();
  check("a failed Undo says so", said.length === 1 && said[0] === "Undo didn't work. It's gone from Trash.", said);
  await p.close();
}
await browser.close();
server.close();
console.log(`\n${passed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
