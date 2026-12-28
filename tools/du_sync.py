#!/usr/bin/env python3
"""Design Uniformity sync: keeps one app's copy of the design files up to date from GitHub.

Runs on the app's host (not inside a container), as root, from systemd:
  du_sync.py run /etc/design-uniformity/<app>.toml       check, and update if a new release is out
  du_sync.py rollback /etc/design-uniformity/<app>.toml  put the previous version back
  du_sync.py status /etc/design-uniformity/<app>.toml    print the status file
  du_sync.py verify /etc/design-uniformity/<app>.toml    say whether its releases are signed; changes nothing
  du_sync.py ask /etc/design-uniformity/<app>.toml       report to Control Room, and update if it says to
  du_sync.py install /etc/design-uniformity/<app>.toml   write and start the systemd timers and path unit

The app never runs this itself. Its Settings page (du_flask.py) reads <state_dir>/status.json and
asks for a check or a rollback by creating <state_dir>/check-now or <state_dir>/rollback, which a
systemd path unit turns into a run. That works the same for systemd apps and Docker apps.

An update: download the release tarball, check the signature on MANIFEST.sha256 and every file against it, refuse
if it's older than a version this app has already had, or if the
app's repo has uncommitted changes or is behind its upstream, back up the current copies, copy the
new ones in, commit and push them (so the app's own `git pull` never fights the change), run the app's deploy command,
then wait for its health URL. If the app doesn't come back healthy, the previous copies go back
and it's deployed again. If only documents changed, there's no deploy.

Signatures (DESIGN-SPEC 18.2): /etc/design-uniformity/allowed_signers holds the public key, put there by hand.
With it, a release whose signature is wrong is always refused. An unsigned one is refused only once
/etc/design-uniformity/require_signature exists too. No release can change either file.

Control Room (DESIGN-SPEC 18.1): /etc/design-uniformity/control holds its address, put there by hand. With it, every
run reports how it went, and every few minutes `ask` does too. The answer can put off the nightly update, or start
one now: nothing else. It can't pick a version, a file or a command, so whoever answers can only change when a release
goes in. No answer is the same as no hold. Without the file, nothing is sent anywhere.

The app's user can write to <state_dir>, so nothing root relies on is read from there: the versions, the backup
and the lock are in /var/lib/design-uniformity. Needs Python 3.11+ (tomllib); 3.12+ for the safe tar filter.
"""
from __future__ import annotations

import fcntl
import hashlib
import http.client
import io
import json
import os
import pwd
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO = "marctew/design-uniformity"
DEFAULT_SOURCE = "https://codeload.github.com/" + REPO + "/tar.gz/refs/tags/{ref}"
INSTALL_DIR = Path("/opt/design-uniformity")
UNIT_DIR = Path("/etc/systemd/system")
RECORD_DIR = Path("/var/lib/design-uniformity")       # root's own record per app: versions, backup, lock
SIGNERS = Path("/etc/design-uniformity/allowed_signers")
REQUIRE = Path("/etc/design-uniformity/require_signature")
CONTROL = Path("/etc/design-uniformity/control")      # Control Room's address, if this host has one
SIGNER = "design-uniformity"                          # the name and the namespace in allowed_signers
COMMIT_EMAIL = "marctew@users.noreply.github.com"
HEALTH_WAIT = 90          # seconds to wait for the app after a deploy
SETTLE, POLL, RETRY = 2, 3, 5      # seconds: before the first look, between looks, and the step between push tries
USER_AGENT = "design-uniformity-sync"


# ---------------------------------------------------------------- small helpers
def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def is_tag(tag) -> bool:
    return isinstance(tag, str) and bool(re.fullmatch(r"v\d{1,6}\.\d{1,6}(\.\d{1,6})?", tag, re.ASCII))


def number(tag) -> tuple[int, ...]:
    """v1.10 -> (1, 10, 0), so v1.10 is newer than v1.9. (0, 0, 0) for no version yet."""
    if not is_tag(tag):
        return (0, 0, 0)
    n = [int(x) for x in tag[1:].split(".")]
    return tuple(n + [0] * (3 - len(n)))


