#!/usr/bin/env python3
"""Checks for release.py: two signed releases, `next`, the look at the apps that go first, and promoting.

  python3 tools/check_release.py

Works on a copy of this folder in a temp dir, with a bare repo as GitHub, a throwaway key and two pretend apps
on 127.0.0.1. Nothing here reaches GitHub, a real app or the real key.
"""
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print(f"  {'ok  ' if ok else 'FAIL'} {name}{'' if ok else f' {detail}'}")


class App(http.server.BaseHTTPRequestHandler):
    """A pretend app: /healthz, a sign-in page, and the design files of whatever version it's on."""
    files, health, sign_in = {}, 200, "refuses"

    def answer(self, code, body=b"", **headers):
        self.send_response(code)
        for k, v in headers.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/healthz":
            return self.answer(App.health)
        if self.path == "/login":
            if App.sign_in == "broken":
                return self.answer(500)
            return self.answer(200, b'<form action="/search"><input name="q"></form><form method="post" action="/login">'
                                    b'<input type="hidden" name="csrf_token" value="t1"><input type="password" name="password"></form>')
        if self.path == "/":
            return self.answer(200, b"home")
        body = App.files.get(self.path)
        return self.answer(200, body) if body is not None else self.answer(404)

    def do_POST(self):
        sent = urllib.parse.parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
        if App.sign_in == "lets anyone in":
            return self.answer(302, Location="/")
        if App.sign_in == "crashes" or sent.get("csrf_token") != ["t1"] or not sent.get("password"):
            return self.answer(500)
        return self.answer(401)

    def log_message(self, *a):
        pass


