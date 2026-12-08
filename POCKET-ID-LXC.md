# Building the Pocket ID LXC

How Pocket ID was built for single sign-on (`APP-STANDARD.md` 14): Pocket ID on its own LXC, at `https://auth.marctew.co.uk`, through the tunnel. Written 8 Dec 2026; check the env names against the docs for the Pocket ID version you download (2.x when this was written).

Marc does the Proxmox, Cloudflare and Pocket ID web steps; Claude does the in-container steps through claude-ops. Each step says who.

## 0. Decide first

| | Value |
|---|---|
| VMID | 707 (next free in the 70x networking range, beside cloudflared 702 and DoorMan 706) |
| Hostname | `PocketID`, tag `security` (as Vaultwarden) |
| IP | 192.168.4.99 (reserved in IPAM 8 Dec) |
| Public URL | `https://auth.marctew.co.uk` |
| Port | 1411 (Pocket ID's default) |
| Template | Ubuntu 24.04, as the other app LXCs |
| Size | 1 core, 512 MB RAM, 256 MB swap, 4 GB disk |
| Unprivileged | yes |
| Features | none: no Docker, so no nesting or keyctl |
| Shares | none: it doesn't use Unraid |

## 1. Create it (Marc, Proxmox)

1. Create the LXC with the values above. **Leave it stopped**, and `onboot=0` (Control Panel starts it, step 8).
2. Tell Claude the VMID.

## 2. Static IP (Claude, then Marc)

1. Claude: `ipam_assign_static(<vmid>)` without confirm, shows the plan (IP and DNS name), then confirms once Marc agrees.
2. Marc: start the LXC.
3. Claude: `ipam_assign_static(<vmid>)` again without confirm. If `current_ips` isn't the reserved IP, show the plan and confirm (it fixes the lease and reboots).
4. Marc: pair it in the claude-ops web UI (Hosts → Pair) **with full sudo**, and say when it's done.
5. Claude: check it's reachable in `ssh_list_hosts`.

## 3. Update and prepare (Claude, claude-ops)

1. The standard safe upgrade, with `ssh_exec_background`:

   ```bash
   sudo -n apt-get update && DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a sudo -n apt-get -y -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold upgrade </dev/null
   ```

2. The service user and folders:

   ```bash
   sudo useradd --system --home-dir /var/lib/pocket-id --shell /usr/sbin/nologin pocket-id
   sudo install -d -o pocket-id -g pocket-id -m 750 /var/lib/pocket-id
   sudo install -d -o root -g root -m 755 /opt/pocket-id
   ```

## 4. Install the binary (Claude)

Download the latest release's `pocket-id_linux_amd64` from `github.com/pocket-id/pocket-id/releases` and check it against the release's `checksums.txt` (v2.19.3 on 8 Dec 2026):

```bash
cd /opt/pocket-id
VER=v2.19.3
B=https://github.com/pocket-id/pocket-id/releases/download/${VER}
curl -fsSLo /tmp/pocket-id_linux_amd64 $B/pocket-id_linux_amd64 && curl -fsSLo /tmp/checksums.txt $B/checksums.txt
(cd /tmp && grep ' pocket-id_linux_amd64$' checksums.txt | sha256sum -c -)
sudo install -m 755 /tmp/pocket-id_linux_amd64 /opt/pocket-id/pocket-id
echo "${VER}" | sudo tee /opt/pocket-id/VERSION
```

Run `./pocket-id --help` once to confirm it starts on this CPU. Updating later is the same download, then `systemctl restart pocket-id`; read the release notes first for anything that changes the database.

## 5. Settings (Claude, `ssh_write_file`)

**The encryption key** encrypts secrets in Pocket ID's database. Losing it means the database's secrets can't be read; changing it needs Pocket ID's `encryption-key-rotate` command first. A copy goes in Vaultwarden.

```bash
openssl rand -base64 48 | tr -d '\n' | head -c 32 | sudo tee /etc/pocket-id.key >/dev/null
sudo chown root:pocket-id /etc/pocket-id.key && sudo chmod 640 /etc/pocket-id.key
```

No newline at the end of the file: Pocket ID reads the key byte for byte.

`/etc/pocket-id.env`, `chmod 640 root:pocket-id`:

```ini
APP_URL=https://auth.marctew.co.uk
TRUST_PROXY=true
PORT=1411
ENCRYPTION_KEY_FILE=/etc/pocket-id.key
ANALYTICS_DISABLED=true
# Data (SQLite and uploads) lives under the working directory, /var/lib/pocket-id
```

`APP_URL` must be exactly the address people load: passkeys are tied to it. `TRUST_PROXY=true` because every request comes through cloudflared.

## 6. The service (Claude)

`/etc/systemd/system/pocket-id.service`:

```ini
[Unit]
Description=Pocket ID (single sign-on for Marc's apps)
After=network-online.target
Wants=network-online.target

[Service]
User=pocket-id
Group=pocket-id
EnvironmentFile=/etc/pocket-id.env
WorkingDirectory=/var/lib/pocket-id
ExecStart=/opt/pocket-id/pocket-id
Restart=on-failure
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
ReadWritePaths=/var/lib/pocket-id

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now pocket-id
sudo journalctl -u pocket-id -n 50 --no-pager
curl -fsS http://127.0.0.1:1411/.well-known/openid-configuration | head -c 300
```

Check that `/var/lib/pocket-id/data` now holds its database (`pocket-id.db`), and that the discovery document's `issuer` is `https://auth.marctew.co.uk`.

## 7. Cloudflare (Marc, or Claude through the Cloudflare tools)

1. **Tunnel:** the HomeServer tunnel is managed in Cloudflare (702 runs it with a token), so add the public hostname `auth.marctew.co.uk` → `http://192.168.4.99:1411` there, before the catch-all 404, and its proxied CNAME to the tunnel. Done by API 8 Dec.
2. **Zone rules (`APP-STANDARD.md` 13):**
   - [ ] `auth.marctew.co.uk` added to the shared rule "Apps: browsers keep each app's own Cache-Control" (the zone is at 10 Cache Rules, so no rule of its own).
   - [ ] `auth.marctew.co.uk` added to the shared "never keep anything but `/static/`" rule. If Pocket ID's assets aren't under `/static/`, that's fine: the rule only stops Cloudflare keeping them.
   - [ ] **No Cloudflare Access** on this hostname, and no Configuration Rule needed (only browsers and the apps' token calls use it).
3. **Pi-hole:** if anything asked for `auth.marctew.co.uk` before the DNS record existed, Unbound (`aggressive-nsec: yes`) keeps answering NXDOMAIN. On 703: `sudo unbound-control flush_zone marctew.co.uk && sudo pihole reloaddns`.
4. From a phone off Wi-Fi: `https://auth.marctew.co.uk` loads Pocket ID's page.
5. From an app LXC (HomeForm's, 460): `curl -4 -fsS https://auth.marctew.co.uk/.well-known/openid-configuration` works. That's the route every app's token exchange takes.

## 8. Boot and backups (Marc, Control Panel and Proxmox)

- [ ] **Control Panel:** on the Guests page, mark it expected (`expected=1`). On the Boot map, give it **first**: it doesn't need Unraid, and the apps need it.
- [ ] **Backups:** add it to the PBS job (Claude can plan this with `pve_backup_add`, then confirm). Control Room already alerts on a failed backup.

## 9. First admin and passkey (Marc, in a browser)

1. Open `https://auth.marctew.co.uk/setup` (Pocket ID's first-run page). **Only ever the `https://auth.` address, never `http://192.168.4.99:1411`:** passkeys don't work there, and setup only runs once. On 8 Dec it was done on the LAN address, which made the account but couldn't add a passkey; the fix was `pocket-id one-time-access-token marctew` on 707 (as the `pocket-id` user, in `/var/lib/pocket-id`, with `APP_URL` and `ENCRYPTION_KEY_FILE` set), which prints a one-use `/lc/` link valid for an hour and make the admin account: Marc, with your email.
2. Register a passkey **with Bitwarden** offering to save it, so it lives in Vaultwarden and works on every device. Then add a second sign-in route as a spare: the Mac's or iPhone's own passkey, or keep the one-time sign-in code route in mind (an admin can issue one from the user's page).
3. Settings in Pocket ID's admin:
   - [ ] App name "Marc's apps" (or similar) and a logo, so the sign-in page reads as yours.
   - [ ] Session length: long (it only affects how often Pocket ID itself asks; the apps keep their own 90 days).
   - [ ] Sign-ups off: only the admin adds people.
4. Groups: `household` (apps Marc and Sarah both use) and `homelab` (admin tools), with Marc in both (`APP-STANDARD.md` 14). The pilot started with a `homeform` group; it was replaced by these on 8 Dec.
5. **Don't add the HomeForm client yet.** That's part of the pilot, once `du_auth.py` exists. For the record, it will be:
   - Name: HomeForm, with its logo from `homeform/static/brand/`.
   - Callback URLs: `https://homeform.marctew.co.uk/auth/callback` and `http://192.168.4.79:8797/auth/callback`.
   - Logout callback: `https://homeform.marctew.co.uk/login` and `http://192.168.4.79:8797/login`.
   - PKCE on; allowed group `homelab` at first (`household` from 8 Dec).
   - Its client ID and secret go in HomeForm's `/etc/homeform.env` (`APP-STANDARD.md` 14), and the secret in Vaultwarden.

## 10. The admin API key and `pocketid-app` (for each new app)

`tools/pocketid_app.py` sets an app up in Pocket ID (`APP-STANDARD.md` 14). It lives on 707 as `/usr/local/sbin/pocketid-app` (root, 0755), copied from the release, and talks to Pocket ID's admin API on `127.0.0.1:1411`.

- **The key:** Pocket ID → Settings → API Keys → Add, named `pocketid-app on 707`, expiring after a year. It has Marc's full admin rights (v2.19 has no per-key scopes) and works from anywhere Pocket ID does, the tunnel included, so it's kept only on 707 and in no chat. Marc saves it from a console on 707 (`pct enter 707`), without it showing:

  ```bash
  umask 077 && read -rsp 'API key: ' k && printf '%s' "$k" > /etc/pocket-id-admin.key && unset k && echo && ls -l /etc/pocket-id-admin.key
  ```

- **When it expires** (8 Dec 2027 for the first), the script says Pocket ID refused the key: make a new one the same way. Delete the old key in Pocket ID if it's still listed.
- **Secrets** the script makes are in `/root/pocket-id-secrets/` (0700; each file 0600) until `pocketid-app seal` hands one to its app, which deletes it (`APP-STANDARD.md` 14). They aren't kept in Vaultwarden: a lost one is replaced with `new-secret`.
- **Updating it:** copy the new `tools/pocketid_app.py` from a release to `/usr/local/sbin/pocketid-app`. If Pocket ID's admin API changes in a new version, `pocketid-app list` is the quick check after updating Pocket ID.

## 11. Done when

- [ ] `systemctl status pocket-id` is active and survives a reboot of the LXC (started by Control Panel).
- [ ] `https://auth.marctew.co.uk` works from home and away; discovery `issuer` is that URL.
- [ ] An app LXC can fetch the discovery document.
- [ ] Marc can sign in with the Bitwarden passkey on the iPhone and the Mac.
- [ ] The encryption key and admin recovery route are in Vaultwarden.
- [ ] It's in Control Panel's boot map and the PBS job.
- [ ] Noted in Control Room's guest list with what it is, so nobody wonders what 'pocketid' does.
