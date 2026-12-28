#!/usr/bin/env python3
"""Checks an app's code, and optionally the running app, against Design Uniformity.

  python tools/du_lint.py ../docket                              the code only: takes a second, changes nothing
  python tools/du_lint.py ../docket --start                      also install it from scratch in a temp folder, start it
                                                                 with empty data, and check its headers and phone width
  python tools/du_lint.py ../docket --url http://192.168.4.75:8790   check a running one instead

  --page /tasks     a page to check besides /login; repeat it. Signed-in pages need DU_LINT_COOKIE="name=value"
  --env NAME=VALUE  for --start, if the app needs more than an empty data folder; repeat it
  --json            for the fleet page

Exit 1 when there are problems. Keep the results out of this repo: it's public, and they list an app's weak points.
A line with du-ok in it (in a comment, with why) is left alone by the colour checks.
"""
import argparse
import ast
import difflib
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHIPPED = ("css/", "js/", "templates/", "tools/du_", "glyphs/icons.svg")        # what apps get copies of
NOT_SHIPPED = {"tools/du_sync.py", "tools/du_lint.py"}
# Not checked for colours. Emails: mail apps don't do CSS variables.
NOT_OURS = re.compile(r"(^|/)(tests?|docs?|node_modules|vendor|third_party|dist|mockups?|sso-rollout)/|\.min\.|/lib/|/emails?/")
PHONE = 375


class Lint:
    def __init__(self, repo: Path):
        self.repo, self.problems, self.skipped = repo, [], []

    def add(self, check: str, message: str, file="", line=0):
        self.problems.append({"check": check, "message": message, "file": file, "line": line})

    def skip(self, check: str, why: str):
        self.skipped.append({"check": check, "message": why})


def git(repo, *args) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", check=True).stdout


