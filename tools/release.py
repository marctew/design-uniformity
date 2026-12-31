#!/usr/bin/env python3
"""Make a Design Uniformity release, on Marc's PC. Run from anywhere; it works on this folder's git repo.

  python tools/release.py 1.37           prepare, sign, tag v1.37 and push. No app changes yet. Said no, or hit the
                                         wrong key? Run it again
  python tools/release.py next 1.37      try it: point `next` at it, which Docket and Headroom follow
  python tools/release.py check 1.37     are those two healthy on it, and does their sign-in still work?
  python tools/release.py promote 1.37   the same check, then point `stable` at it: the rest take it that night

  python tools/release.py prepare 1.37   only write version.json and MANIFEST.sha256 and commit them. GitHub's
                                         Prepare workflow runs this; pull, then sign on the PC
  python tools/release.py sign 1.37      sign and tag what was prepared. Shows what changed and asks first
  python tools/release.py signers        the allowed_signers line to put on each app's host

Signing uses an SSH key that is only on this PC: ~/.ssh/design-uniformity, or DU_SIGN_KEY. Make it once with
  ssh-keygen -t ed25519 -f "$env:USERPROFILE\\.ssh\\design-uniformity" -C design-uniformity      (PowerShell)
and give it a passphrase. If it's lost or stolen: DESIGN-SPEC 18.2.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from html.parser import HTMLParser
from http.cookiejar import CookieJar
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST, SIG = "MANIFEST.sha256", "MANIFEST.sha256.sig"
SKIP = {MANIFEST, SIG}            # neither can be listed in the manifest: they're made from it
SIGNER = "design-uniformity"      # as du_sync.py
TRY_FIRST = Path(__file__).resolve().parent / "try_first.json"


def git(*args, capture=False):
    p = subprocess.run(["git", *args], cwd=ROOT, text=True, encoding="utf-8", capture_output=capture)
    if p.returncode:
        sys.exit(f"git {' '.join(args)} failed{': ' + p.stderr.strip() if capture else ''}")
    return p.stdout if capture else ""


def blob(ref: str, name: str) -> bytes | None:
    """A file as committed, byte for byte, whatever Windows did to the copy in the folder."""
    p = subprocess.run(["git", "show", f"{ref}:{name}"], cwd=ROOT, capture_output=True)
    return p.stdout if p.returncode == 0 else None


def tagged(tag: str) -> bool:
    return bool(git("tag", "-l", tag, capture=True).strip())


def number(tag: str) -> tuple[int, ...]:
    n = [int(x) for x in tag.lstrip("v").split(".")]
    return tuple(n + [0] * (3 - len(n)))


def sums(ref: str) -> str:
    """The manifest for what's committed at `ref` ('' for what's staged)."""
    listed = (git("ls-tree", "-r", "-z", "--name-only", ref, capture=True) if ref
              else git("ls-files", "-z", capture=True)).split("\0")
    names = [n for n in sorted(listed) if n and n not in SKIP]
    p = subprocess.run(["git", "cat-file", "--batch"], cwd=ROOT, capture_output=True, check=True,
                       input="".join(f"{ref}:{n}\n" for n in names).encode())
    out, at = [], 0
    for n in names:                               # "<id> blob <size>", a line end, the file, a line end
        end = p.stdout.index(b"\n", at)
        size = int(p.stdout[at:end].split()[-1])
        out.append(f"{hashlib.sha256(p.stdout[end + 1:end + 1 + size]).hexdigest()}  {n}\n")
        at = end + size + 2
    return "".join(out)


def version_at(ref: str) -> str:
    """'v1.36' for whatever a tag points at, or '' if there's no such tag."""
    data = blob(ref, "version.json") if tagged(ref) else None
    return "v" + json.loads(data)["version"] if data else ""


# ---------------------------------------------------------------- signing
def key() -> Path:
    k = Path(os.environ.get("DU_SIGN_KEY") or Path.home() / ".ssh" / "design-uniformity")
    if not k.exists() or not Path(f"{k}.pub").exists():
        sys.exit(f"There's no signing key at {k}. Make it once with:\n  ssh-keygen -t ed25519 -f {k} -C {SIGNER}")
    return k


def signers_line() -> str:
    kind, public = Path(f"{key()}.pub").read_text().split()[:2]
    return f'{SIGNER} namespaces="{SIGNER}" {kind} {public}\n'


def is_signed(ref: str) -> bool:
    """Is the release at `ref` signed with this PC's key, and does it hold what its manifest says?"""
    manifest, sig = blob(ref, MANIFEST), blob(ref, SIG)
    if not manifest or not sig or manifest.decode() != sums(ref):
        return False
    with tempfile.TemporaryDirectory(prefix="du-sign-") as tmp:
        (Path(tmp) / "signers").write_text(signers_line(), newline="\n")
        (Path(tmp) / "sig").write_bytes(sig)
        return subprocess.run(["ssh-keygen", "-Y", "verify", "-f", f"{tmp}/signers", "-I", SIGNER, "-n", SIGNER,
                               "-s", f"{tmp}/sig"], input=manifest, capture_output=True).returncode == 0


