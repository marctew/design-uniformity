#!/usr/bin/env python3
"""Checks for du_sync.py and du_flask.py against fake releases and a throwaway git repo. Linux, as root.

  sudo python3 tools/check_du_sync.py

Builds releases v1.0 and v1.1 from this folder into a temp dir, served as file:// URLs, so nothing
touches GitHub or a real app. The "app" is a git repo owned by a normal user with a bare remote,
and its health URL is a tiny HTTP server that can be told to fail.
"""
import hashlib
import http.server
import io
import json
import os
import pwd
import subprocess
import sys
import tarfile
import tempfile
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import du_sync  # noqa: E402

OWNER = os.environ.get("DU_TEST_USER") or next(
    p.pw_name for p in pwd.getpwall() if 1000 <= p.pw_uid < 60000)
GROUP = pwd.getpwnam(OWNER).pw_gid
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  ok   {name}")
    else:
        failed += 1
        print(f"  FAIL {name} {detail}")



def make_release(out: Path, version: str, tweak: str = "", spec: str = "", key=None, name="", drop=()):
    """`tweak` changes uniform.css, `spec` DESIGN-SPEC.md. `key` signs it. `name`: the ref it's served as."""
    files = {}
    for p in ROOT.rglob("*"):
        rel = p.relative_to(ROOT).as_posix()
        if p.is_file() and not rel.startswith((".git/", "__pycache__")) and "/__pycache__/" not in rel \
                and rel not in ("MANIFEST.sha256", "MANIFEST.sha256.sig", "version.json", *drop):
            files[rel] = p.read_bytes()
    files["css/uniform.css"] += tweak.encode()
    files["DESIGN-SPEC.md"] += spec.encode()
    files["version.json"] = json.dumps({"version": version, "date": "2026-11-04"}).encode()
    files["MANIFEST.sha256"] = "".join(
        f"{hashlib.sha256(d).hexdigest()}  {n}\n" for n, d in sorted(files.items())).encode()
    if key:
        with tempfile.TemporaryDirectory() as tmp:
            m = Path(tmp) / "m"
            m.write_bytes(files["MANIFEST.sha256"])
            subprocess.run(["ssh-keygen", "-q", "-Y", "sign", "-f", str(key), "-n", "design-uniformity", str(m)],
                           check=True, capture_output=True)
            files["MANIFEST.sha256.sig"] = Path(f"{m}.sig").read_bytes()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for n, d in files.items():
            ti = tarfile.TarInfo(f"design-uniformity-{version}/{n}")
            ti.size = len(d)
            tar.addfile(ti, io.BytesIO(d))
    (out / f"{name or 'v' + version}.tar.gz").write_bytes(buf.getvalue())


class Health(http.server.BaseHTTPRequestHandler):
    status = 200

    def do_GET(self):
        self.send_response(Health.status)
        self.end_headers()

    def log_message(self, *a):
        pass


class Control(http.server.BaseHTTPRequestHandler):
    """A Control Room: keeps what it's told, and says what it's been given to say."""
    say, code, heard = {}, 200, []

    def do_POST(self):
        Control.heard.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
        self.send_response(Control.code)
        if Control.code == 302:
            self.send_header("Location", "/elsewhere")
        self.end_headers()
        self.wfile.write(Control.say if isinstance(Control.say, bytes) else json.dumps(Control.say).encode())

    def log_message(self, *a):
        pass


def sh(cmd, cwd=None, user=None):
    return du_sync.run(cmd, cwd=cwd, user=user)


