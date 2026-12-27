#!/usr/bin/env python3
"""Checks for du_lint.py, on a small pretend app with one of each fault planted in it.

  python3 tools/check_du_lint.py       installs Flask from PyPI in a temp folder. Phone width needs node and playwright
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
passed = failed = 0

GOOD = {
    ".gitignore": "__pycache__/\n",
    "requirements.txt": "flask\n",
    "wsgi.py": "from app import app\n",
    "app/__init__.py": '''import os
from flask import Flask, render_template, request
app = Flask(__name__)
open(os.path.join(os.environ.get("GOOD_DATA", "/var/lib/good"), "db"), "a").close()

@app.after_request
def headers(r):
    r.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'; style-src 'self' 'unsafe-inline'"
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "same-origin"
    r.headers["Cache-Control"] = "no-cache" if request.endpoint == "static" else "no-store"
    return r

@app.get("/healthz")
def healthz():
    return {"ok": True}

@app.get("/login")
def login():
    return render_template("login.html")
''',
    "app/templates/login.html": '<!doctype html><meta name="viewport" content="width=device-width"><meta name="theme-color" content="#123456">'
                                '<link rel="stylesheet" href="/static/design/uniform.css"><a href="#add">Add</a>\n'
                                '<div class="scroll-x"><div style="width:900px">a wide table that scrolls by itself</div></div>\n',
    "app/static/app.css": ":root { --mine: 1 2 3; }\n#add { color: rgb(var(--mine)); }\n.mine { background: rgb(var(--accent) / 0.2); }\n"
                          "/* #abcdef in a comment */\n.plex { color: #e5a00d; }   /* du-ok: Plex's own gold */\n",
    "app/static/design/uniform.css": (ROOT / "css/uniform.css").read_text(encoding="utf-8"),
}


def check(name, ok, detail=""):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print(f"  {'ok  ' if ok else 'FAIL'} {name}{'' if ok else f' {detail}'}")


def lint(tmp: Path, name: str, changes: dict, *args) -> dict:
    d = tmp / name
    for f, body in {**GOOD, **changes}.items():
        (d / f).parent.mkdir(parents=True, exist_ok=True)
        (d / f).write_text(body, encoding="utf-8")
    for a in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"]):
        subprocess.run(["git", *a], cwd=d, check=True, capture_output=True)
    p = subprocess.run([sys.executable, str(HERE / "du_lint.py"), str(d), "--json", *args], capture_output=True, text=True)
    if p.returncode not in (0, 1) or not p.stdout:
        return {"problems": [{"check": "crashed", "message": p.stderr, "file": "", "line": 0}], "skipped": []}
    out = json.loads(p.stdout)
    out["code"] = p.returncode
    return out


def main():
    tmp = Path(tempfile.mkdtemp(prefix="du-lint-check-"))
    good_py = GOOD["app/__init__.py"]

    print("The code")
    r = lint(tmp, "good", {})
    check("a good app has no problems", r["problems"] == [] and r["code"] == 0, r)
    css = GOOD["app/static/app.css"]
    for name, change, kind, words, line in (
            ("a colour that doesn't exist", {"app/static/app.css": css + ".x { color: rgb(var(--sucess)); }\n"}, "colour name", "--sucess", 6),
            ("a token used without rgb()", {"app/static/app.css": css + ".x { color: var(--accent); }\n"}, "colour name", "rgb(var(--accent))", 6),
            ("a stray hex in CSS", {"app/static/app.css": css + ".x { border: 1px solid #ab12cd; }\n"}, "stray colour", "#ab12cd", 6),
            ("a stray hex in a page", {"app/templates/a.html": '\n<p style="color:#ab12cd">x</p>\n'}, "stray colour", "#ab12cd", 2),
            ("a stray hex in a script", {"app/static/a.js": 'ctx.fillStyle = "#ab12cd";\n'}, "stray colour", "#ab12cd", 1),
            ("a shared class redefined", {"app/static/app.css": css + ".card { padding: 0; }\n"}, "copied part", ".card", 6),
            ("a shared file edited", {"app/static/design/uniform.css": GOOD["app/static/design/uniform.css"] + "\n.x {}\n"},
             "copied part", "changed in the app", 0)):
        r = lint(tmp, name.replace(" ", "-").replace("'", ""), change)
        p = r["problems"]
        check(name, len(p) == 1 and p[0]["check"] == kind and words in p[0]["message"] and p[0]["line"] == line and r["code"] == 1, p)
    shallow = subprocess.run(["git", "log", "--format=%h", "--", "css/uniform.css"], cwd=ROOT, capture_output=True, text=True).stdout.split()
    if len(shallow) > 1:
        old = subprocess.run(["git", "show", f"{shallow[-1]}:css/uniform.css"], cwd=ROOT, capture_output=True, check=True).stdout.decode()
        r = lint(tmp, "old", {"app/static/design/uniform.css": old})
        check("an old copy", len(r["problems"]) == 1 and "old copy" in r["problems"][0]["message"], r)

    print("A clean install")
    r = lint(tmp, "starts", {}, "--start")
    width = not any(s["check"] == "phone width" for s in r["skipped"])
    check("a good app installs, starts and passes", r["problems"] == [], r)
    if not width:
        print("  skip phone width:", r["skipped"])
    r = lint(tmp, "needs-more", {"requirements.txt": "gunicorn\n"}, "--start")
    check("a library missing from requirements.txt", [p["check"] for p in r["problems"]] == ["clean install"]
          and "flask" in r["problems"][0]["message"], r)
    bad = good_py.replace("@app.after_request\n", "")
    r = lint(tmp, "bare", {"app/__init__.py": bad, "app/templates/login.html":
                           '<!doctype html><meta name="viewport" content="width=device-width"><div class="too-wide" style="width:600px">x</div>\n'}, "--start")
    said = " ".join(p["message"] for p in r["problems"])
    for w in ("Content-Security-Policy", "X-Frame-Options", "nosniff", "Referrer-Policy", "no-store or private"):
        check(f"no headers: says {w}", w in said, r)
    if width:
        check("too wide for a phone: says what", "div.too-wide" in said, r)
    shutil.rmtree(tmp)
    print(f"\n{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