def need_signed(tag: str):
    if not tagged(tag):
        sys.exit(f"There's no {tag}.")
    if version_at(tag) != tag:
        sys.exit(f"{tag} holds {version_at(tag) or 'no version'}, so it isn't a release to send out.")
    if not is_signed(tag):
        sys.exit(f"{tag} isn't signed with this PC's key, or doesn't match its manifest.")


# ---------------------------------------------------------------- commands
def prepare(v: str):
    if tagged("v" + v):
        sys.exit(f"v{v} already exists.")
    (ROOT / "version.json").write_text(json.dumps({"version": v, "date": date.today().isoformat()}, indent=2) + "\n",
                                       newline="\n")
    (ROOT / SIG).unlink(missing_ok=True)          # the last release's: it's wrong for this one
    git("add", "-A")
    (ROOT / MANIFEST).write_text(sums(""), newline="\n")
    git("add", "-A")
    if not git("diff", "--cached", "--name-only", capture=True).strip():       # run again after a no at the question
        print(f"v{v} is already prepared.")
        return
    git("commit", "-q", "-m", f"Prepare v{v}")


def sign(v: str, ask=True):
    tag = "v" + v
    if tagged(tag):
        sys.exit(f"{tag} already exists.")
    if git("status", "--porcelain", capture=True).strip():
        sys.exit("There are uncommitted changes here. Commit or discard them first.")
    if json.loads(blob("HEAD", "version.json") or b"{}").get("version") != v:
        sys.exit(f"What's committed isn't {tag}. Run prepare first, or pull what the Prepare workflow committed.")
    if (blob("HEAD", MANIFEST) or b"").decode() != sums("HEAD"):
        sys.exit("The manifest doesn't match the committed files: something changed since prepare. Prepare again.")
    k = key()
    if ask:                                       # the signature says "Marc looked at this": so show it
        tags = [t for t in git("tag", "-l", "v*", "--merged", "HEAD", capture=True).split()
                if re.fullmatch(r"v\d+\.\d+(\.\d+)?", t)]
        if tags:
            last = max(tags, key=number)
            print(f"Changed since {last}:")
            sys.stdout.flush()
            git("--no-pager", "diff", "--stat", last, "HEAD")
            print(f"Read it all with: git diff {last} HEAD")
        if input(f"Sign this as {tag}, for root on every app's host to install? [y/N] ").strip().lower() != "y":
            sys.exit("Not signed.")
    with tempfile.TemporaryDirectory(prefix="du-sign-") as tmp:
        f = Path(tmp) / MANIFEST
        f.write_bytes(blob("HEAD", MANIFEST))
        if subprocess.run(["ssh-keygen", "-Y", "sign", "-f", str(k), "-n", SIGNER, str(f)]).returncode:
            sys.exit("ssh-keygen didn't sign it, so nothing was released.")
        (ROOT / SIG).write_bytes(Path(f"{f}.sig").read_bytes().replace(b"\r\n", b"\n"))
    git("add", "--", SIG)
    git("commit", "-q", "-m", f"Release {tag}")
    git("tag", "-a", tag, "-m", f"Design Uniformity {tag}")
    if not is_signed(tag):
        git("tag", "-d", tag, capture=True)
        sys.exit("The signature doesn't check out, so nothing was pushed.")
    git("push", "-q", "--atomic", "origin", "HEAD", tag)
    print(f"Released {tag}. No app changes until: python tools/release.py next {v}")


def fetch_tags(tag: str):
    git("fetch", "-q", "origin", "tag", tag, "--no-tags")
    for name in ("next", "stable"):               # these move, so take GitHub's
        if git("ls-remote", "--tags", "origin", f"refs/tags/{name}", capture=True).strip():
            git("fetch", "-q", "--force", "origin", f"refs/tags/{name}:refs/tags/{name}")


def move(name: str, tag: str):
    git("tag", "-f", "-a", name, f"{tag}^{{}}", "-m", f"{name} is {tag}", capture=True)
    git("push", "-q", "-f", "origin", f"refs/tags/{name}")


def not_backwards(name: str, tag: str):
    at = version_at(name)
    if at and number(tag) < number(at):
        sys.exit(f"{name} is already {at}. Apps refuse to go back a version, so fix it in a new release. "
                 "One app can go back with Roll back in its Settings.")