def write_new(path: Path, text: str, mode=0o644, owner: str | None = None):
    """Replace a file, never writing through a link somebody left in a folder they can write to."""
    tmp = path.with_suffix(".du-new")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, "w") as f:
        f.write(text)
        os.fchmod(fd, mode)
        if owner:
            pw = pwd.getpwnam(owner)
            os.fchown(fd, pw.pw_uid, pw.pw_gid)
    os.replace(tmp, path)


class Stop(Exception):
    """Ends a run with a result for the status file: blocked, failed or rolled_back."""
    def __init__(self, result: str, message: str):
        super().__init__(message)
        self.result, self.message = result, message


def load_config(path: str) -> dict:
    with open(path, "rb") as f:
        cfg = tomllib.load(f)
    for key in ("app", "repo", "state_dir", "files"):
        if key not in cfg:
            raise SystemExit(f"{path}: '{key}' is missing.")
    cfg.setdefault("channel", "stable")
    cfg.setdefault("auto", True)
    cfg.setdefault("git", (Path(cfg["repo"]) / ".git").exists())
    cfg.setdefault("push", cfg["git"])
    cfg.setdefault("require_clean", cfg["git"])
    cfg.setdefault("deploy", "")
    cfg.setdefault("health", "")
    cfg.setdefault("source", DEFAULT_SOURCE)
    cfg["id"] = Path(path).stem
    cfg["config_path"] = str(Path(path).resolve())
    return cfg


class State:
    """status.json and prefs.json in the app's state folder (the app reads status and writes prefs), and root's
    own record of the versions. status.json is only ever a copy of the record: the app's user can change it."""
    def __init__(self, cfg: dict):
        self.dir = Path(cfg["state_dir"])
        self.dir.mkdir(parents=True, exist_ok=True)
        self.owner = cfg.get("state_owner")       # Docker apps: the container's user writes the flags
        if self.owner:
            pw = pwd.getpwnam(self.owner)
            os.chown(self.dir, pw.pw_uid, pw.pw_gid, follow_symlinks=False)
        self.path = self.dir / "status.json"
        try:
            self.data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            self.data = {}
        self.home = RECORD_DIR / cfg["id"]
        for d in (RECORD_DIR, self.home):
            d.mkdir(parents=True, exist_ok=True)
            os.chmod(d, 0o700)
        self.record_path = self.home / "record.json"
        try:
            self.record = json.loads(self.record_path.read_text())
        except (FileNotFoundError, ValueError):   # the first run with a record: start from what status.json says
            self.record = {k: self.data[k] for k in ("installed", "previous") if is_tag(self.data.get(k))}
            self.record["highest"] = self.record.get("installed")
            self.save_record()
        for k in ("installed", "previous"):
            self.data.pop(k, None)
            if self.record.get(k):
                self.data[k] = self.record[k]
        self.data.update({"app": cfg["app"], "channel": cfg["channel"]})

    def prefs(self) -> dict:
        try:
            return json.loads((self.dir / "prefs.json").read_text())
        except (OSError, ValueError):
            return {}

    def remember(self, installed: str, previous: str | None):
        """A version went in and the app is healthy on it."""
        highest = max(self.record.get("highest"), installed, key=number)
        self.record = {"installed": installed, "previous": previous, "highest": highest}
        self.save_record()

    def unfinished(self, yes: bool):
        """Set while files are in but not deployed, so a power cut there doesn't leave the app on its old code."""
        self.record["unfinished"] = yes
        self.save_record()

    def save_record(self):
        write_new(self.record_path, json.dumps(self.record, indent=2), 0o600)

    def save(self, **changes):
        self.data.update(changes)
        write_new(self.path, json.dumps(self.data, indent=2))


