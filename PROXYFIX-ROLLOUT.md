# Brief: the ProxyFix fix, app by app

For a Claude Code session working through every app on the standard, one at a time. Written 8 Dec 2026, from `COMPLIANCE.md` v1.26 and `APP-STANDARD.md` 4 and 9. Read those two sections first; they're the rule, this is the plan.

## What and why

Every Flask app behind cloudflared wraps itself in Werkzeug's `ProxyFix`. The old standard line was:

```python
ProxyFix(app.wsgi_app, x_proto=1, x_host=1)
```

`ProxyFix` defaults to `x_for=1`, so that also trusts `X-Forwarded-For`, and `request.remote_addr` becomes whatever the client sends. Anyone can then:

- dodge the per-address login lockout by sending a new made-up address each try (APP-STANDARD 4 and 9);
- pass a "private addresses only" check by sending `X-Forwarded-For: 192.168.1.10`.

The line is now:

```python
ProxyFix(app.wsgi_app, x_for=0, x_proto=1, x_host=1)
```

It's in each app's own code, not a design file, so the updater never fixes it.

**The catch that makes this more than one line.** With `x_for=0`, every request through the tunnel has `remote_addr` set to cloudflared's address on LXC 702, which is private. So after the change, two things that were quietly right can turn wrong:

1. **A "home network only" check** (usually `/setup`) that only asks whether `remote_addr` is private would now let in anyone through the tunnel. APP-STANDARD 9: it must also refuse any request carrying `CF-Connecting-IP` or `CF-Ray`.
2. **The lockout** keyed on `remote_addr` would put everyone using the tunnel under one address, so one person's wrong passwords lock everyone out. APP-STANDARD 9: the key is `CF-Connecting-IP` when the request came through the tunnel, otherwise `remote_addr`.

Check both in every app, and fix them in the same change if they're wrong. An app with neither (no login of its own, no home-network check) only needs the line.

## The apps

