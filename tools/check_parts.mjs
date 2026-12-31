// Checks for the shared parts in a real browser, on preview.html and a few small pages made here.
//
//   node tools/check_parts.mjs [folder for screenshots]
//
// Needs playwright, and a python3 with Jinja2 (PYTHON says which). Phone widths, both themes and both CSS files' shared block, the sign-in page, Undo with a
// mouse, a keyboard and a failing server, and the token and webhook cards under a strict Content-Security-Policy.
import http from "node:http";
import { readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { execFileSync } from "node:child_process";

const { chromium } = createRequire(import.meta.url)("playwright");
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const shots = process.argv[2];
const TYPES = { ".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml" };
const css = '<!doctype html><html data-theme="dark"><meta name="viewport" content="width=device-width"><link rel="stylesheet" href="/css/uniform.css">';
const LONG = "£1,204,118.42";
const PATH = "/var/lib/myapp/" + "averylongfoldername".repeat(8);
// The real partials, rendered as an app would.
const cards = JSON.parse(execFileSync(process.env.PYTHON || "python3", ["-c", `
import json, sys
from jinja2 import Environment, FileSystemLoader
env = Environment(loader=FileSystemLoader([sys.argv[1], sys.argv[1] + "/.."]), autoescape=True)
env.globals.update(csrf_token=lambda: "x")
P = sys.argv[2]
urls = {"create": "/settings/tokens", "revoke": "/settings/tokens/{id}/revoke"}
wh = {"create": "/settings/hooks", "secret": "/s/{id}", "delete": "/d/{id}"}
acts = [{"name": "add_task", "title": "Add a task"}, {"name": "notify", "title": "Send a push"}]
toks = [{"id": 1, "name": "Kitchen", "scope": "read"}, {"id": 2, "name": "Junk Drawer", "scope": "write", "actions": "add_task,notify"}, {"id": 3, "name": "HA", "scope": "write"}]
t = lambda **kw: env.get_template("api_tokens_card.html").render(api_urls=urls, api_tokens=toks, api_displays=[], api_actions=[], **kw)
print(json.dumps({
  "plain": t(api_token_new=None), "some": t(api_token_new=None, api_tokens_actions=acts), "made": t(api_token_new={"token": "tok_123", "name": "Kitchen"}),
  "hook": env.get_template("webhooks_card.html").render(webhooks=[], webhook_new={"secret": "sec_456", "name": "HA"}, webhook_event_types=[], webhook_urls=wh),
  "theme": env.from_string('<!doctype html><html lang="en-GB"><head>{% include "theme_head.html" %}<link rel="stylesheet" href="/css/uniform.css"></head><body>{% include "theme_switch.html" %}</body></html>').render(theme_js="/js/theme.js", theme_pref="light"),
  "about": env.get_template("about.html").render(about={"tagline": "Files in " + P, "name": ("My", "App"), "icon": "", "facts": [("Destination", P)], "data": [("Database", P)], "data_note": "Everything lives in " + P, "built_with": ["Flask"]}),
}))`, path.join(ROOT, "templates/partials"), PATH], { encoding: "utf8" }));
const menu = (id, at) => `<details class="menu-wrap" data-du-menu id="${id}" style="${at}"><summary class="btn-icon" aria-label="More">⋮</summary><div class="menu"><button type="button" class="menu-item" id="${id}-one">Rename</button><form method="post" action="/t/gone" data-confirm="Delete it for good?"><button class="menu-item danger">Delete</button></form></div></details>`;
const settings = (body) => css + `<script src="/js/confirm.js" defer></script><body><main class="main"><div class="du-settings">${body}</div></main></body>`;
let made = 0;
const pages = {
  "/settings": settings(cards.plain),
  "/settings/some": settings(cards.some),
  "/settings/hook": settings(cards.hook),
  "/t/long": css + `<main class="main">${cards.about}<div class="banner banner-warning"><svg class="icon"></svg><div>Couldn't read ${PATH}</div></div><form class="card card-pad stack"><input type="hidden"><p id="first" class="hint">${PATH}</p><p id="second">Two</p></form><div class="du-row"><div class="du-row-main"><a class="du-row-title" href="#">${PATH}</a></div></div></main>`,
  "/t/tiles": css + `<main class="main"><div class="grid-tiles">${["Left to spend", "Bills", "In", "Out"].map((n) => `<div class="card stat"><div class="stat-top"><div style="min-width:0"><div class="eyebrow">${n}</div><div class="stat-value">${LONG}</div><div class="stat-sub">Goes £42 overdrawn on 28 January, the day before payday</div></div><div class="stat-icon tone-accent"><svg class="h-5 w-5"></svg></div></div></div>`).join("")}</div></main>`,
  "/t/signin": css + '<body class="du-signin"><main class="card card-pad stack"><div class="du-signin-brand">My App</div><form class="stack"><div class="field"><label class="label" for="p">Password</label><input id="p" type="password" class="input"></div><button class="btn btn-primary">Sign in</button></form></main></body>',
  "/settings/menus": css + `<script src="/js/confirm.js" defer></script><body><main class="main"><div class="card card-pad" style="overflow:hidden;width:200px">${menu("top", "float:right")}</div><div class="card card-pad" style="overflow:hidden;position:absolute;left:0;top:640px;width:120px">${menu("low", "display:inline-block")}</div><form method="post" action="/t/gone" data-confirm="Restart it now?" data-confirm-tone="plain"><button id="plain" class="btn btn-ghost">Restart</button></form><div style="height:1500px"></div></main><nav class="bottom-nav"><a href="#">Home</a></nav></body>`,
  "/settings/left": css + `<script src="/js/confirm.js" defer></script><body><main class="main"><div style="overflow:hidden">${menu("left", "display:inline-block").replace('class="menu"', 'class="menu left"')}</div></main></body>`,
  "/settings/theme": cards.theme,
  "/t/gone": css + "<p>Done</p>",
  "/t/small": css + `<main class="main"><div class="card card-pad stack"><div id="above">Above</div><dl class="du-kv" id="kv"><dt>Size</dt><dd>4 GB</dd></dl><div id="below">Below</div><label class="du-switch" id="sw"><input type="checkbox" role="switch" id="sw-in"><span>Send me a message when it finishes, and one more if it's stuck</span></label><input class="input" type="file" id="file" aria-label="File"><p class="du-truncate" id="cut">${PATH}</p><p class="du-mono" id="mono">0O1l</p></div></main><nav class="bottom-nav"><a href="#">Home</a><a href="#" id="nav">Queue<span class="du-nav-count">12</span></a></nav>`,
  "/t/dates": css + `<main class="main"><div class="card card-pad" style="display:grid;grid-template-columns:1fr 1fr;gap:12px"><input class="input" value="61">${["date", "time", "datetime-local", "month", "week"].map((t) => `<input class="input" type="${t}">`).join("")}</div></main>`,
  "/t/toast": css + '<body><button id="before">x</button><div id="toasts" class="toasts"></div><script type="module">import { toast } from "/js/toast.js"; window.toast = toast;</script></body>',
};
const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x").pathname;
  if (url.startsWith("/settings")) res.setHeader("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'");
  if (url === "/settings/tokens" && req.method === "POST") { made++; return res.setHeader("Content-Type", "text/html; charset=utf-8").end(settings(cards.made)); }
  if (pages[url]) return res.setHeader("Content-Type", "text/html; charset=utf-8").end(pages[url]);
  const file = path.join(ROOT, path.normalize(url));
  try { res.setHeader("Content-Type", TYPES[path.extname(file)] || "application/octet-stream").end(await readFile(file)); }
  catch { res.writeHead(404).end(); }
}).listen(0, "127.0.0.1");
await new Promise((r) => server.once("listening", r));
const base = `http://127.0.0.1:${server.address().port}`;