def run(cmd, cwd=None, user=None, check=True, timeout=600) -> subprocess.CompletedProcess:
    """Run a command, as `user` if given (git runs as the repo's owner, so files never end up root-owned)."""
    if isinstance(cmd, str):
        cmd = ["/bin/sh", "-c", cmd]
    if user and user != pwd.getpwuid(os.getuid()).pw_name:
        cmd = ["runuser", "-u", user, "--"] + cmd
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    if check and p.returncode:
        tail = (p.stderr or p.stdout).strip().splitlines()[-3:]
        raise RuntimeError(f"{' '.join(cmd[-4:])} failed: {' '.join(tail) or 'exit ' + str(p.returncode)}")
    return p


# ---------------------------------------------------------------- Control Room
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):
        return None


def control_address() -> str:
    """Control Room's address from CONTROL, or ''. The file must be root's, like the key."""
    try:
        for p in (CONTROL, CONTROL.parent):
            st = p.stat()
            if st.st_uid != 0 or st.st_mode & 0o022:
                print(f"{p} can be changed by someone other than root, so it was ignored.", file=sys.stderr)
                return ""
        lines = [x.strip() for x in CONTROL.read_text().splitlines()]
        url = next((x for x in lines if x and not x.startswith("#")), "").rstrip("/")
        parts = urllib.parse.urlsplit(url)
    except (OSError, ValueError):
        return ""
    return url if parts.scheme in ("http", "https") and parts.hostname and "@" not in parts.netloc else ""


def checkout(cfg: dict, state: State) -> dict:
    """Which commit the app is on, and how it stands against GitHub (fetched at most hourly)."""
    if not cfg["git"]:
        return {}
    try:
        stamp = state.home / "fetched"
        if cfg["push"] and not (stamp.exists() and time.time() - stamp.stat().st_mtime < 3500):
            stamp.touch()
            git(cfg, "fetch", "--quiet", check=False)
        out = {"commit": git(cfg, "rev-parse", "HEAD").stdout.strip(), "dirty": len(dirty(cfg))}
        p = git(cfg, "rev-list", "--left-right", "--count", "HEAD...@{u}", check=False)
        if p.returncode == 0:
            out["ahead"], out["behind"] = map(int, p.stdout.split())
        return out
    except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired):
        return {}


def ask_control(cfg: dict, state: State, asking=False) -> dict:
    """Tell Control Room how this app stands. Returns {"hold": bool, "send": bool}: both False with no Control Room,
    no answer, or an answer that makes no sense. It only hands out a Send now when `asking`."""
    nothing, url = {"hold": False, "send": False}, control_address()
    if not url:
        return nothing
    d = state.data
    report = {"app": cfg["id"], "name": cfg["app"], "channel": cfg["channel"], "asking": asking,
              "auto": bool(state.prefs().get("auto", cfg["auto"])), **checkout(cfg, state),
              **{k: d.get(k) for k in ("installed", "previous", "available", "result", "message", "warning", "signature",
                                       "checked_at", "installed_at")}}
    req = urllib.request.Request(f"{url}/api/design/ask", data=json.dumps(report).encode(),
                                 headers={"Content-Type": "application/json", "User-Agent": USER_AGENT})
    try:                                          # on the home network, so no proxy; and it isn't sent on elsewhere
        with urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect).open(req, timeout=5) as r:
            body = r.read(10_001)
        said = json.loads(body) if len(body) <= 10_000 else {}
    except (OSError, ValueError, http.client.HTTPException) as e:
        print(f"Control Room didn't answer ({e}), so this carries on without it.", file=sys.stderr)
        return nothing
    if not isinstance(said, dict):
        return nothing
    return {k: said.get(k) is True for k in nothing}


# ---------------------------------------------------------------- the release
def fetch(cfg: dict, ref: str) -> bytes:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", ref):       # it goes into the address
        raise Stop("failed", f"'{ref}' isn't a release name. Check the channel in {cfg['config_path']}.")
    url = cfg["source"].format(ref=ref)
    if url.startswith("file://"):
        return Path(url[7:]).read_bytes()
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    last = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise Stop("failed", f"GitHub has no release called '{ref}'. Check the channel in {cfg['config_path']}.")
            last = e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last = e
        time.sleep(RETRY * (attempt + 1))
    raise Stop("failed", f"Can't reach GitHub: {last}. It tries again tonight.")


