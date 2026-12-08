#!/usr/bin/env python3
"""Receive an app's Pocket ID client secret without anyone seeing it (APP-STANDARD.md 14). Runs on the app's LXC as
root, through claude-ops; the other half is `pocketid_app.py seal` on 707. Python's standard library and openssl.

  pocketid_inbox.py start
      A one-off RSA key pair in /root/.pocketid-inbox (0700). Prints the public half, for `seal --to`.

  pocketid_inbox.py install --env /etc/paws.env --prefix PAWS --client-id muddypaws \\
          --redirects "https://muddypaws.marctew.co.uk/auth/callback http://192.168.4.76:8796/auth/callback" \\
          --sealed /root/.pocketid-inbox/sealed.b64 [--issuer https://auth.marctew.co.uk] [--replace]
      Opens what `seal` printed (saved in the inbox as --sealed) and adds the four <PREFIX>_OIDC_ lines to the env
      file, keeping its owner and mode and a dated backup beside it. If the file has <PREFIX>_OIDC_ lines already,
      it stops, unless --replace (a new secret): then they're replaced. The secret is never printed. The inbox is
      removed at the end, whatever happens, so a key pair is only ever used once. Restart the app afterwards.

Settings (for tests): POCKETID_INBOX.
"""
import argparse
import datetime
import os
import re
import shutil
import subprocess
import sys
import tempfile

INBOX = os.environ.get("POCKETID_INBOX", "/root/.pocketid-inbox")
ISSUER = "https://auth.marctew.co.uk"
SECRET_SHAPE = re.compile(r"[A-Za-z0-9._~+/=-]{16,512}")


class Stop(Exception):
    pass


def start():
    if os.path.exists(INBOX):
        shutil.rmtree(INBOX)
    old = os.umask(0o077)
    try:
        os.makedirs(INBOX, mode=0o700)
        key = os.path.join(INBOX, "key.pem")
        subprocess.run(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:3072", "-out", key],
                       check=True, capture_output=True)
        return subprocess.run(["openssl", "pkey", "-in", key, "-pubout"], check=True, capture_output=True,
                              text=True).stdout
    finally:
        os.umask(old)


def open_sealed(sealed_file):
    import base64
    try:
        with open(sealed_file, encoding="ascii") as f:
            sealed = base64.b64decode(f.read().strip(), validate=True)
    except (OSError, ValueError) as e:
        raise Stop(f"Can't read the sealed secret in {sealed_file} ({e}).") from None
    r = subprocess.run(["openssl", "pkeyutl", "-decrypt", "-inkey", os.path.join(INBOX, "key.pem"),
                        "-pkeyopt", "rsa_padding_mode:oaep", "-pkeyopt", "rsa_oaep_md:sha256"],
                       input=sealed, capture_output=True)
    secret = r.stdout.decode("ascii", errors="replace").strip()
    if r.returncode or not SECRET_SHAPE.fullmatch(secret):
        raise Stop("It didn't open into a client secret: sealed for another key pair, or damaged. "
                   "Start again (`start` here, then `seal` on 707).")
    return secret


def install(env, prefix, client_id, redirects, sealed_file, issuer=ISSUER, replace=False):
    try:
        try:
            with open(env, encoding="utf-8") as f:
                lines = f.read().splitlines()
        except FileNotFoundError:
            raise Stop(f"There's no {env}.") from None
        ours = re.compile(rf"^{re.escape(prefix)}_OIDC_[A-Z_]+=")
        if any(ours.match(line) for line in lines) and not replace:
            raise Stop(f"{env} has {prefix}_OIDC_ lines already; nothing changed. --replace puts in the new ones.")
        secret = open_sealed(sealed_file)
        kept = [line for line in lines if not ours.match(line)]
        while kept and not kept[-1].strip():
            kept.pop()
        note = f"# Sign in with Pocket ID (APP-STANDARD 14): the Pocket ID client {client_id}."
        if note not in kept:
            kept += ["", note, f"# If the secret is ever lost: pocketid-app new-secret {client_id} --apply on 707, "
                                "then seal it here with --replace."]
        kept += [f"{prefix}_OIDC_ISSUER={issuer}", f"{prefix}_OIDC_CLIENT_ID={client_id}",
                 f"{prefix}_OIDC_CLIENT_SECRET={secret}", f"{prefix}_OIDC_REDIRECTS={redirects}"]
        st = os.stat(env)
        backup = f"{env}.bak-{datetime.date.today():%Y%m%d}"
        if not os.path.exists(backup):
            shutil.copy2(env, backup)
            os.chown(backup, st.st_uid, st.st_gid)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(env) or ".", prefix=".pocketid-")
        try:
            os.fchmod(fd, st.st_mode & 0o7777)
            os.fchown(fd, st.st_uid, st.st_gid)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write("\n".join(kept) + "\n")
            os.replace(tmp, env)
        except BaseException:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise
        return f"{'Replaced' if replace else 'Added'} the four {prefix}_OIDC_ lines in {env} (backup {backup}). Restart the app."
    finally:
        shutil.rmtree(INBOX, ignore_errors=True)


def _prefix(value):
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*", value):
        raise argparse.ArgumentTypeError("the prefix is upper case, as PAWS")
    return value


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("start")
    ip = sub.add_parser("install")
    ip.add_argument("--env", required=True)
    ip.add_argument("--prefix", required=True, type=_prefix)
    ip.add_argument("--client-id", required=True)
    ip.add_argument("--redirects", required=True)
    ip.add_argument("--sealed", required=True)
    ip.add_argument("--issuer", default=ISSUER)
    ip.add_argument("--replace", action="store_true")
    a = p.parse_args(argv)
    try:
        if a.cmd == "start":
            print(start(), end="")
        else:
            print(install(a.env, a.prefix, a.client_id, a.redirects, a.sealed, a.issuer, a.replace))
    except Stop as e:
        print(f"Stopped: {e}", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as e:
        print(f"Stopped: openssl failed ({(e.stderr or b'').decode(errors='replace').strip()[:200]})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