def text(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


def no_comments(s: str, name: str) -> str:
    """Blank out comments but keep the line numbers. Lines marked du-ok go too."""
    blank = lambda m: "\n" * m[0].count("\n")
    s = "\n".join("" if "du-ok" in line else line for line in s.split("\n"))
    s = re.sub(r"/\*.*?\*/", blank, s, flags=re.S)
    return re.sub(r"<!--.*?-->|\{#.*?#\}", blank, s, flags=re.S) if name.endswith(".html") else s


# ---------------------------------------------------------------- the code
def shipped() -> list[str]:
    return [n for n in git(ROOT, "ls-files").splitlines() if n.startswith(SHIPPED) and n not in NOT_SHIPPED]


def copies(lint: Lint, files: list[str]) -> set:
    """Files that are DU's: the current copy is fine, an old or edited one isn't. Returns them all."""
    ours, by_name = set(), {}
    for n in shipped():
        by_name.setdefault(Path(n).name, []).append(n)
    for f in files:
        for n in by_name.get(Path(f).name, []):
            mine, theirs = text(lint.repo / f), text(ROOT / n)
            if mine == theirs:
                ours.add(f)
                break
            old = next((c for c in git(ROOT, "log", "--format=%h", "--", n).split()
                        if mine == git(ROOT, "show", f"{c}:{n}")), None)
            if old:
                ours.add(f)
                lint.add("copied part", f"an old copy of {n}: put it in the updater's [files], or delete it", f)
                break
            if difflib.SequenceMatcher(None, mine.splitlines(), theirs.splitlines()).ratio() > 0.7:
                ours.add(f)
                lint.add("copied part", f"{n} changed in the app: make the change in Design Uniformity instead", f)
                break
    return ours


def selectors(css: str):
    """(selector, line) for each rule."""
    for m in re.finditer(r"([^{};]+)\{", css):
        yield " ".join(m[1].split()), css.count("\n", 0, m.start() + len(m[1]) - len(m[1].lstrip())) + 1


def colours(lint: Lint, files: list[str], ours: set):
    uniform = no_comments(text(ROOT / "css/uniform.css"), ".css") + no_comments(text(ROOT / "css/accents.css"), ".css")
    triples = set(re.findall(r"--([\w-]+):\s*\d+ \d+ \d+\s*;", uniform))
    palette = set(re.findall(r"#[0-9a-f]{6}", text(ROOT / "js/chart-palette.js").lower()))       # allowed (spec 11, 13)
    shared = {s for sel, _ in selectors(uniform) for s in map(str.strip, sel.split(",")) if re.fullmatch(r"\.[\w-]+", s)}
    mine = {f: no_comments(text(lint.repo / f), f) for f in files
            if f.endswith((".css", ".html", ".js")) and f not in ours and not NOT_OURS.search(f)}
    everything = uniform + "\n".join(no_comments(text(lint.repo / f), f) for f in ours if f.endswith((".css", ".html", ".js"))) \
        + "\n".join(mine.values())
    defined = set(re.findall(r"--([\w-]+)\s*:", everything)) | set(re.findall(r"@property\s+--([\w-]+)", everything)) \
        | set(re.findall(r"[\"'`]--([\w-]+)[\"'`]", everything))                      # el.style.setProperty("--x", …)
    own = {n for s in mine.values() for n in re.findall(r"--([\w-]+)\s*:", s)}
    for f, s in mine.items():
        for i, line in enumerate(s.split("\n"), 1):
            for n in re.findall(r"var\(\s*--([\w-]+)\s*\)", line):
                if n not in defined:
                    lint.add("colour name", f"--{n} doesn't exist", f, i)
            for prop, n in re.findall(r"\b(color|background(?:-color)?|border(?:-[\w-]+)?|fill|stroke|outline)\s*:\s*[^;\"'{}(]*var\(\s*--([\w-]+)\s*\)", line):
                if n in triples - own:
                    lint.add("colour name", f"{prop}: var(--{n}) does nothing: it has to be rgb(var(--{n}))", f, i)
            if "theme-color" in line or "manifest" in line:
                continue
            for h in re.findall(r"(?:[:,(]\s*|\s|[\"'`])(#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4}))(?=[\s;,)\"'`]|$)", line):
                if h.lower() in palette:
                    continue
                before = line[:line.index(h)]
                if set(h[1:].lower()) in ({"f"}, {"0"}) or re.search(r"(href|url|for|id|querySelector\w*|closest|matches)\s*[=(]\s*[\"'`]?$", before):
                    continue                                          # white and black have uses (spec 13); #add is an id
                if f.endswith(".css") and ":" not in before.rsplit("{", 1)[-1] and not re.match(r"\s", line):
                    continue                                          # a selector
                lint.add("stray colour", f"{h}: use a token", f, i)
        if f.endswith(".css"):
            for sel, i in selectors(s):
                if sel in shared:
                    lint.add("copied part", f"{sel} is a shared class: the app's own rule changes it here only", f, i)


# ---------------------------------------------------------------- scripts that run twice
def plain_module(tag: str) -> bool:
    """<script type="module"> with an address that has no ?v=: url_for(..., v=none), or a path written out."""
    src = re.search(r"""\bsrc\s*=\s*("[^"]*"|'[^']*')""", tag)
    if not src or not re.search(r"""\btype\s*=\s*["']?module\b""", tag):
        return False
    return bool(re.search(r"\bv\s*=\s*none\b", src[1], re.I)) or not re.search(r"\{\{|\?", src[1])


def twice(lint: Lint, files: list[str], ours: set):
    """A script a page loads and another imports runs twice: its ?v= address and the plain one are different modules, so
    every press counts twice. What scripts share goes in one that only defines things (lib.js), which no page loads. Or
    every page loads it as a module by its plain address, the one the import has: then it's one module, run once."""
    pages = "\n".join(no_comments(text(lint.repo / f), f) for f in files if f.endswith(".html"))
    loaded = {Path(n).name for tag in re.findall(r"<script\b[^>]*>", pages) if not plain_module(tag) for n in re.findall(r"[\w./-]+\.m?js", tag)}
    for f in files:
        if not f.endswith((".js", ".mjs")) or f in ours or NOT_OURS.search(f):
            continue
        for i, line in enumerate(text(lint.repo / f).split("\n"), 1):
            m = re.search(r"""(?:\bfrom|\bimport)\s*\(?\s*["'](\.{1,2}/[^"']+\.m?js)["']""", line)
            if not m or "du-ok" in line or line.lstrip().startswith(("//", "*")):
                continue
            there = os.path.normpath(os.path.join(os.path.dirname(f), m[1]))
            if Path(there).name in loaded and there in files and there not in ours:
                lint.add("runs twice", f"a page loads {Path(there).name} too: move what they share to lib.js, or load it with v=none", f, i)


# ---------------------------------------------------------------- links made with no request
class Code:
    """The app's Python, well enough to follow calls: which function a name means, from where it's used."""

    def __init__(self, repo: Path, files: list[str]):
        self.repo, self.trees, self.defs, self.imports, self.inside = repo, {}, {}, {}, {}
        for f in files:
            if f.endswith(".py") and not NOT_OURS.search(f) and not re.search(r"(^|/)(tools|test_|conftest|du_)", f):
                try:
                    self.trees[f] = ast.parse(text(repo / f))
                except SyntaxError:
                    continue
        for f, tree in self.trees.items():
            self._read(f, tree, None, None)
            for n in ast.walk(tree):
                if isinstance(n, ast.ImportFrom):
                    base = Path(f).parent if n.level else Path()
                    for _ in range(max(0, n.level - 1)):
                        base = base.parent
                    base = base.joinpath(*(n.module or "").split(".")) if n.module else base
                    for a in n.names:
                        self.imports[f, a.asname or a.name] = (self._module(base / a.name), None) if self._module(base / a.name) \
                            else (self._module(base), a.name)
                elif isinstance(n, ast.Import):
                    for a in n.names:
                        if a.asname or "." not in a.name:
                            self.imports[f, a.asname or a.name] = (self._module(Path(*a.name.split("."))), None)

    def _module(self, p: Path):
        return next((str(c) for c in (p.with_name(p.name + ".py"), p / "__init__.py") if p.name and str(c) in self.trees), None)

    def _read(self, f, node, inside, cls):
        for n in ast.iter_child_nodes(node):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.defs.setdefault((f, n.name), []).append((n, inside, cls))
                self.inside[n] = (inside, cls)
                self._read(f, n, n, cls)
            else:
                self._read(f, n, inside, n.name if isinstance(n, ast.ClassDef) else cls)

    def find(self, f, what, inside, cls):
        """(file, function) for a Name or Attribute, or None when it can't be told."""
        if isinstance(what, ast.Name):
            around, i = [None], inside
            while i:
                around.append(i)
                i = self.inside.get(i, (None, None))[0]
            found = [n for n, where, c in self.defs.get((f, what.id), []) if where in around and (c is None or where)]
            if found:
                return f, found[-1]
            there, name = self.imports.get((f, what.id), (None, None))
            return self._top(there, name) if there and name else None
        if isinstance(what, ast.Attribute):
            if isinstance(what.value, ast.Name) and (f, what.value.id) in self.imports:
                there, name = self.imports[f, what.value.id]
                return self._top(there, what.attr) if there and not name else None
            own = [(n, c) for n, _, c in self.defs.get((f, what.attr), []) if c]
            same = [n for n, c in own if c == cls] if isinstance(what.value, ast.Name) and what.value.id == "self" else []
            return (f, same[0]) if same else (f, own[0][0]) if len(own) == 1 else None
        return None

    def _top(self, f, name):
        found = [n for n, where, c in self.defs.get((f, name), []) if where is None and c is None]
        return (f, found[-1]) if found else None


def called(name: str, call: ast.Call) -> bool:
    return isinstance(call.func, (ast.Name, ast.Attribute)) and name == (call.func.id if isinstance(call.func, ast.Name) else call.func.attr)


def steps(node):
    """What running a function's body does, in order: not the functions it only defines, nor what's in a request made for it."""
    for n in ast.iter_child_nodes(node):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(n, (ast.With, ast.AsyncWith)) and any(
                called("test_request_context", c) for i in n.items for c in ast.walk(i.context_expr) if isinstance(c, ast.Call)):
            continue
        yield n
        yield from steps(n)


def no_request(lint: Lint, files: list[str]):
    """A page link made in a background thread, where there's no request to make it with: it crashes, but only when the job
    has something to link to. Follows the calls it can work out from each Thread, so it can miss one, through a dict say."""
    code = Code(lint.repo, files)
    if any("SERVER_NAME" in text(lint.repo / f) for f in code.trees):
        return                                                      # then links work anywhere
    pages = {f.split("/templates/", 1)[1]: f for f in files if "/templates/" in f}
    said = set()

    def follow(f, fn, way):
        lines = text(lint.repo / f).split("\n")
        body = list(steps(fn))
        calls = [n for n in body if isinstance(n, ast.Call)]
        if any(called("has_request_context", c) for c in calls):
            return
        for c in calls:
            bad = "url_for" if called("url_for", c) else ""
            if called("render_template", c) and c.args and isinstance(c.args[0], ast.Constant) and c.args[0].value in pages \
                    and "url_for(" in no_comments(text(lint.repo / pages[c.args[0].value]), ".html"):
                bad = c.args[0].value
            if bad and (f, c.lineno) not in said and "du-ok" not in lines[c.lineno - 1]:
                said.add((f, c.lineno))
                lint.add("no request", f"{bad} needs a request, and this runs in the background ({' → '.join(way)}): "
                         "wrap the job in app.test_request_context()", f, c.lineno)
            there = code.find(f, c.func, fn, code.inside.get(fn, (None, None))[1])
            if there and there[1] not in seen:
                seen.add(there[1])
                follow(*there, [*way, there[1].name])

    for f, tree in code.trees.items():
        for (g, _), found in list(code.defs.items()):
            if g != f:
                continue
            for fn, _, cls in found:
                for c in steps(fn):
                    if isinstance(c, ast.Call) and (called("Thread", c) or called("Timer", c)):
                        target = next((k.value for k in c.keywords if k.arg in ("target", "function")), c.args[1] if len(c.args) > 1 else None)
                        if isinstance(target, ast.Lambda):
                            target = target.body.func if isinstance(target.body, ast.Call) else None
                        there = code.find(f, target, fn, cls) if target is not None else None
                        if there:
                            seen = {there[1]}
                            follow(*there, [there[1].name])


# ---------------------------------------------------------------- the app's own copy of shared code
def own_code(lint: Lint, files: list[str], ours: set):
    names = {Path(f).name for f in ours}
    for f in files:
        if not f.endswith(".py") or f in ours or NOT_OURS.search(f) or re.search(r"(^|/)(tools|agent)/", f):
            continue
        s = "\n".join("" if "du-ok" in line else line for line in text(lint.repo / f).split("\n"))
        if re.search(r"\bpaho\.mqtt\b|\baiomqtt\b", s) and re.search(r"^\s*(import|from) (paho|aiomqtt)", s, re.M):
            lint.add("own code", "talks to MQTT itself: du_mqtt.py does that" + (", and it's here" if "du_mqtt.py" in names else ""), f)
        if re.search(r"ntfy", s, re.I) and re.search(r"""["'](topic|Title)["']\s*:|Bearer""", s) \
                and re.search(r"requests\.post\(|urllib\.request\.Request\(|httpx\.post\(", s):
            lint.add("own code", "sends to ntfy itself: du_notify.py does that" + (", and it's here" if "du_notify.py" in names else ""), f)


# ---------------------------------------------------------------- the running app
def get(url: str, cookie=""):
    req = urllib.request.Request(url, headers={"User-Agent": "du-lint", **({"Cookie": cookie} if cookie else {})})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.headers


def headers(lint: Lint, base: str, pages: list[str], cookie: str, files: list[str], fresh=False):
    for page in pages:
        try:
            code, h = get(base + page, cookie)
        except OSError as e:
            lint.add("running", f"{page} didn't answer: {e}")
            continue
        if code >= 400 and not (fresh and code == 503):       # new, with no password set yet: still a page of its own
            lint.add("running", f"{page} answered {code}")
            continue
        csp = h.get("Content-Security-Policy", "")
        for ok, what in ((csp, "Content-Security-Policy"),
                         ("frame-ancestors" in csp or h.get("X-Frame-Options"), "X-Frame-Options or frame-ancestors"),
                         (h.get("X-Content-Type-Options") == "nosniff", "X-Content-Type-Options: nosniff"),
                         (h.get("Referrer-Policy"), "Referrer-Policy"),
                         (re.search("no-store|private", h.get("Cache-Control", "")), "Cache-Control: no-store or private")):
            if not ok:
                lint.add("missing header", f"{page} has no {what}")
    static = next((f.split("/static/", 1)[1] for f in files if f.endswith("/uniform.css") and "/static/" in f), None)
    if static:
        code, h = get(f"{base}/static/{static}")
        if code == 200 and "no-cache" not in h.get("Cache-Control", ""):
            lint.add("missing header", f"/static/{static} has no Cache-Control: no-cache")


WIDTH = """
const { chromium } = require('playwright');
(async () => {
  const [base, width, cookie, ...pages] = process.argv.slice(2);
  const b = await chromium.launch(process.getuid && process.getuid() === 0 ? { args: ['--no-sandbox'] } : {});
  const p = await b.newPage({ viewport: { width: +width, height: 740 }, isMobile: true, hasTouch: true });
  if (cookie) await p.setExtraHTTPHeaders({ Cookie: cookie });
  const out = [];
  for (const page of pages) {
    await p.goto(base + page, { waitUntil: 'load', timeout: 20000 });
    await p.waitForTimeout(300);
    out.push([page, ...await p.evaluate(limit => {
      const w = document.documentElement.clientWidth, wide = document.documentElement.scrollWidth;
      const scrolls = e => { for (e = e.parentElement; e && e !== document.body; e = e.parentElement)
        if (getComputedStyle(e).overflowX !== 'visible') return true; return false; };
      const el = [...document.body.querySelectorAll('*')].find(e => e.getBoundingClientRect().right > limit + 1 && !scrolls(e));
      return [Math.max(wide, innerWidth), w, el ? el.tagName.toLowerCase() + (el.classList.length ? '.' + [...el.classList].join('.') : '') : ''];
    }, +width)]);
  }
  console.log(JSON.stringify(out));
  await b.close();
})().catch(e => { console.error(String(e.message || e).split('\\n')[0]); process.exit(1); });
"""


def phone(lint: Lint, base: str, pages: list[str], cookie: str):
    if not shutil.which("node"):
        return lint.skip("phone width", "needs node and playwright")
    with tempfile.TemporaryDirectory(prefix="du-lint-") as tmp:
        script = Path(tmp) / "width.js"
        script.write_text(WIDTH, encoding="utf-8")
        p = subprocess.run(["node", str(script), base, str(PHONE), cookie, *pages], capture_output=True, text=True, timeout=120)
    if p.returncode:
        return lint.skip("phone width", (p.stderr.strip().splitlines() or ["the browser didn't run"])[-1])
    for page, wide, _, what in json.loads(p.stdout.strip().splitlines()[-1]):
        if wide > PHONE + 1:
            lint.add("phone width", f"{page} is {wide}px wide on a {PHONE}px phone{f': {what}' if what else ''}")


# ---------------------------------------------------------------- a clean install that starts
class Started:
    """The app's committed code, installed in a temp folder and started on a spare port with nothing set up."""
    def __init__(self, lint: Lint, extra: list[str]):
        self.lint, self.extra, self.proc, self.url = lint, extra, None, ""
        self.tmp = Path(tempfile.mkdtemp(prefix="du-lint-"))

    def __enter__(self):
        lint, code, venv = self.lint, self.tmp / "app", self.tmp / "venv"
        if not (lint.repo / "wsgi.py").exists():
            lint.skip("clean install", "no wsgi.py")
            return self
        if not (lint.repo / "requirements.txt").exists():
            lint.skip("clean install", "no requirements.txt: its libraries come from apt on its host")
            return self
        code.mkdir()
        tar = subprocess.run(["git", "-C", str(lint.repo), "archive", "HEAD"], capture_output=True, check=True).stdout
        subprocess.run(["tar", "x", "-C", str(code)], input=tar, check=True)
        subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
        p = subprocess.run([str(venv / "bin/pip"), "install", "-q", "--disable-pip-version-check", "-r",
                            str(code / "requirements.txt"), "gunicorn"], capture_output=True, text=True, cwd=code)
        if p.returncode:
            lint.add("clean install", "pip install failed: " + (p.stderr.strip().splitlines() or ["?"])[-1])
            return self
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        # None of this shell's own settings or keys: only an empty data folder.
        env = {"PATH": f"{venv / 'bin'}:/usr/local/bin:/usr/bin:/bin", "HOME": str(self.tmp), "LANG": "C.UTF-8"}
        for f in git(lint.repo, "ls-files", "*.py").splitlines():
            for n in re.findall(r"environ(?:\.get\(|\[)\s*[\"']([A-Z][A-Z0-9_]*_DATA(?:_DIR)?)[\"']", text(lint.repo / f)):
                env[n] = str(self.tmp / "data")
        env.update(e.split("=", 1) for e in self.extra)
        (self.tmp / "data").mkdir()
        log = open(self.tmp / "log", "w")
        self.proc = subprocess.Popen([str(venv / "bin/gunicorn"), "--workers", "1", "--threads", "8", "--bind",
                                      f"127.0.0.1:{port}", "wsgi:app"], cwd=code, env=env, stdout=log, stderr=log,
                                     start_new_session=True)
        last = "no answer"
        for _ in range(60):
            if self.proc.poll() is not None:
                break
            try:
                last = get(f"http://127.0.0.1:{port}/healthz")[0]
                if last == 200:
                    self.url = f"http://127.0.0.1:{port}"
                    return self
            except OSError:
                pass
            time.sleep(0.5)
        tail = [x for x in (self.tmp / "log").read_text().splitlines() if re.match(r"\w*(Error|Exception)\b", x)]
        lint.add("clean install", "it doesn't start with an empty data folder: " + (tail[-1] if tail else f"/healthz: {last}"))
        return self

    def __exit__(self, *_):
        if self.proc and self.proc.poll() is None:
            os.killpg(self.proc.pid, signal.SIGTERM)
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                os.killpg(self.proc.pid, signal.SIGKILL)
        shutil.rmtree(self.tmp, ignore_errors=True)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(usage=__doc__, add_help=False)
    ap.add_argument("repo", type=Path)
    where = ap.add_mutually_exclusive_group()
    where.add_argument("--start", action="store_true")
    where.add_argument("--url")
    ap.add_argument("--page", action="append", default=[])
    ap.add_argument("--env", action="append", default=[])
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if not (a.repo / ".git").exists():
        sys.exit(f"{a.repo} isn't a git checkout.")
    lint = Lint(a.repo.resolve())
    files = [f for f in git(lint.repo, "ls-files").splitlines() if (lint.repo / f).is_file()]
    ours = copies(lint, files)
    colours(lint, files, ours)
    twice(lint, files, ours)
    no_request(lint, files)
    own_code(lint, files, ours)
    pages, cookie = ["/login", *a.page], os.environ.get("DU_LINT_COOKIE", "")

    def running(base, fresh=False):
        headers(lint, base, pages, cookie, files, fresh)
        phone(lint, base, pages, cookie)

    if a.start:
        with Started(lint, a.env) as app:
            if app.url:
                running(app.url, fresh=True)
    elif a.url:
        running(a.url.rstrip("/"))
    if a.json:
        print(json.dumps({"app": lint.repo.name, "problems": lint.problems, "skipped": lint.skipped}, indent=1))
    else:
        for p in lint.problems:
            at = f"{p['file']}{':' + str(p['line']) if p['line'] else ''}: " if p["file"] else ""
            print(f"{p['check']}: {at}{p['message']}")
        for s in lint.skipped:
            print(f"(skipped) {s['check']}: {s['message']}")
        print(f"{lint.repo.name}: {len(lint.problems)} problem{'' if len(lint.problems) == 1 else 's'}.")
    return 1 if lint.problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