def signature(root: Path) -> str:
    """'good', 'unsigned', or 'unchecked' when this host has no key. Raises Stop when the release must not go in."""
    required = REQUIRE.exists()
    if not SIGNERS.exists():
        if required:
            raise Stop("failed", f"Signatures are required here but {SIGNERS} is missing, so nothing was changed.")
        return "unchecked"
    for p in (SIGNERS, SIGNERS.parent):
        st = p.stat()
        if st.st_uid != 0 or st.st_mode & 0o022:
            raise Stop("failed", f"{p} can be changed by someone other than root, so nothing was changed.")
    sig, manifest = root / "MANIFEST.sha256.sig", root / "MANIFEST.sha256"
    if not sig.is_file():
        if required:
            raise Stop("failed", "The release isn't signed, so nothing was changed.")
        return "unsigned"
    try:
        p = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", str(SIGNERS), "-I", SIGNER, "-n", SIGNER,
                            "-s", str(sig)], input=manifest.read_bytes(), capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Stop("failed", f"Couldn't check the release's signature ({e}), so nothing was changed.")
    if p.returncode:
        raise Stop("failed", "The release's signature is wrong, so nothing was changed.")
    return "good"


def unpack(blob: bytes, into: Path) -> tuple[Path, dict]:
    """Unpack the tarball and check it. Returns the release root and its version.json, which also gets
    _manifest, _signature and _tag."""
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
        if hasattr(tarfile, "data_filter"):
            tar.extractall(into, filter="data")
        else:                                         # Python 3.11: check paths by hand
            for m in tar.getmembers():
                if m.name.startswith("/") or ".." in Path(m.name).parts or not (m.isfile() or m.isdir()):
                    raise Stop("failed", f"The release has an unsafe entry ({m.name}), so nothing was changed.")
            tar.extractall(into)
    roots = [p for p in into.iterdir() if p.is_dir()]
    if len(roots) != 1:
        raise Stop("failed", "The release tarball isn't laid out as expected, so nothing was changed.")
    root = roots[0]
    signed = signature(root)
    try:
        version = json.loads((root / "version.json").read_text())
        manifest = (root / "MANIFEST.sha256").read_text().splitlines()
    except (OSError, ValueError):
        raise Stop("failed", "The release has no version.json or MANIFEST.sha256, so nothing was changed.")
    sums = {}
    for line in manifest:
        if line.strip():
            digest, name = line.split(None, 1)
            sums[name.strip()] = digest
    for name, digest in sums.items():
        f = root / name
        if not f.is_file() or hashlib.sha256(f.read_bytes()).hexdigest() != digest:
            raise Stop("failed", f"{name} doesn't match the release manifest, so nothing was changed.")
    for name in ("version.json", "tools/du_sync.py"):
        if name not in sums:
            raise Stop("failed", f"{name} isn't in the release manifest, so nothing was changed.")
    tag = f"v{version.get('version')}"
    if not is_tag(tag):
        raise Stop("failed", f"'{tag}' isn't a version number, so nothing was changed.")
    version.update(_manifest=sums, _signature=signed, _tag=tag)
    return root, version


def is_document(name: str) -> bool:
    """Files nothing in a running app reads: the specs, and the scripts that check an app from outside."""
    return name.endswith(".md") or name.startswith("tools/check_")


def plan(cfg: dict, root: Path, manifest: dict, older=False) -> list[tuple[Path, Path]]:
    """(source, destination) pairs from [files]. A key ending in / copies a whole folder. With `older` (a roll
    back), a file that version didn't have yet is skipped, and the app keeps its current copy."""
    repo, pairs = Path(cfg["repo"]), []
    for src, dst in cfg["files"].items():
        if src.endswith("/"):
            names = [n for n in manifest if n.startswith(src)]
            if not names:
                if older:
                    continue
                raise Stop("failed", f"The release has nothing under {src}. Check [files] in {cfg['config_path']}.")
            pairs += [(root / n, repo / dst / n[len(src):]) for n in names]
        else:
            if src not in manifest:
                if older:
                    continue
                raise Stop("failed", f"The release has no {src}. Check [files] in {cfg['config_path']}.")
            pairs.append((root / src, repo / dst))
    for _, d in pairs:
        if repo.resolve() not in d.resolve().parents:
            raise Stop("failed", f"{d} is outside {repo}. Check [files] in {cfg['config_path']}.")
    return pairs


