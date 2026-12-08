# Pocket ID rollout: one spec per app

Hand each agent `00-COMMON.md` plus its app's spec. Written 8 Dec 2026; HomeForm and Muddy Paws already have Pocket ID.

| Order | App | Spec | Size | Waits for | Ask Marc first |
|---|---|---|---|---|---|
| 1 | Box Office (459) | `boxoffice.md` | small: a port of Muddy Paws | – | group |
| 1 | Docket (414) | `docket.md` | medium: the first single-password app; writes that detail into APP-STANDARD 14 | – | group (maybe `homelab`) |
| 2 | Layer Lapse (510) | `layerlapse.md` | small to medium: no updater, Authlib from apt | Docket | group; apt install |
| 2 | PodBridge (456) | `podbridge.md` | large: part A hashes its plain-text password and adds a generation; part B is Pocket ID | part B: Docket | group |
| 2 | Encore (418) | `encore.md` | medium to large: its own cookie, no Flask session, optional password, JSON sign-in | Docket | open-mode rule; group; unit change |
| 2 | Binge Stats (406) | `binge-stats.md` | large: part A adds a lockout and an admin generation; part B, Tailwind markup and the tunnel callback | part B: Docket | live branch; admin only or viewers too; group |
| 3 | SafeHarbour (464) | `safeharbour.md` | small, LAN only | Docket | whether at all; group |
| 3 | Steve (997) | `steve.md` | small, LAN only | Docket | whether at all; group |
| 3 | The Back Room (455) | `backroom.md` | medium: no CSRF today | Docket | whether at all; group; apt install |
| 3 | Vital Signs (457) | `vital-signs.md` | medium: no CSRF, no generation, no env file | Docket | whether at all; group; unit change |

Not here: Control Room (APP-STANDARD 14: never depends on Pocket ID), claude-ops (it has Pocket ID as an extra only, with its own Starlette port, and its password always works: done by hand, not by this rollout), and DoorMan (it guards what's open to the internet: password only unless Marc decides otherwise).