let passed = 0, failed = 0;
const check = (name, ok, detail = "") => { ok ? passed++ : failed++; console.log(`  ${ok ? "ok  " : "FAIL"} ${name}${ok ? "" : " " + JSON.stringify(detail)}`); };
// du.test is this server by a plain http name, as an app is at home: browsers don't offer it navigator.clipboard.
const args = ["--host-resolver-rules=MAP du.test 127.0.0.1"];
const browser = await chromium.launch({ args: process.getuid?.() === 0 ? [...args, "--no-sandbox"] : args });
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

console.log("Menus (7.8)");
await Promise.all([375, 1280].map(async (w) => {
  const p = await open("/settings/menus", w, { isMobile: w < 1000, hasTouch: w < 1000 });
  const at = (sel) => p.$eval(sel, (e) => { const r = e.getBoundingClientRect(); return { l: r.left, r: r.right, t: r.top, b: r.bottom }; });
  const isOpen = (id) => p.$eval(`#${id}`, (e) => e.open);
  const seen = (sel) => p.$eval(sel, (e) => { const r = e.getBoundingClientRect(), hit = document.elementFromPoint(r.left + 20, r.top + r.height / 2); return e.contains(hit); });
  const onButton = () => p.evaluate(() => document.activeElement.matches("#top > summary"));
  await p.click("#top > summary");
  await p.waitForTimeout(50);
  let m = await at("#top .menu"), b = await at("#top > summary");
  check(`${w}px: opens below its button, inside the screen, over a clipping card`, m.t >= b.b && m.l >= 0 && m.r <= w && (await seen("#top-one")), { m, b });
  await p.keyboard.press("Escape");
  check(`${w}px: Escape closes it and goes back to the button`, !(await isOpen("top")) && (await onButton()));
  await p.click("#low > summary");
  await p.waitForTimeout(50);
  m = await at("#low .menu"); b = await at("#low > summary");
  check(`${w}px: near the bottom it opens upwards`, m.b <= b.t && m.t >= 0 && m.l >= 0 && (await seen("#low-one")), { m, b });
  await p.$eval("#top", (e) => { e.open = true; });
  await p.waitForTimeout(50);
  check(`${w}px: one open at a time`, !(await isOpen("low")) && (await isOpen("top")));
  await p.click("#top-one");
  check(`${w}px: choosing an item closes it`, !(await isOpen("top")));
  await p.click("#top > summary");
  await p.mouse.click(10, 400);
  check(`${w}px: a tap outside closes it`, !(await isOpen("top")));
  await p.click("#top > summary");
  await p.click("#top .danger");
  const q = await at(".confirm");
  check(`${w}px: a question from a menu shows on its own, beside the button`, !(await isOpen("top")) && q.l >= 0 && q.r <= w && q.t >= 0 && q.b <= 780 && (await seen(".confirm .btn-danger")), q);
  check(`${w}px: the yes says what the item said`, (await p.textContent(".confirm .btn-danger")) === "Delete");
  if (shots) await p.screenshot({ path: `${shots}/menu-confirm-${w}.png` });
  await p.keyboard.press("Escape");
  check(`${w}px: Escape puts it away`, !(await p.$(".confirm")) && (await onButton()));
  await p.click("#low > summary");
  await p.evaluate(() => scrollTo(0, 60));
  await p.waitForTimeout(100);
  m = await at("#low .menu"); b = await at("#low > summary");
  check(`${w}px: it stays with its button as the page scrolls`, (await isOpen("low")) && Math.min(Math.abs(m.b - b.t), Math.abs(m.t - b.b)) < 12, { m, b });
  if (shots) await p.screenshot({ path: `${shots}/menu-${w}.png` });
  await p.evaluate(() => scrollTo(0, 1200));
  await p.waitForTimeout(100);
  check(`${w}px: and closes once that's out of sight`, !(await isOpen("low")));
  await p.evaluate(() => scrollTo(0, 0));
  await p.click("#plain");
  check(`${w}px: a plain question isn't red`, (await p.$$(".confirm .btn-danger")).length === 0 && (await p.textContent(".confirm .btn-primary")) === "Restart");
  await p.keyboard.press("Escape");
  await p.click("#top > summary");
  await p.click("#top .danger");
  await Promise.all([p.waitForURL("**/t/gone"), p.click(".confirm .btn-danger")]);
  check(`${w}px: yes sends the form`, (await p.textContent("p")) === "Done");
  await p.close();
}));