# ---------------------------------------------------------------- applying
def owner_of(path: str) -> str:
    return pwd.getpwuid(os.stat(path).st_uid).pw_name


def git(cfg, *args, check=True):
    return run(["git", *args], cwd=cfg["repo"], user=owner_of(cfg["repo"]), check=check)


def dirty(cfg) -> list[str]:
    out = git(cfg, "status", "--porcelain", "--untracked-files=no").stdout
    return [line[3:] for line in out.splitlines() if line.strip()]


def copy_in(pairs, owner: str, backup: Path | None):
    """Copy files into the repo, keeping the current ones in `backup` first."""
    pw = pwd.getpwnam(owner)
    for src, dst in pairs:
        if backup is not None and dst.exists():
            keep = backup / dst.relative_to(dst.anchor)
            keep.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dst, keep)
        made = []
        p = dst.parent
        while not p.exists():
            made.append(p)
            p = p.parent
        dst.parent.mkdir(parents=True, exist_ok=True)
        for d in made:
            os.chown(d, pw.pw_uid, pw.pw_gid)
        tmp = dst.with_name(dst.name + ".du-tmp")
        shutil.copyfile(src, tmp)
        os.chmod(tmp, 0o644)
        os.chown(tmp, pw.pw_uid, pw.pw_gid)
        os.replace(tmp, dst)


def restore(pairs, backup: Path):
    for _, dst in pairs:
        keep = backup / dst.relative_to(dst.anchor)
        if keep.exists():
            shutil.copy2(keep, dst)
        elif dst.exists():
            dst.unlink()                 # it was new in this version


def commit(cfg, pairs, message: str) -> bool:
    paths = [str(d.relative_to(cfg["repo"])) for _, d in pairs]
    git(cfg, "add", "--", *paths)
    if not git(cfg, "diff", "--cached", "--quiet", check=False).returncode:
        return False                     # nothing actually changed
    git(cfg, "-c", "user.name=Design Uniformity", "-c", f"user.email={COMMIT_EMAIL}",
        "commit", "--quiet", "-m", message, "--", *paths)
    return True


def push(cfg) -> str:
    """Push if there's anything to push. Returns a warning, or ''."""
    if not cfg["push"]:
        return ""
    p = git(cfg, "push", "--quiet", check=False)
    if p.returncode:
        return "Couldn't push to GitHub, so the commit is only on this host for now. It tries again on the next run."
    return ""


def deploy_and_check(cfg) -> str:
    """Run the deploy command and wait for the health URL. Returns '' when healthy, or why not."""
    if cfg["deploy"]:
        p = run(cfg["deploy"], cwd=cfg["repo"], check=False, timeout=1800)
        if p.returncode:
            tail = " ".join((p.stderr or p.stdout).strip().splitlines()[-2:])
            return f"the deploy command failed ({tail or 'exit ' + str(p.returncode)})"
    if not cfg["health"]:
        return ""
    deadline, last = time.time() + HEALTH_WAIT, "no answer"
    time.sleep(SETTLE)
    while time.time() < deadline:
        try:
            req = urllib.request.Request(cfg["health"], headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=5) as r:
                if r.status < 500:
                    return ""
                last = f"HTTP {r.status}"
        except urllib.error.HTTPError as e:
            if e.code < 500:             # a login page or 401 still means it's up
                return ""
            last = f"HTTP {e.code}"
        except Exception as e:
            last = str(e)
        time.sleep(POLL)
    return f"it didn't answer at {cfg['health']} within {HEALTH_WAIT}s ({last})"