def main():
    tmp = Path(tempfile.mkdtemp(prefix="du-release-"))
    repo, remote, key = tmp / "repo", tmp / "remote.git", tmp / "key"
    env = {**os.environ, "DU_SIGN_KEY": str(key), "GIT_CONFIG_GLOBAL": str(tmp / "gitconfig"), "GIT_CONFIG_NOSYSTEM": "1"}
    (tmp / "gitconfig").write_text("[user]\nname = t\nemail = t@t\n[init]\ndefaultBranch = main\n[commit]\ngpgsign = false\n")
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(tmp / "other")], check=True)
    shutil.copytree(ROOT, repo, ignore=shutil.ignore_patterns(".git", "__pycache__", ".claude"))
    for n in ("MANIFEST.sha256", "MANIFEST.sha256.sig"):
        (repo / n).unlink(missing_ok=True)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), App)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    (repo / "tools/try_first.json").write_text(json.dumps(
        [{"name": n, "url": f"http://127.0.0.1:{srv.server_port}", "files": {"css/uniform.css": "/static/uniform.css"}}
         for n in ("One", "Two")]))

    def g(*args, cwd=repo):
        return subprocess.run(["git", *args], cwd=cwd, env=env, text=True, capture_output=True, check=True).stdout.strip()

    def release(*args, say="", **more):
        p = subprocess.run([sys.executable, "tools/release.py", *args], cwd=repo, env={**env, **more}, input=say,
                           text=True, capture_output=True)
        return p.returncode, p.stdout + p.stderr

    def edit(name, text):
        with open(repo / name, "a") as f:
            f.write(text)

    def on(tag):                                  # the pretend apps now run `tag`
        App.files = {"/static/uniform.css": subprocess.run(["git", "show", f"{tag}:css/uniform.css"], cwd=repo,
                                                           capture_output=True, check=True).stdout}

    at = lambda name: g("rev-parse", f"{name}^{{commit}}", cwd=remote)
    g("init", "-q", "--bare", str(remote), cwd=tmp)
    g("init", "-q")
    g("add", "-A")
    g("commit", "-q", "-m", "start")
    g("remote", "add", "origin", str(remote))
    g("push", "-q", "-u", "origin", "main")

    print("Signing")
    head = g("rev-parse", "HEAD")
    code, out = release("2.0", say="n\n")
    check("no means no", code and "Not signed" in out and not g("tag", "-l"), out)
    check("and nothing was pushed", at("main") == head)
    prepared = g("rev-parse", "HEAD")
    code, out = release("2.0", say=".y\n")
    check("run again after a no: it asks again, with nothing to prepare",
          code and "Not signed" in out and "already prepared" in out and "failed" not in out, out)
    check("and there's no second commit", g("rev-parse", "HEAD") == prepared)
    edit("css/uniform.css", "\n/* found while reading it */\n")
    code, out = release("2.0", say="n\n")
    check("changed something first: it's prepared again", code and "Not signed" in out
          and g("rev-parse", "HEAD") != prepared and not g("status", "--porcelain"), out)
    code, out = release("sign", "2.0", say="y\n")
    check("signs what was prepared", code == 0 and "Released v2.0" in out, out)
    check("tag and branch pushed", at("v2.0") == at("main") == g("rev-parse", "HEAD"))
    edit("css/uniform.css", "\n/* 2.1 */\n")
    code, out = release("2.1", say="y\n")
    check("a second signed release", code == 0, out)
    check("the signature isn't in the manifest", "MANIFEST" not in (repo / "MANIFEST.sha256").read_text())
    check("shows what changed since the last", "Changed since v2.0" in out and "css/uniform.css" in out, out)
    check("an existing version is refused", release("2.1")[0] and release("sign", "2.1")[0])
    check("a version that isn't one is refused", release("2.1.1.1")[0] and release("next", "v2.1")[0])

    import du_sync
    du_sync.SIGNERS, du_sync.REQUIRE = tmp / "etc/allowed_signers", tmp / "etc/require_signature"
    (tmp / "etc").mkdir(mode=0o755)
    du_sync.SIGNERS.write_text(release("signers")[1])
    os.chmod(du_sync.SIGNERS, 0o644)
    du_sync.REQUIRE.touch()
    if os.geteuid() == 0:
        for tag in ("v2.0", "v2.1"):              # as GitHub packs a tag, and as a host with the flag set reads it
            into = tmp / f"unpack-{tag}"
            into.mkdir()
            blob = subprocess.run(["git", "archive", "--format=tar.gz", "--prefix=du/", tag], cwd=remote,
                                  capture_output=True, check=True).stdout
            check(f"the updater accepts {tag}", du_sync.unpack(blob, into)[1]["_signature"] == "good")
    else:
        print("  skip the updater's side (needs root)")

    print("Changed after it was prepared")
    edit("css/uniform.css", "\n/* 2.2 */\n")
    release("prepare", "2.2")
    edit("css/uniform.css", "\n/* slipped in */\n")
    code, out = release("sign", "2.2", say="y\n")
    check("uncommitted: refused", code and "uncommitted" in out, out)
    g("commit", "-qam", "slipped in")
    code, out = release("sign", "2.2", say="y\n")
    check("committed: refused", code and "doesn't match" in out, out)
    code, out = release("2.2", say="y\n")
    check("prepared again: fine", code == 0, out)

    print("next, then stable")
    on("v2.0")
    code, out = release("promote", "2.1")
    check("promote before next: refused", code and "hasn't been tried" in out, out)
    code, out = release("next", "2.1")
    check("next moves", code == 0 and at("next") == at("v2.1"), out)
    code, out = release("promote", "2.1")
    check("apps still on v2.0: refused", code and "hasn't updated yet" in out and "Not promoted" in out, out)
    on("v2.1")
    for name, value, words in (("health", 503, "/healthz answered 503"), ("sign_in", "broken", "sign-in page is broken"),
                               ("sign_in", "crashes", "HTTP 500"), ("sign_in", "lets anyone in", "should be refused")):
        was = getattr(App, name)
        setattr(App, name, value)
        code, out = release("promote", "2.1")
        check(f"{name} {value}: refused", code and words in out, out)
        setattr(App, name, was)
    check("stable never moved", "stable" not in g("tag", "-l", cwd=remote))
    code, out = release("promote", "2.1")
    check("healthy: promoted", code == 0 and at("stable") == at("v2.1"), out)
    code, out = release("next", "2.0")
    check("backwards: refused", code and "already v2.1" in out, out)
    edit("DESIGN-SPEC.md", "\nJust words.\n")
    release("2.3", say="y\n")
    release("next", "2.3")
    on("v2.3")
    code, out = release("promote", "2.3")
    check("v2.3 over v2.1: the change shows, so it goes out", code == 0, out)
    edit("DESIGN-SPEC.md", "\nMore words.\n")
    release("2.4", say="y\n")
    release("next", "2.4")
    code, out = release("promote", "2.4")
    check("only words changed: not promoted without an answer", code and "Can't tell" in out, out)

    print("Somebody else's release")
    edit("css/uniform.css", "\n/* 2.5 */\n")
    release("2.5", say="y\n", DU_SIGN_KEY=str(tmp / "other"))
    code, out = release("next", "2.5")
    check("another key: refused", code and "isn't signed with this PC's key" in out, out)
    g("tag", "-a", "v2.6", "-m", "x", "v2.4^{}")
    g("push", "-q", "origin", "v2.6")
    code, out = release("next", "2.6")
    check("a tag moved onto another version: refused", code and "holds v2.4" in out, out)

    srv.shutdown()
    shutil.rmtree(tmp)
    print(f"\n{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