console.log("Small parts (7.2, 7.18)");
for (const theme of ["dark", "light"]) {
  const p = await open("/t/small", 375, { isMobile: true, hasTouch: true });
  await p.evaluate((t) => { document.documentElement.dataset.theme = t; }, theme);
  const box = (id) => p.$eval(id, (e) => { const r = e.getBoundingClientRect(); return { l: r.left, r: r.right, t: r.top, b: r.bottom, h: r.height, w: r.width }; });
  const [a, kv, below] = [await box("#above"), await box("#kv"), await box("#below")];
  check(`${theme}: names and values keep a stack's gap`, Math.abs(kv.t - a.b - 12) < 1 && Math.abs(below.t - kv.b - 12) < 1, { a, kv, below });
  const sw = await box("#sw"), bg = () => p.$eval("#sw-in", (e) => getComputedStyle(e).backgroundColor), off = await bg();
  check(`${theme}: the switch is a thumb tall and fits`, sw.h >= 44 && sw.r <= 375, sw);
  await p.click("#sw span");
  check(`${theme}: tapping its words turns it on, and it looks on`, (await p.isChecked("#sw-in")) && (await bg()) !== off, [off, await bg()]);
  const cut = await p.$eval("#cut", (e) => ({ one: e.offsetHeight < 30, cut: e.scrollWidth > e.clientWidth, right: e.getBoundingClientRect().right }));
  check(`${theme}: long text is cut to one line`, cut.one && cut.cut && cut.right <= 375, cut);
  check(`${theme}: code text is monospaced`, /mono/i.test(await p.$eval("#mono", (e) => getComputedStyle(e).fontFamily)));
  const n = await box(".du-nav-count"), nav = await box("#nav");
  check(`${theme}: the count sits on its nav item`, n.t >= nav.t && n.b <= nav.b && n.l >= nav.l + nav.w / 2 && n.r <= nav.r && n.h <= 20, { n, nav });
  check(`${theme}: the file button isn't the browser's own`, (await p.$eval("#file", (e) => getComputedStyle(e, "::file-selector-button").fontFamily === getComputedStyle(e).fontFamily)));
  if (shots) await p.screenshot({ path: `${shots}/small-${theme}.png` });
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

console.log("Token and webhook cards, under a strict Content-Security-Policy");
for (const [where, host] of [["https or localhost", base], ["plain http at home", base.replace("127.0.0.1", "du.test")]]) {
  const ctx = await browser.newContext({ viewport: { width: 375, height: 780 } });
  if (host === base) await ctx.grantPermissions(["clipboard-read", "clipboard-write"], { origin: host });
  const p = await ctx.newPage(), blocked = [];
  p.on("console", (m) => { if (/Content.Security.Policy/i.test(m.text())) blocked.push(m.text().slice(0, 120)); });
  await p.goto(host + "/settings");
  const copied = async () => {          // paste it somewhere: the only way to read the clipboard on plain http
    await p.evaluate(() => { const t = document.createElement("textarea"); t.id = "paste"; document.body.append(t); t.focus(); });
    await p.keyboard.press("Control+V");
    return p.$eval("#paste", (t) => { const v = t.value; t.remove(); return v; });
  };
  await p.fill("#du-token-name", "Kitchen");
  await p.click("text=Create");
  await p.waitForSelector("[data-copy]");
  await p.click("[data-copy]");
  check(`${where}: Copy says so`, await p.waitForFunction(() => document.querySelector("[data-copy]").textContent === "Copied", null, { timeout: 1500 }).then(() => true, () => false));
  check(`${where}: and the token is on the clipboard`, (await copied()) === "tok_123");
  const n = made;
  await p.reload();
  check(`${where}: a reload doesn't make a second token`, made === n && new URL(p.url()).pathname === "/settings" && !(await p.content()).includes("tok_123"), [made - n, p.url()]);
  await p.goto(host + "/settings/hook");
  await p.click("[data-copy]");
  await p.waitForTimeout(100);
  check(`${where}: the webhook secret copies too`, (await copied()) === "sec_456");
  await p.focus("input[readonly]");
  check(`${where}: tapping into it selects it all`, await p.$eval("input[readonly]", (i) => i.selectionStart === 0 && i.selectionEnd === i.value.length));
  check(`${where}: nothing was blocked`, blocked.length === 0, blocked);
  await ctx.close();
}
for (const w of [320, 1280]) {
  const p = await open("/settings", w, { isMobile: w < 1000 });
  check(`${w}px: an app that doesn't offer it has no "some actions"`, !(await p.content()).includes('value="actions"'));
  await p.goto(base + "/settings/some");
  const seen = () => p.isVisible("[name=actions]");
  check(`${w}px: the actions are hidden to begin with`, !(await seen()));
  await p.selectOption("#du-token-scope", "actions");
  check(`${w}px: and there once it's picked`, await seen());
  const r = await wide(p);
  check(`${w}px: nothing off the side`, r.page <= r.screen + 1 && !r.first, r);
  check(`${w}px: the list says what a token can do`, (await p.textContent("[data-api-tokens]")).includes("only add_task, notify"));
  if (shots) await p.screenshot({ path: `${shots}/tokens-${w}.png`, fullPage: true });
  await p.close();
}

console.log("DU 2.6: folding card, radio chips, a left-hand menu and the theme as a file");
for (const w of [320, 1280]) {
  const p = await open("/preview.html", w, { isMobile: w < 1000, hasTouch: w < 1000 });
  const part = (await p.$$("#parts-26 .du-fold"))[1];
  const seen = () => part.$eval(".card-pad", (e) => e.checkVisibility());
  check(`${w}px: a folded card is shut`, !(await seen()));
  await (await part.$("summary")).focus();
  await p.keyboard.press("Enter");
  check(`${w}px: and opens from the keyboard`, await seen());
  check(`${w}px: its heading is big enough to tap`, (await (await part.$("summary")).boundingBox()).height >= 44);
  const chips = () => p.$$eval("#parts-26 label.du-chip", (els) => els.map((e) => [getComputedStyle(e).backgroundColor, e.querySelector("input").checked]));
  const before = await chips();
  await p.click("#parts-26 label.du-chip:nth-child(3)");
  await p.mouse.move(0, 0);
  const after = await chips();
  check(`${w}px: a radio chip is picked by pressing it, and looks it`, !before[2][1] && after[2][1] && !after[0][1] && after[2][0] === before[0][0] && after[0][0] === before[1][0], [before, after]);
  await p.keyboard.press("ArrowLeft");
  check(`${w}px: the arrow keys move between them`, (await chips())[1][1]);
  if (shots) await (await p.$("#parts-26")).screenshot({ path: `${shots}/parts26-${w}.png` });
  await p.close();
  const m = await open("/settings/left", w);
  await m.click("#left summary");
  const [a, b] = [await (await m.$("#left summary")).boundingBox(), await (await m.$("#left .menu")).boundingBox()];
  check(`${w}px: a left menu lines up with its button's left`, Math.abs(a.x - b.x) <= 1 && b.y > a.y, [a, b]);
  await m.close();
}
{
  const p = await browser.newPage({ colorScheme: "dark" });
  const blocked = [];
  p.on("console", (m) => { if (/Content Security Policy/i.test(m.text())) blocked.push(m.text()); });
  await p.goto(base + "/settings/theme");
  const now = () => p.evaluate(() => [document.documentElement.dataset.theme, document.querySelector('meta[name="theme-color"]').content, document.querySelector('[aria-checked="true"]')?.dataset.themeSet]);
  check("the app's own setting to begin with", JSON.stringify(await now()) === '["light","#f5f6fa","light"]', await now());
  for (const [set, theme, bar] of [["dark", "dark", "#090b11"], ["light", "light", "#f5f6fa"], ["system", "dark", "#090b11"]]) {
    await Promise.all([p.waitForNavigation(), p.click(`[data-theme-set="${set}"]`)]);
    check(`pressing ${set}`, JSON.stringify(await now()) === JSON.stringify([theme, bar, set]), await now());
  }
  await Promise.all([p.waitForNavigation(), p.emulateMedia({ colorScheme: "light" })]);
  check("System follows the computer", (await now())[0] === "light", await now());
  await p.evaluate(() => localStorage.setItem("theme", '"><x'));
  await p.reload();
  check("nonsense kept in the browser is System", (await now())[2] === "system", await now());
  check("no inline script was needed", blocked.length === 0, blocked);
  await p.close();
}

console.log("Long text");
for (const w of [320, 375, 1280]) {
  const p = await open("/t/long", w, { isMobile: w < 1000 });
  const r = await p.evaluate((w) => {
    const cut = [...document.querySelectorAll(".kv-list dd, .hint, .banner > div, .page-header p")].filter((e) => e.scrollWidth > e.clientWidth + 1 || e.getBoundingClientRect().right > w);
    return { page: document.documentElement.scrollWidth, cut: cut.map((e) => e.className || e.tagName) };
  }, w);
  check(`${w}px: a long path wraps in About, hints and banners`, r.page <= w && !r.cut.length, r);
  check(`${w}px: a row's title is cut with …, even as a link`, await p.$eval("a.du-row-title", (e) => e.scrollWidth > e.clientWidth && getComputedStyle(e).display === "block"));
  check(`${w}px: a hidden field doesn't push the first line down`, await p.evaluate(() => getComputedStyle(document.getElementById("second")).marginTop === "12px" && getComputedStyle(document.getElementById("first")).marginTop !== "12px"));
  if (shots) await p.screenshot({ path: `${shots}/long-${w}.png`, fullPage: true });
  await p.close();
}
console.log("Day and time boxes");
for (const w of [320, 375]) {
  // An iPhone's own size for these can't be made here: this checks the rules that turn it off.
  const p = await open("/t/dates", w, { isMobile: true, hasTouch: true });
  const r = await p.evaluate(() => [...document.querySelectorAll("input")].map((i) => [i.type, getComputedStyle(i).appearance, getComputedStyle(i).minWidth, i.offsetHeight]));
  check(`${w}px: they keep to their column, and to the height of the rest`, r.slice(1).every(([, look, least, high]) => look === "none" && least === "0px" && Math.abs(high - r[0][3]) <= 1), r);          // Chrome makes a time box 1px taller
  if (shots) await p.screenshot({ path: `${shots}/dates-${w}.png` });
  await p.close();
}
await browser.close();
server.close();
console.log(`\n${passed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