# ---------------------------------------------------------------- commands
def cmd_run(cfg: dict, state: State, force_apply: bool):
    prefs = state.prefs()
    auto = prefs.get("auto", cfg["auto"])
    ref = cfg["channel"]
    state.save(busy=True, auto=auto)
    with tempfile.TemporaryDirectory(prefix="du-") as tmp:
        root, version = unpack(fetch(cfg, ref), Path(tmp))
        tag, highest = version["_tag"], state.record.get("highest")
        pinned = is_tag(ref)
        if pinned and tag != ref:
            raise Stop("failed", f"GitHub's {ref} says it's {tag}, so nothing was changed.")
        if number(tag) < number(highest) and tag != state.data.get("installed") and not pinned:
            raise Stop("blocked", f"{ref} is {tag}, older than {highest}, which this app has already had, so "
                                  "nothing was changed. To go back a version, use Roll back.")
        state.save(signature=version["_signature"], available=tag, available_date=version.get("date"), checked_at=now())
        warn = push(cfg) if pending_push(cfg) else ""
        if warn:
            state.save(warning=warn)
        elif state.data.pop("warning", None):     # pushed now, by this run or by hand since
            state.save()
        if state.data.get("installed") == tag and installed_matches(cfg, root, version):
            state.save(result="ok", message="Up to date.")
            return
        if not (auto or force_apply):
            state.save(result="available", message=f"{tag} is out. Automatic updates are off, so use Check now to install it.")
            return
        if not force_apply and ask_control(cfg, state)["hold"]:
            state.save(result="available", message=f"{tag} is out. Updates are on hold in Control Room, so use Check now to install it anyway.")
            return
        apply(cfg, state, root, version, tag)
        if number(tag) >= number(state.record.get("highest")):
            self_update(root)                     # never backwards: an old updater doesn't check signatures


def installed_matches(cfg, root, version) -> bool:
    try:
        pairs = plan(cfg, root, version["_manifest"])
    except Stop:
        return False
    return all(d.exists() and d.read_bytes() == s.read_bytes() for s, d in pairs)


def pending_push(cfg) -> bool:
    if not (cfg["git"] and cfg["push"]):
        return False
    p = git(cfg, "rev-list", "--count", "@{u}..HEAD", check=False)
    return p.returncode == 0 and p.stdout.strip() not in ("", "0")


def behind(cfg) -> int:
    """Commits on the upstream branch that this checkout doesn't have, or 0 if it can't tell.

    Committing on top of a checkout that's behind leaves it diverged, so the push is refused
    and someone has to rebase by hand. Pulling first would deploy app commits nobody had
    deployed yet, and a failed health check would then be blamed on the design files.
    """
    if git(cfg, "fetch", "--quiet", check=False).returncode:
        return 0                          # offline: the push says so if it matters
    p = git(cfg, "rev-list", "--count", "HEAD..@{u}", check=False)
    return int(p.stdout.strip()) if p.returncode == 0 and p.stdout.strip().isdigit() else 0