In this order, lowest risk first (the household's daily apps last, when the pattern is settled). The repo for each is the likeliest match in `marctew/`; confirm it against the repo's own `CLAUDE.md` before changing anything, and use the live branch, LXC and deploy command that file gives.

| # | App | LXC | Repo (check) | Notes |
|---|---|---|---|---|
| 1 | Layer Lapse | 510 | `LayerLapse` | |
| 2 | The Back Room | 455 | `backroom` | |
| 3 | PodBridge | 456 | `PodBridge` | |
| 4 | Vital Signs | 457 | `vital-signs` | |
| 5 | Encore | 418 | `Encore` | |
| 6 | Binge Stats | 406 | `Binge-Stats` | Has its own shell; may not be laid out like the others |
| 7 | Box Office | 459 | `BoxOffice` | |
| 8 | Docket | 414 | `docket` | Marc's reminders: deploy when nothing is due in the next few minutes |
| 9 | SafeHarbour | 464 | `SafeHarbour` | Backups: don't deploy while a backup is running (its `/healthz` or the app says) |
| 10 | Control Room | 996 | `controlroom` | Starts the other guests: deploy only when Marc is around to notice |
| 11 | Muddy Paws | 458 | `muddypaws` | Has `PAWS_TRUST_PROXY` choosing whether to wrap at all, and `client_addr()` / `from_home_network()` in `paws/auth.py` already do both checks above. `update.sh` refuses mid-walk: try again later, never `--force` |
| 12 | HomeForm | 460 | `homeform` | Live branch is `flask`, not `main` |
| – | claude-ops | – | `claude-ops` | Only if it uses ProxyFix. It's how the lab is fixed when something's wrong: change nothing else, and ask Marc before deploying it |
| – | Steve | 997 | `steve` | Being ported to the standard; if the port isn't finished, leave a note for it and skip |
| ✓ | DoorMan | 706 | `doorman` | Built with `x_for=0`; nothing to do |

Repos that aren't on the standard (FileBox, load-in, webtv and the rest) are out of scope. If one turns up with `ProxyFix` and the old line, list it in the final report; don't change it.

## For each app

1. **Attach and read.** `add_repo` the repo (push access), clone it, read its `CLAUDE.md`. Note the live branch, the LXC, the deploy command and how its tests run. Work on the session's own branch (`claude/...`), never on the live branch directly.
2. **Find it.** `grep -rn "ProxyFix\|remote_addr\|X-Forwarded-For\|CF-Connecting-IP\|CF-Ray" --include=*.py .`, leaving out `du_*.py` (the updater's files: never edit them). Note:
   - the `ProxyFix(...)` line, and any setting that decides whether it's applied;
   - every use of `remote_addr` and what it's for (lockout, home-network check, logging, rate limits);
   - whether there's a lockout, and what its key is;
   - whether there's a home-network check, and whether it refuses `CF-Connecting-IP`/`CF-Ray`.
3. **Run the tests first,** before changing anything, and write down any that already fail. Don't fix those as part of this; list them in the report.
4. **Change it.**
   - The line becomes `ProxyFix(app.wsgi_app, x_for=0, x_proto=1, x_host=1)`. Keep `x_proto` and `x_host` exactly as they were if they differ (some apps may have `x_prefix`): only `x_for` changes.
   - If the lockout keys on `remote_addr` alone: key it on `CF-Connecting-IP` when present, else `remote_addr`, as Muddy Paws' `client_addr()` does.
   - If a home-network check only looks at `remote_addr`: make it refuse any request carrying `CF-Connecting-IP` or `CF-Ray` first, as Muddy Paws' `from_home_network()` does.
   - Nothing else. No tidying, no other fixes, however tempting; list them in the report instead.
5. **Add the test** (the repo's `CLAUDE.md` says every change to the server's logic gets one). Adapt it to the app's `conftest.py`. The app must be built with ProxyFix switched on: if the fixture turns the trust setting off, turn it on for this test.

   ```python
   from flask import request

   def test_x_forwarded_for_is_not_trusted(app):
       """APP-STANDARD 4: ProxyFix with x_for=0. The scheme and host still come from cloudflared's headers,
       but the address never comes from X-Forwarded-For, which anyone can send."""
       seen = {}

       @app.before_request
       def _grab():
           seen.update(addr=request.remote_addr, scheme=request.scheme, host=request.host)

       app.test_client().get("/healthz", environ_base={"REMOTE_ADDR": "192.168.4.20"},
                             headers={"X-Forwarded-For": "8.8.8.8", "X-Forwarded-Proto": "https",
                                      "X-Forwarded-Host": "app.marctew.co.uk"})
       assert seen == {"addr": "192.168.4.20", "scheme": "https", "host": "app.marctew.co.uk"}
   ```

   Use any path every request passes through if `/healthz` is open-ended in that app (some answer 404 to the tunnel). If the app has a lockout, also test that a wrong password sent with `CF-Connecting-IP: 203.0.113.9` counts against that address and not against `remote_addr`. If it has a home-network check, test that a private `remote_addr` with `CF-Connecting-IP` set is refused.
6. **Run the whole suite.** Everything that passed before passes now, plus the new tests.
7. **Commit and push the branch**, with a message saying what changed and why (cite APP-STANDARD 4 and 9).
8. **Merge and deploy.** Before the first app, ask Marc once whether he's happy for you to merge and deploy each app yourself when:
   - the diff is only the ProxyFix line, the lockout or home-network fixes above, and the tests;
   - the whole suite passes;
   - nothing in the app's notes column says to wait.

   With that yes, fast-forward the live branch and deploy with the command the app's `CLAUDE.md` gives, through claude-ops (`ssh_exec_background`, then `ssh_job_status`). Anything outside those conditions: stop and ask Marc about that app, with the diff.
9. **Check it live.** The app's `/healthz` answers healthy at the new commit; its public address loads through the tunnel, and you can still sign in (if it has a login, use the LAN address to check with `curl`/Python and leave the tunnel check to Marc). If a deploy fails or the app comes back unhealthy, roll back to the previous commit with the same deploy command, tell Marc, and stop the run.
10. **Record it** in design-uniformity's `COMPLIANCE.md`, in the v1.26 section's table: one row per app (date, the commit, what was fixed, what's left), and take it off the "Every app on the standard" row's list. Commit that on the session's branch at the end of the run, and ask Marc before pushing it to `main`.

Then the next app.

## Ground rules

- **One app at a time,** start to finish, before the next.
- **Never edit what the updater owns:** `du_*.py`, `static/design/`, `templates/macros/icons.html`, `templates/partials/` and `docs/design/` in every app.
- **Secrets stay where they are.** Don't read `/etc/<app>.env` or print anything from it; this change never needs it.
- **Don't change claude-ops, Pocket ID (707), cloudflared (702) or Cloudflare settings.**
- **Stop and ask** if an app doesn't use ProxyFix at all but is behind the tunnel (something else is handling the headers, such as gunicorn's `forwarded_allow_ips`), if an app's tests can't run, or if the fix would need more than the three changes above.

## Report at the end

A table, one row per app: done (the commit on the live branch, deployed and healthy), skipped (why), or stopped (what's needed from Marc). Then, separately: tests that were already failing, anything else noticed but not touched, and the COMPLIANCE commit waiting to go to `main`.