def main():
    if os.geteuid():
        sys.exit("Run as root (it creates files as another user, like the real thing).")
    tmp = Path(tempfile.mkdtemp(prefix="du-check-"))
    os.chmod(tmp, 0o755)
    du_sync.RECORD_DIR = tmp / "record"           # never the real ones on the machine running this
    du_sync.INSTALL_DIR = tmp / "opt"
    du_sync.SETTLE, du_sync.POLL, du_sync.RETRY = 0, 0.2, 0.1      # the health server here answers at once
    du_sync.SIGNERS, du_sync.REQUIRE = tmp / "etc/allowed_signers", tmp / "etc/require_signature"
    du_sync.CONTROL = tmp / "etc/control"
    (tmp / "opt").mkdir()
    (tmp / "opt/du_sync.py").write_text("# the updater before\n")
    (tmp / "etc").mkdir(mode=0o755)
    rel = tmp / "releases"
    rel.mkdir()
    make_release(rel, "1.0")
    make_release(rel, "1.1", tweak="\n/* 1.1 */\n")
    import shutil
    shutil.copy(rel / "v1.1.tar.gz", rel / "stable.tar.gz")   # "stable" points at 1.1

    remote, app = tmp / "remote.git", tmp / "app"
    for d in (remote, app):
        d.mkdir()
        shutil.chown(d, OWNER, GROUP)
    sh(["git", "init", "-q", "--bare", "-b", "main", str(remote)], user=OWNER)
    sh(["git", "init", "-q", "-b", "main"], cwd=app, user=OWNER)
    (app / "app.py").write_text("print('app')\n")
    shutil.chown(app / "app.py", OWNER, GROUP)
    g = lambda *a: sh(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=app, user=OWNER)
    g("add", "-A")
    g("commit", "-q", "-m", "init")
    g("remote", "add", "origin", str(remote))
    g("push", "-q", "-u", "origin", "main")

    srv = http.server.HTTPServer(("127.0.0.1", 0), Health)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    state_dir = tmp / "state"
    cfg_path = tmp / "testapp.toml"
    cfg_path.write_text(f'''app = "Test app"
repo = "{app}"
state_dir = "{state_dir}"
channel = "v1.0"
source = "file://{rel}/{{ref}}.tar.gz"
deploy = "touch {tmp}/deployed"
health = "http://127.0.0.1:{srv.server_port}/"
[files]
"css/uniform.css" = "static/design/uniform.css"
"js/design-card.js" = "static/design/design-card.js"
"glyphs/svg/" = "static/design/glyphs/"
"tools/du_flask.py" = "du_flask.py"
"DESIGN-SPEC.md" = "docs/DESIGN-SPEC.md"
''')

    def go(action="run"):
        return du_sync.main(["du_sync.py", action, str(cfg_path)])

    def status():
        return json.loads((state_dir / "status.json").read_text())

    def log():
        return g("log", "--format=%s").stdout.splitlines()

    print("First install of v1.0")
    check("returns 0", go() == 0)
    st = status()
    check("installed v1.0", st.get("installed") == "v1.0", st)
    check("result updated", st.get("result") == "updated", st)
    check("files copied", (app / "static/design/uniform.css").exists() and (app / "static/design/glyphs/home.svg").exists())
    check("files owned by the repo owner", pwd.getpwuid((app / "static/design/uniform.css").stat().st_uid).pw_name == OWNER)
    check("committed", log()[0] == "Update Design Uniformity to v1.0", log())
    check("pushed", sh(["git", "log", "-1", "--format=%s"], cwd=remote, user=OWNER).stdout.strip() == "Update Design Uniformity to v1.0")
    check("deployed", (tmp / "deployed").exists())
    check("not busy after", st.get("busy") is False)

    print("Run again with nothing new")
    (tmp / "deployed").unlink()
    go()
    check("up to date", status().get("result") == "ok" and status().get("message") == "Up to date.", status())
    check("no new commit", len(log()) == 2)
    check("no deploy", not (tmp / "deployed").exists())

    print("Uncommitted changes block an update")
    cfg_path.write_text(cfg_path.read_text().replace('channel = "v1.0"', 'channel = "stable"'))
    (app / "app.py").write_text("print('edited')\n")
    check("returns 1", go() == 1)
    st = status()
    check("blocked", st.get("result") == "blocked" and "app.py" in st.get("message", ""), st)
    check("still v1.0", st.get("installed") == "v1.0")
    check("available says v1.1", st.get("available") == "v1.1", st)
    g("checkout", "--", "app.py")

    print("A failing deploy puts v1.0 back")
    Health.status = 503
    du_sync.HEALTH_WAIT = 1
    check("returns 1", go() == 1)
    st = status()
    check("rolled_back", st.get("result") == "rolled_back", st)
    check("still v1.0", st.get("installed") == "v1.0", st)
    check("file restored", "/* 1.1 */" not in (app / "static/design/uniform.css").read_text())
    check("revert committed", log()[0].startswith("Put Design Uniformity back to v1.0"), log()[:3])
    check("repo clean after", not du_sync.dirty(du_sync.load_config(str(cfg_path))))
    Health.status = 200

    print("Update to v1.1 (stable)")
    check("returns 0", go() == 0)
    st = status()
    check("installed v1.1", st.get("installed") == "v1.1", st)
    check("previous v1.0", st.get("previous") == "v1.0", st)
    check("file is 1.1", "/* 1.1 */" in (app / "static/design/uniform.css").read_text())

    print("Flask adapter")
    try:
        import flask
    except ImportError:
        flask = None
    if flask is None:
        print("  skip Flask isn't installed here")
    else:
        sys.path.insert(0, str(app))
        import du_flask
        fa = flask.Flask("t")
        du_flask.init_design(fa, state_dir)
        c = fa.test_client()
        s = c.get("/api/design/status").get_json()
        check("status shows v1.1", s["version"] == "v1.1" and s["tone"] == "success" and s["can_rollback"], s)
        check("dates in spec format", s["date"] == "4 Nov 2026", s["date"])
        check("form POST refused", c.post("/api/design/check", data={"x": 1}).status_code == 415)

        sd = Path(tempfile.mkdtemp())
        (sd / "design").mkdir()
        (sd / "design/uniform.css").write_text("/* x */")
        os.utime(sd / "design/uniform.css", (1700000000, 1700000000))
        sa = flask.Flask("s", static_folder=str(sd), static_url_path="/static")
        du_flask.init_design(sa, state_dir)
        du_flask.version_static_links(sa)                                   # twice: still one hook
        with sa.test_request_context():
            u = flask.url_for("static", filename="design/uniform.css")
            check("static link versioned", u == "/static/design/uniform.css?v=1700000000", u)
            u = flask.url_for("static", filename="design/uniform.css", v="2")
            check("an explicit v= kept", u == "/static/design/uniform.css?v=2", u)
            u = flask.url_for("static", filename="missing.css")
            check("missing file: plain link", u == "/static/missing.css", u)
        sa = flask.Flask("o", static_folder=str(sd), static_url_path="/static")
        du_flask.init_design(sa, state_dir, version_static=False)
        with sa.test_request_context():
            u = flask.url_for("static", filename="design/uniform.css")
            check("version_static=False: plain link", u == "/static/design/uniform.css", u)
        r = c.post("/api/design/auto", json={"enabled": False}).get_json()
        check("auto off saved", r["auto"] is False and json.loads((state_dir / "prefs.json").read_text())["auto"] is False)
        r = c.post("/api/design/rollback", json={}).get_json()
        check("rollback flag dropped", (state_dir / "rollback").exists() and r["busy"])

        print("The flag runs a rollback (as the path unit would)")
        check("returns 0", go("flagged") == 0)
        st = status()
        check("back on v1.0", st.get("installed") == "v1.0", st)
        check("previous now v1.1", st.get("previous") == "v1.1", st)
        check("auto turned off", st.get("auto") is False)
        check("flag cleared", not (state_dir / "rollback").exists())
        check("rollback committed", log()[0] == "Roll back Design Uniformity to v1.0", log()[:2])

        print("Nightly run with auto off only reports")
        check("returns 0", go("flagged") == 0)
        st = status()
        check("available, not installed", st.get("result") == "available" and st.get("installed") == "v1.0", st)

        print("Check now installs it anyway")
        c.post("/api/design/check", json={})
        go("flagged")
        check("installed v1.1", status().get("installed") == "v1.1", status())

    print("A failed push warns, and the warning goes once it's pushed by hand")
    g("remote", "set-url", "origin", str(tmp / "nowhere.git"))
    (app / "static/design/uniform.css").write_text("y")      # force it to want an update
    g("commit", "-q", "-am", "local edit")
    check("returns 0", go() == 0)
    st = status()
    check("warning set", "Couldn't push" in st.get("warning", ""), st)
    g("remote", "set-url", "origin", str(remote))
    g("push", "-q")                                           # as after a manual rebase and push
    check("returns 0", go() == 0)
    st = status()
    check("up to date", st.get("result") == "ok", st)
    check("warning cleared", "warning" not in st, st)

    print("A checkout behind GitHub is blocked, not diverged")
    other = tmp / "other"
    other.mkdir()
    shutil.chown(other, OWNER, GROUP)
    sh(["git", "clone", "-q", str(remote), str(other)], user=OWNER)
    (other / "app.py").write_text("print('newer')\n")
    sh(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-am", "newer app"], cwd=other, user=OWNER)
    sh(["git", "push", "-q"], cwd=other, user=OWNER)
    cfg_path.write_text(cfg_path.read_text().replace('channel = "stable"', 'channel = "v1.0"'))
    head = log()[0]
    check("returns 1", go() == 1)
    st = status()
    check("blocked", st.get("result") == "blocked" and "1 commit behind" in st.get("message", ""), st)
    check("nothing committed", log()[0] == head, log()[:2])
    check("app code not pulled", (app / "app.py").read_text() == "print('app')\n")
    g("pull", "-q", "--ff-only")                               # deployed, as update.sh --pull would
    check("returns 0 once deployed", go() == 0)
    st = status()
    check("installed v1.0", st.get("installed") == "v1.0", st)
    check("pushed", sh(["git", "log", "-1", "--format=%s"], cwd=remote, user=OWNER).stdout.strip()
          == "Update Design Uniformity to v1.0")
    check("no warning", "warning" not in st, st)
    cfg_path.write_text(cfg_path.read_text().replace('channel = "v1.0"', 'channel = "stable"'))

    print("A tampered release is refused")
    bad = rel / "stable.tar.gz"
    with tarfile.open(bad) as t:
        members = [(m, t.extractfile(m).read()) for m in t.getmembers()]
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for m, d in members:
            if m.name.endswith("css/uniform.css"):
                d += b"/* evil */"
                m.size = len(d)
            t.addfile(m, io.BytesIO(d))
    bad.write_bytes(buf.getvalue())
    (app / "static/design/uniform.css").write_text("x")      # force it to want an update
    g("commit", "-q", "-am", "local edit 2")
    check("returns 1", go() == 1)
    check("failed with manifest message", "doesn't match" in status().get("message", ""), status())
    check("file not replaced", (app / "static/design/uniform.css").read_text() == "x")

    g("checkout", "-q", "HEAD~1", "--", ".")
    g("commit", "-q", "-m", "undo local edit 2")
    record = lambda: json.loads((tmp / "record/testapp/record.json").read_text())
    css, spec = app / "static/design/uniform.css", app / "docs/DESIGN-SPEC.md"
    deployed = tmp / "deployed"

    def channel(ref):
        cfg_path.write_text("".join(f'channel = "{ref}"\n' if line.startswith("channel =") else line
                                    for line in cfg_path.read_text().splitlines(True)))

    print("Only documents changed: taken without a deploy")
    make_release(rel, "1.9", tweak="\n/* 1.9 */\n")
    make_release(rel, "1.10", tweak="\n/* 1.9 */\n", spec="\nA new line in 1.10.\n")
    channel("v1.9")
    check("v1.9 in", go() == 0 and status().get("installed") == "v1.9", status())
    check("v1.9 was deployed", deployed.exists())
    deployed.unlink()
    channel("v1.10")
    check("returns 0", go() == 0)
    st = status()
    check("installed v1.10", st.get("installed") == "v1.10", st)
    check("the document is in and committed", "in 1.10" in spec.read_text() and log()[0].endswith("to v1.10"), log()[:1])
    check("not deployed", not deployed.exists())
    check("says so", "wasn't restarted" in st.get("message", ""), st)

    print("Older than one it's already had: refused, and v1.10 is newer than v1.9")
    make_release(rel, "1.9", tweak="\n/* 1.9 */\n", name="stable")
    channel("stable")
    check("returns 1", go() == 1)
    st = status()
    check("blocked", st.get("result") == "blocked" and "older than v1.10" in st.get("message", ""), st)
    check("still v1.10", st.get("installed") == "v1.10")
    data = json.loads((state_dir / "status.json").read_text())
    (state_dir / "status.json").write_text(json.dumps({**data, "installed": "v1.0", "previous": "v1.0"}))
    check("a changed status.json doesn't fool it", go() == 1 and status().get("installed") == "v1.10", status())
    check("the record is root's alone", (tmp / "record").stat().st_mode & 0o077 == 0 and
          (tmp / "record/testapp/record.json").stat().st_mode & 0o077 == 0)
    check("Roll back still goes back", go("rollback") == 0 and status().get("installed") == "v1.9", status())
    check("and remembers v1.10", record()["highest"] == "v1.10", record())

    print("The updater never replaces itself with an older one")
    updater = tmp / "opt/du_sync.py"
    updater.write_text("# newer\n")
    channel("v1.1")
    check("pinned to v1.1 by hand", go() == 0 and status().get("installed") == "v1.1", status())
    check("updater left alone", updater.read_text() == "# newer\n")
    channel("v1.10")
    check("back to v1.10", go() == 0 and status().get("installed") == "v1.10", status())
    check("and now it's replaced", updater.read_text() != "# newer\n")

    print("Names and versions that aren't")
    channel("stable")
    for bad_v in ("1.1.1.1", "../1", "1.x"):
        make_release(rel, bad_v if "/" not in bad_v else "9", name="stable")
        if "/" in bad_v:
            channel("../stable")
        check(f"{bad_v} refused", go() == 1 and status().get("installed") == "v1.10", status())
    channel("v1.12")
    make_release(rel, "1.11", name="v1.12")
    check("a tag holding another version refused", go() == 1 and "says it's v1.11" in status()["message"], status())

    print("A file the older version didn't have doesn't stop Roll back")
    make_release(rel, "1.10", tweak="\n/* 1.9 */\n", drop=("js/design-card.js",))
    make_release(rel, "1.12", tweak="\n/* 1.12 */\n")
    check("v1.12 in", go() == 0 and status().get("installed") == "v1.12", status())
    check("rolled back", go("rollback") == 0 and status().get("installed") == "v1.10", status())
    check("the app keeps its copy", (app / "static/design/design-card.js").exists())

    print("A power cut between the copy and the deploy")
    channel("v1.13")
    make_release(rel, "1.13", tweak="\n/* 1.13 */\n")
    real, du_sync.deploy_and_check = du_sync.deploy_and_check, lambda cfg: (_ for _ in ()).throw(KeyboardInterrupt())
    try:
        go()
    except KeyboardInterrupt:
        pass
    du_sync.deploy_and_check = real
    deployed.unlink(missing_ok=True)
    check("the next run deploys", go() == 0 and deployed.exists() and status().get("installed") == "v1.13", status())
    check("and it's finished", not record().get("unfinished"), record())

    print("The first run with a record writes it, even with nothing to install")
    (tmp / "record/testapp/record.json").unlink()
    go()
    check("up to date, and the record is there", status()["result"] == "ok" and (tmp / "record/testapp/record.json").exists()
          and record().get("installed") == record().get("highest") == "v1.13", status())
    (state_dir / "status.json").write_text(json.dumps({**status(), "installed": "v1.0"}))
    go()
    check("so status.json can't be passed off as it", record()["installed"] == "v1.13" and status()["installed"] == "v1.13")

    print("A link left in the app's folder isn't followed")
    target = tmp / "roots-own"
    target.write_text("untouched")
    for n in ("status.du-new", "status.tmp", "prefs.du-new"):
        (state_dir / n).unlink(missing_ok=True)
        (state_dir / n).symlink_to(target)
    go()
    check("root's file untouched", target.read_text() == "untouched")

    print("Signatures")
    keys = tmp / "keys"
    keys.mkdir()
    for k in ("marc", "other"):
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(keys / k)], check=True)
    line = lambda k: 'design-uniformity namespaces="design-uniformity" ' + (keys / f"{k}.pub").read_text()
    n = 13

    def offer(key=None, **kw):                    # the next version, on stable
        nonlocal n
        n += 1
        for name in ("stable", f"v1.{n}"):
            make_release(rel, f"1.{n}", tweak=f"\n/* 1.{n} */\n", key=key and keys / key, name=name, **kw)
        return f"v1.{n}"

    def refused(words):
        before = css.read_bytes(), updater.read_bytes(), log()[0], status().get("installed")
        code = go()
        return (code == 1 and words in status().get("message", "")
                and before == (css.read_bytes(), updater.read_bytes(), log()[0], status().get("installed")))

    channel("stable")
    v = offer("marc")
    check("no key here: a signed release goes in, unchecked",
          go() == 0 and status().get("installed") == v and status()["signature"] == "unchecked", status())
    check("verify says there's no key", go("verify") == 1)
    du_sync.SIGNERS.write_text(line("marc"))
    check("key here, but Roll back's version isn't signed: not ready", go("verify") == 1)
    v = offer()
    check("key here, no flag: an unsigned release still goes in",
          go() == 0 and status().get("installed") == v and status()["signature"] == "unsigned", status())
    offer("other")
    check("signed with another key: refused", refused("signature is wrong"), status())
    du_sync.SIGNERS.write_text('design-uniformity namespaces="git" ' + (keys / "marc.pub").read_text())
    offer("marc")
    check("the right key for another purpose: refused", refused("signature is wrong"), status())
    du_sync.SIGNERS.write_text(line("marc"))
    for _ in range(2):                            # two in a row: the first one's .sig is in the second one's tree
        v = offer("marc")
        check(f"signed {v} goes in", go() == 0 and status().get("installed") == v and status()["signature"] == "good", status())
    check("verify says ready", go("verify") == 0)
    du_sync.REQUIRE.touch()
    offer()
    check("flag set: unsigned is refused", refused("isn't signed"), status())
    os.chmod(du_sync.SIGNERS, 0o666)
    offer("marc")
    check("a key file others can change: refused", refused("other than root"), status())
    os.chmod(du_sync.SIGNERS, 0o644)
    du_sync.SIGNERS.rename(tmp / "etc/away")
    check("flag set, key gone: refused", refused("is missing"), status())
    (tmp / "etc/away").rename(du_sync.SIGNERS)
    check("signed goes in", go() == 0 and status()["signature"] == "good", status())
    check("signed Roll back works", go("rollback") == 0 and status()["signature"] == "good", status())
    check("no release touched the key or the flag", du_sync.SIGNERS.read_text() == line("marc") and du_sync.REQUIRE.exists())

    print("Control Room: hold, send now and reports")
    room = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Control)
    threading.Thread(target=room.serve_forever, daemon=True).start()

    def told():
        return Control.heard[-1][1] if Control.heard else {}

    n = 100                                       # past every version above, with automatic updates back on
    (state_dir / "prefs.json").write_text('{"auto": true}')
    offer("marc")
    go()
    check("no control file: nothing is sent, and asking does nothing", go("ask") == 0 and not Control.heard)
    du_sync.CONTROL.write_text(f"# Control Room\nhttp://127.0.0.1:{room.server_port}/\n")
    now_on = status()["installed"]
    check("a run reports in", go("flagged") == 0 and Control.heard[-1][0] == "/api/design/ask" and told().get("installed") == now_on
          and told()["app"] == "testapp" and told()["result"] == "ok" and told()["asking"] is False, told())
    head = g("rev-parse", "HEAD").stdout.strip()
    check("with where the checkout is", (told()["commit"], told()["behind"], told()["ahead"], told()["dirty"]) == (head, 0, 0, 0), told())
    v = offer("marc")
    Control.say = {"hold": True}
    check("held: the nightly run leaves it", go("flagged") == 0 and status()["installed"] == now_on and status()["result"] == "available"
          and "on hold" in status()["message"], status())
    check("held: and says so", told()["available"] == v and told()["installed"] == now_on)
    check("held: asking doesn't install it either", go("ask") == 0 and status()["installed"] == now_on and told()["asking"] is True)
    Control.say = {"hold": True, "send": True}
    check("Send now goes past the hold", go("ask") == 0 and status()["installed"] == v, status())
    check("and the last report says it went in", told()["installed"] == v and told()["result"] == "updated", told())
    v = offer("marc")
    (state_dir / "check-now").touch()
    Control.say = {"hold": True}
    check("Check now on the host goes past the hold too", go("flagged") == 0 and status()["installed"] == v, status())
    heard, commits = len(Control.heard), len(log())
    Control.say = {"hold": False}
    go("ask")
    check("asking with nothing to do sends one report and changes nothing", len(Control.heard) == heard + 1 and len(log()) == commits)
    (app / "app.py").write_text("print('edited')\n")
    go("ask")
    check("uncommitted changes are counted", told()["dirty"] == 1, told())
    g("checkout", "--", "app.py")
    for what, code, say in (("an error", 500, {"hold": True}), ("a redirect", 302, {"hold": True}), ("nonsense", 200, b"<html>"),
                            ("a list", 200, b"[1]"), ("an answer that's too big", 200, b'{"hold": true, "x": "' + b"x" * 200000 + b'"}'),
                            ("the word yes", 200, {"hold": "yes"})):
        v = offer("marc")
        Control.code, Control.say = code, say
        check(f"{what} isn't a hold", go("flagged") == 0 and status()["installed"] == v, status())
    Control.code, Control.say = 200, {"send": "v1.0"}
    before = status()["installed"]
    go("ask")
    check("it can't choose a version", status()["installed"] == before, status())
    Control.say = {"hold": True}
    os.chmod(du_sync.CONTROL, 0o666)
    v = offer("marc")
    check("a control file others can change is ignored", go("flagged") == 0 and status()["installed"] == v, status())
    os.chmod(du_sync.CONTROL, 0o644)
    for bad in ("", "ftp://127.0.0.1/", "http://user:pw@127.0.0.1/", "file:///etc/passwd"):
        du_sync.CONTROL.write_text(bad)
        heard = len(Control.heard)
        go("ask")
        check(f"{bad or 'an empty file'!r} isn't an address", len(Control.heard) == heard)
    du_sync.CONTROL.write_text(f"http://127.0.0.1:{room.server_port}")
    room.shutdown()
    room.server_close()
    v = offer("marc")
    check("no Control Room: updates carry on", go("flagged") == 0 and status()["installed"] == v, status())
    du_sync.CONTROL.unlink()

    du_sync.UNIT_DIR = tmp / "units"
    du_sync.UNIT_DIR.mkdir()
    ran, real = [], du_sync.run
    du_sync.run = lambda cmd, **kw: ran.append(cmd)
    go("install")
    du_sync.run = real
    unit = (du_sync.UNIT_DIR / "du-sync-testapp-ask.service").read_text()
    check("install writes the timer that asks, for hosts with a control file",
          f"ConditionPathExists={du_sync.CONTROL}" in unit and "du_sync.py ask " in unit and "du-sync-testapp-ask.timer" in ran[-1], ran)

    srv.shutdown()
    shutil.rmtree(tmp)
    print(f"\n{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