def apply(cfg, state: State, root: Path, version: dict, tag: str, verb="Update"):
    pairs = plan(cfg, root, version["_manifest"], older=verb == "Roll back")
    changed_files = [s.relative_to(root).as_posix() for s, d in pairs
                     if not d.exists() or d.read_bytes() != s.read_bytes()]
    # Nothing or only documents changed: leave the app running.
    restart = any(not is_document(n) for n in changed_files) or bool(state.record.get("unfinished"))
    owner = owner_of(cfg["repo"])
    if cfg["git"] and cfg["require_clean"]:
        changed = dirty(cfg)
        if changed:
            shown = ", ".join(changed[:4]) + (f" and {len(changed) - 4} more" if len(changed) > 4 else "")
            raise Stop("blocked", f"{tag} is out, but {cfg['repo']} has uncommitted changes ({shown}). "
                                  "Commit or discard them and it updates on the next run.")
    if cfg["git"] and cfg["push"]:
        n = behind(cfg)
        if n:
            raise Stop("blocked", f"{tag} is out, but {cfg['repo']} is {n} commit{'s' if n > 1 else ''} behind "
                                  "GitHub. Deploy those first (its update script with --pull) and it updates "
                                  "on the next run.")
    old = state.data.get("installed")
    backup = state.home / "prev"
    if backup.exists():
        shutil.rmtree(backup)
    backup.mkdir()
    state.unfinished(restart)
    copy_in(pairs, owner, backup)
    committed = False
    if cfg["git"]:
        committed = commit(cfg, pairs, f"{verb} Design Uniformity to {tag}")
    warn = push(cfg) if committed else ""
    problem = deploy_and_check(cfg) if restart else ""
    if problem:
        restore(pairs, backup)
        if committed:
            commit(cfg, pairs, f"Put Design Uniformity back to {old or 'the previous copy'} ({tag} failed to deploy)")
            push(cfg)
        again = deploy_and_check(cfg)
        state.unfinished(False)
        msg = f"{tag} was put back to {old or 'the previous copy'} because {problem}."
        if again:
            msg += f" The app is still unhealthy after that: {again}."
        raise Stop("rolled_back", msg)
    previous = old if old and old != tag else state.record.get("previous")
    state.remember(tag, previous)                 # a rollback fetches `previous` from GitHub again
    done = f"{'Updated' if verb == 'Update' else 'Rolled back'} to {tag}."
    if not restart:
        done += " Nothing the app runs changed, so it wasn't restarted."
    state.save(installed=tag, **({"previous": previous} if previous else {}), signature=version["_signature"],
               installed_date=version.get("date"), installed_at=now(),
               result="updated", message=done,
               **({"warning": warn} if warn else {}))
    if not warn:
        state.data.pop("warning", None)
        state.save()


def cmd_rollback(cfg: dict, state: State):
    prev = state.data.get("previous")
    if not prev:
        raise Stop("failed", "There's no earlier version to go back to yet.")
    state.save(busy=True)
    with tempfile.TemporaryDirectory(prefix="du-") as tmp:
        root, version = unpack(fetch(cfg, prev), Path(tmp))
        if version["_tag"] != prev:
            raise Stop("failed", f"GitHub's {prev} says it's {version['_tag']}, so nothing was changed.")
        apply(cfg, state, root, version, prev, verb="Roll back")
        state.save(message=f"Rolled back to {prev}. Automatic updates are now off, "
                   "so it stays on this version until you use Check now.", result="updated")
        write_new(state.dir / "prefs.json", json.dumps({**state.prefs(), "auto": False}), owner=state.owner)
        state.save(auto=False)


def self_update(root: Path):
    """Replace this script with the release's copy, so the updater improves along with everything else."""
    new = root / "tools" / "du_sync.py"
    mine = INSTALL_DIR / "du_sync.py"
    if new.exists() and mine.exists() and new.read_bytes() != mine.read_bytes():
        tmp = mine.with_suffix(".new")
        shutil.copyfile(new, tmp)
        os.chmod(tmp, 0o755)
        os.replace(tmp, mine)


def cmd_verify(cfg: dict, state: State) -> int:
    """Is this host ready to refuse unsigned releases? Checks the channel's release and the one Roll back uses."""
    if not SIGNERS.exists():
        print(f"There's no key here yet. Put the public key in {SIGNERS} first (DESIGN-SPEC 18.2).")
        return 1
    ready = True
    for what, ref in ((cfg["channel"], cfg["channel"]), ("Roll back", state.data.get("previous"))):
        if not ref:
            print(f"{what}: there's no earlier version yet.")
            continue
        with tempfile.TemporaryDirectory(prefix="du-") as tmp:
            try:
                _, version = unpack(fetch(cfg, ref), Path(tmp))
            except Stop as e:
                print(f"{what} ({ref}): {e.message}")
                ready = False
                continue
        good = version["_signature"] == "good"
        print(f"{what}: {version['_tag']} is {'signed and the signature is good' if good else 'not signed'}.")
        ready = ready and good
    if REQUIRE.exists():
        print("Unsigned releases are refused here.")
    elif ready:
        print(f"Ready. To refuse unsigned releases here from now on:\n  sudo touch {REQUIRE}")
    else:
        print("Not ready: refusing unsigned releases now would stop updates or Roll back here.")
    return 0 if ready else 1


