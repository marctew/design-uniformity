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
    colours(lint, files, copies(lint, files))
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