def go_next(v: str):
    tag = "v" + v
    fetch_tags(tag)
    need_signed(tag)
    not_backwards("next", tag)
    move("next", tag)
    print(f"next now points at {tag}. {names()} take it tonight, or with Check now. Then: "
          f"python tools/release.py promote {v}")


def promote(v: str):
    tag = "v" + v
    fetch_tags(tag)
    need_signed(tag)
    not_backwards("stable", tag)
    if version_at("next") != tag:
        sys.exit(f"next is {version_at('next') or 'not set'}, so {tag} hasn't been tried. First: "
                 f"python tools/release.py next {v}")
    if not check(v):
        sys.exit("Not promoted.")
    move("stable", tag)
    print(f"stable now points at {tag}. The other apps update on their next nightly check, or with Check now.")


# ---------------------------------------------------------------- the apps that go first
def names() -> str:
    return " and ".join(a["name"] for a in json.loads(TRY_FIRST.read_text(encoding="utf-8")))


class Form(HTMLParser):
    """The fields of the sign-in form: the one with a password box."""
    def __init__(self):
        super().__init__()
        self.forms, self.action = [], ""

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self.forms.append({"action": a.get("action") or "", "fields": {}, "password": False})
        elif tag == "input" and self.forms and a.get("name"):
            kind = (a.get("type") or "text").lower()
            if kind == "password":
                self.forms[-1]["password"] = True
            if kind not in ("checkbox", "radio", "submit"):
                self.forms[-1]["fields"][a["name"]] = (
                    "du-release-check" if kind in ("password", "text", "email") else a.get("value") or "")

    def sign_in(self) -> dict | None:
        return next((f for f in self.forms if f["password"]), None)


def look(app: dict, tag: str) -> tuple[list[str], int]:
    """What's wrong with an app that went first, and how many of its files prove it's on `tag`."""
    base, wrong, proof = app["url"].rstrip("/"), [], 0
    web = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))

    def ask(path, data=None):
        req = urllib.request.Request(urllib.parse.urljoin(base + "/", path), data=data,
                                     headers={"User-Agent": "design-uniformity-release"})
        try:
            with web.open(req, timeout=10) as r:
                return r.status, r.read(), r.url
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.url
        except OSError as e:
            return 0, str(e).encode(), ""

    code, body, _ = ask("/healthz")
    if code != 200:
        return [f"/healthz answered {code or body.decode(errors='replace')}"], 0
    code, body, _ = ask("/login")
    form = Form()
    form.feed(body.decode("utf-8", "replace"))
    f = form.sign_in()
    if code != 200 or not f:
        wrong.append(f"the sign-in page is broken (HTTP {code}{'' if f else ', no password box'})")
    else:                                         # one wrong password: it has to be refused, not crash or let us in
        code, _, url = ask(f["action"] or "/login", urllib.parse.urlencode(f["fields"]).encode())
        if code not in (200, 400, 401, 403, 422, 429) or (
                code == 200 and not urllib.parse.urlparse(url).path.startswith("/login")):
            wrong.append(f"a wrong password got HTTP {code} at {url or 'no address'}, where it should be refused")
    old = version_at("stable")
    for name, path in app["files"].items():       # files anyone can fetch, against the release's own
        new = blob(tag, name)
        code, body, _ = ask(path)
        if code != 200 or body != new:
            wrong.append(f"{path} isn't {tag}'s copy, so it hasn't updated yet" if code == 200
                         else f"{path} answered {code}")
        elif not old or blob("stable", name) != new:
            proof += 1
    return wrong, proof


def check(v: str) -> bool:
    tag, fine = "v" + v, True
    for app in json.loads(TRY_FIRST.read_text(encoding="utf-8")):
        wrong, proof = look(app, tag)
        print(f"{app['name']}: " + ("; ".join(wrong) if wrong else "healthy, and sign-in works"))
        if not wrong and not proof:               # its public files are the same in both versions
            q = f"  {tag} changes nothing that shows from here. Does its Settings page say {tag}? [y/N] "
            if not sys.stdin.isatty() or input(q).strip().lower() != "y":
                print(f"  Can't tell that it's on {tag}.")
                fine = False
        fine = fine and not wrong
    return fine


def main(argv: list[str]) -> int:
    if argv == ["signers"]:
        print(signers_line(), end="")
        return 0
    command, v = (argv if len(argv) == 2 else ["release", argv[0]] if len(argv) == 1 else ["", ""])
    commands = {"release": lambda x: (key(), prepare(x), sign(x)), "prepare": prepare, "sign": sign, "next": go_next,
                "check": lambda x: sys.exit(not check(x)), "promote": promote}
    if command not in commands:
        sys.exit(__doc__)
    if not re.fullmatch(r"\d+\.\d+(\.\d+)?", v):
        sys.exit("Give the version as 1.1 or 1.1.2.")
    commands[command](v)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