def cmd_install(cfg: dict):
    if Path(__file__).resolve() != (INSTALL_DIR / "du_sync.py").resolve():
        INSTALL_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(__file__, INSTALL_DIR / "du_sync.py")
        os.chmod(INSTALL_DIR / "du_sync.py", 0o755)
    state_dir = Path(cfg["state_dir"])
    state_dir.mkdir(parents=True, exist_ok=True)
    name = f"du-sync-{cfg['id']}"
    units = {
        f"{name}.service": f"""[Unit]
Description=Design Uniformity sync for {cfg['app']}
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 {INSTALL_DIR}/du_sync.py flagged {cfg['config_path']}
""",
        f"{name}.timer": f"""[Unit]
Description=Nightly Design Uniformity check for {cfg['app']}

[Timer]
OnCalendar=*-*-* 02:30
RandomizedDelaySec=2h
Persistent=true

[Install]
WantedBy=timers.target
""",
        f"{name}-ask.service": f"""[Unit]
Description=Design Uniformity: report to Control Room, and update {cfg['app']} if it says to
ConditionPathExists={CONTROL}

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 {INSTALL_DIR}/du_sync.py ask {cfg['config_path']}
""",
        f"{name}-ask.timer": f"""[Unit]
Description=Design Uniformity: ask Control Room about {cfg['app']}

[Timer]
OnBootSec=3min
OnUnitActiveSec=5min
RandomizedDelaySec=30

[Install]
WantedBy=timers.target
""",
        f"{name}.path": f"""[Unit]
Description=Design Uniformity Check now / Roll back requests for {cfg['app']}

[Path]
PathExists={state_dir}/check-now
PathExists={state_dir}/rollback
Unit={name}.service

[Install]
WantedBy=paths.target
""",
    }
    for fname, text in units.items():
        (UNIT_DIR / fname).write_text(text)
    run(["systemctl", "daemon-reload"])
    run(["systemctl", "enable", "--now", f"{name}.timer", f"{name}-ask.timer", f"{name}.path"])
    print(f"Installed {name}.timer (nightly), {name}-ask.timer (Control Room, once {CONTROL} is there) and "
          f"{name}.path (Check now). Run it once now with:\n"
          f"  systemctl start {name}.service")


def main(argv):
    if len(argv) != 3 or argv[1] not in ("run", "flagged", "rollback", "status", "verify", "ask", "install"):
        print(__doc__)
        return 2
    cfg = load_config(argv[2])
    if argv[1] == "install":
        cmd_install(cfg)
        return 0
    if argv[1] == "status":                       # only reads, so it doesn't need root
        try:
            print((Path(cfg["state_dir"]) / "status.json").read_text())
        except FileNotFoundError:
            print("{}")
        return 0
    state = State(cfg)
    if argv[1] == "verify":
        return cmd_verify(cfg, state)
    lock = open(state.home / "lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("Another run is going.")
        return 0
    action = argv[1]
    force = False
    if action == "ask":                           # from its own timer: only a Send now goes further than a report
        if not ask_control(cfg, state, asking=True)["send"]:
            return 0
        action, force = "run", True
    if action == "flagged":                       # from systemd: the timer, or a flag from the app
        if (state.dir / "rollback").exists():
            action = "rollback"
        elif (state.dir / "check-now").exists():
            action, force = "run", True
        else:
            action = "run"
    for flag in ("check-now", "rollback"):
        (state.dir / flag).unlink(missing_ok=True)
    try:
        if action == "rollback":
            cmd_rollback(cfg, state)
        else:
            cmd_run(cfg, state, force_apply=force or argv[1] == "run")
    except Stop as e:
        state.save(result=e.result, message=e.message, checked_at=now())
        print(e.message, file=sys.stderr)
        return 1
    except Exception as e:                        # anything unexpected still ends up on the Settings card
        state.save(result="failed", message=f"The update stopped: {e}", checked_at=now())
        raise
    finally:
        state.save(busy=False)
        ask_control(cfg, state)                   # how it went
    print(state.data.get("message", ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
