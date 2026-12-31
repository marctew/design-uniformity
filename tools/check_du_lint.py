#!/usr/bin/env python3
"""Checks for du_lint.py, on a small pretend app with one of each fault planted in it.

  python3 tools/check_du_lint.py       installs Flask from PyPI in a temp folder. Phone width needs node and playwright
"""
import json
import shutil
import re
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

    jobs = '''import threading
from . import app
from .links import page

def start():
    def every_hour():
        while True:
            hourly()
    threading.Thread(target=every_hour, daemon=True).start()

def hourly():
    with app.%s():
        print(page(3))
'''
    links = "from flask import url_for\n\n\ndef page(n):\n    return url_for('login', n=n)\n"
    job = {"app/links.py": links, "app/jobs.py": jobs % "app_context"}
    r = lint(tmp, "background", job)["problems"]
    check("a page link made in a background thread, two files away", len(r) == 1 and r[0]["check"] == "no request" and r[0]["file"] == "app/links.py"
          and r[0]["line"] == 5 and "every_hour → hourly → page" in r[0]["message"], r)
    for name, change in (("is fine with a request made for it", {"app/jobs.py": jobs % "test_request_context"}),
                         ("is fine where links work anywhere", {"app/config.py": "SERVER_NAME = 'x.example'\n"}),
                         ("is fine if the code asks first", {"app/links.py": links.replace("    return", "    from flask import has_request_context\n    return has_request_context() and")}),
                         ("is fine in a page", {"app/jobs.py": "from .links import page\n\n\ndef view():\n    return page(3)\n"})):
        r = lint(tmp, name.replace(" ", "-"), {**job, **change})["problems"]
        check(name, r == [], r)
    mail = {"app/templates/mail.html": "<p>{{ url_for('login') }}</p>\n", "app/templates/plain.html": "<p>Hello</p>\n",
            "app/links.py": "from flask import render_template\n\n\ndef page(n):\n    return render_template('%s')\n", "app/jobs.py": jobs % "app_context"}
    for t, bad in (("mail.html", 1), ("plain.html", 0)):
        r = lint(tmp, t[:-5], {**mail, "app/links.py": mail["app/links.py"] % t})["problems"]
        check(f"a template with{'' if bad else 'out'} a link in it", len(r) == bad and all(t in x["message"] for x in r), r)

    page = GOOD["app/templates/login.html"]
    tag = '<script type="module" src="{{ url_for(\'static\', filename=\'%s\') }}"></script>\n'
    js = {"app/static/app.js": "export const post = 1;\n", "app/static/lib.js": "export const post = 1;\n"}
    for name, src, change, n in (("a page's script imported by another", "app.js", 'import { x } from "./app.js";\n', 1),
                                 ("what they share in lib.js", "lib.js", 'import { x } from "./app.js";\n', 0),
                                 ("in a comment", "app.js", '// import { x } from "./app.js";\n', 0)):
        r = lint(tmp, "twice-" + name.replace(" ", "-").replace("'", ""), {**js, "app/templates/login.html": page + tag % (src if n or "comment" in name else "other.js"),
                                                                      "app/static/other.js": change})["problems"]
        check(name + (": runs twice" if n else ": fine"), len(r) == n and all(x["check"] == "runs twice" and x["file"] == "app/static/other.js" for x in r), r)
    versioned, module = tag % "app.js", ' type="module"'
    for name, tags, n in (("loaded by its plain address", versioned.replace("app.js'", "app.js', v=none"), 0),
                          ("a plain address written out", '<script type="module" src="/static/app.js"></script>\n', 0),
                          ("a plain address with ?v= written out", '<script type="module" src="/static/app.js?v=2"></script>\n', 1),
                          ("one page of two loading it with ?v=", versioned + versioned.replace("app.js'", "app.js', v=none"), 1),
                          ("the plain address, but not as a module", versioned.replace("app.js'", "app.js', v=none").replace(module, ""), 1)):
        r = lint(tmp, "plain-" + re.sub(r"\W+", "-", name), {**js, "app/templates/login.html": page + tags, "app/static/other.js": 'import { x } from "./app.js";\n'})["problems"]
        check(name + (": runs twice" if n else ": fine"), len(r) == n and all(x["check"] == "runs twice" and "v=none" in x["message"] for x in r), r)

    for name, body, n in (("its own ntfy code", 'import requests\n# ntfy\nrequests.post("x", json={"topic": "a"})\n', 1),
                          ("using du_notify", "from .du_notify import send\nsend('ntfy', 'a', 'b', 'c')\n", 0),
                          ("its own MQTT code", "def go():\n    import paho.mqtt.client as m\n", 1),
                          ("MQTT code with a reason", "import paho.mqtt.client as m    # du-ok: async\n", 0)):
        r = lint(tmp, "own-" + name.replace(" ", "-"), {"app/push.py": body})["problems"]
        check(name + ("" if n else ": fine"), len(r) == n and all(x["check"] == "own code" for x in r), r)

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
