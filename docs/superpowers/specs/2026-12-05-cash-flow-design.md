# Cash Flow: personal finance, budgeting and credit app

**Status:** draft for Marc's approval, 5 Dec 2026.
**Working name:** Cash Flow ("Cash **Flow**"). Marc can rename it; nothing below depends on the name.
**Builds on:** `APP-STANDARD.md`, `DESIGN-SPEC.md` and `API-STANDARD.md` in `marctew/design-uniformity`. Where this spec is silent, those win; where they're silent, copy The Back Room (stack) and Muddy Paws (secrets, ingest).

---

## 1. Why

Marc is about to take a pay cut, and by his own account his money management is already poor. An ex gratia payment when he leaves Premier should clear most of his current debt, and he wants to rebuild his credit rating afterwards.

What goes wrong today:
- **Food** (groceries and eating out) has no real budget.
- **He covers more of the household bills and purchases** than his partner, because he earns more. Finances are separate; she manages her own side well. That gap narrows after the pay cut.
- Nothing tells him in time. Any tool he has to remember to open won't work; it has to **push to his phone**.

**Success looks like:** on any day Marc knows what he can safely spend until payday; food stays within a weekly number; no card payment is ever late; card utilisation sits low when statements are cut; the ex gratia payment goes where it does the most good; and his credit score trends up.

## 2. Goals, non-goals, anti-goals

**Goals**
1. **Safe to spend until payday:** one number, always current.
2. **Weekly food budget**, split into groceries and eating out, with alerts as it runs down.
3. **Bills and due dates:** every regular outgoing and every card payment, with ntfy reminders.
4. **Credit health:** utilisation per card and overall, warned *before* each statement date; on-time payment tracking; a hard-search log; a monthly credit score entered by hand, shown as a trend.
5. **Debt:** balances, APRs, a plan for the ex gratia lump sum, and a payoff projection for whatever's left.
6. **Shared costs:** tag a transaction as "shared household" so Marc can see what he's covering. No settle-up, no second person.
7. **ntfy** for everything that needs Marc's attention, plus a weekly summary.

**Non-goals**
- Sarah, multi-user or joint finances. One person: Marc (single-password login, `APP-STANDARD.md` 4).
- Making payments or transfers, with one exception: topping up a Monzo pot (5.4).
- Investments, pensions, tax returns.
- Perfect categorisation. Good enough to drive the budgets is enough.
- Home Assistant. Marc explicitly prefers ntfy. The `/api/v1/` status (section 9) is there if anything wants it later.

**Anti-goals** (it fails if it does these, even if it technically works)
- A dashboard Marc has to remember to open.
- Noisy alerts. If ntfy fires so often he mutes it, the app has failed. Every alert has a cap (section 6).
- Anything that nudges him to **close old credit cards**. Clearing a card and keeping it open is the default advice everywhere in the app.
- Finance data leaking through the Cloudflare cache (`APP-STANDARD.md` 12, the Encore lesson), or bank keys stored anywhere but the secretbox.

## 3. Constraints

- **Stack:** `APP-STANDARD.md` 1 exactly. Python 3, Flask, server-rendered Jinja, gunicorn with one worker and many threads, systemd, one LXC, SQLite in `/var/lib/cash-flow/`, no Docker, no build step.
- **Accounts and how each gets in:**

| Account | Type | How | Notes |
|---|---|---|---|
| Monzo | current account (pay lands here), pots, Flex | Monzo developer API (OAuth) | Re-approve in the Monzo app every 90 days. Full history is only available for 5 minutes after each approval, then just the last 90 days. |
| Chase UK | current/saver | Enable Banking (Open Banking AIS) | Consent lasts about 90 days (set by the bank). A new consent usually returns at least 90 days of history. |
| Capital One UK | credit card | Enable Banking | As above. Check whether it reports a credit limit. |
| Zable | credit card | **CSV import or manual balance entry** | Probably not on Open Banking. Builder checks Enable Banking's list first. |

**How Marc uses them (5 Dec 2026):** pay goes into the **Monzo current account**, which is the spending account. He clears **Capital One and Zable in full** each month. He uses **Monzo Flex** and doesn't clear it at the moment. **Chase** is usually empty: Marc moves money into it from Monzo for big purchases, for Chase's cashback. So a Monzo → Chase transfer is internal (not spending), the purchase on Chase is the spending and is categorised as normal, and Chase's balance is money already set aside, so it isn't counted in safe to spend (a Settings switch changes that). Chase cashback goes in its own **Cashback** category, counted as income.

**Monzo Flex** is credit on his file, so it's treated as a credit account throughout: utilisation, due dates, the debt plan and the lump-sum planner. Flex is instalment plans (some interest-free, some not) collected automatically from the current account each month, not a revolving minimum payment. **Builder checks** whether the Monzo API returns the Flex account, its balance, limit and instalments; if not, Flex is a manual account (balance, limit, monthly payment, APR per plan) that Marc updates.

- **Enable Banking** needs an app registered in its control panel with an RSA key pair (requests are signed JWTs) and a redirect URL. Its free tier covers personal use with your own accounts. The private key is a secret (secretbox, `APP-STANDARD.md` 11).
- **Tunnel exposure:** none needed for version 1. Monzo is polled (5.1), so no inbound webhook. OAuth redirects come back to the browser, so a LAN or Tailscale URL works if each provider accepts it as a redirect URL. **Builder checks:** Enable Banking may insist on `https`. If so, either put the app on the tunnel (with section 13's rules and the login), or use a Tailscale HTTPS name.

## 4. Approaches considered

| | Approach | Trade-off | Verdict |
|---|---|---|---|
| A | Firefly III (imports, budgets, debts) plus a small add-on service for ntfy, utilisation and the Monzo pot | Less to build, but a busy accountant-style UI, logic split over two systems, and tied to Firefly's model | Rejected |
| **B** | **Custom Flask app to Marc's app standard** | More to build, and the app manages bank consents itself; but exactly what's needed, in the shared look, easy to extend | **Chosen by Marc** |
| C | Actual Budget | Its UK bank sync depends on GoCardless Bank Account Data, which has likely stopped taking new users, and it has nothing on credit building | Ruled out |

Marc picked B because the things that will change behaviour (food alerts, statement warnings, payday countdown) would be add-ons to A anyway, and he wants a UI he'll actually open.

## 5. How it works

### 5.1 Sync

Background jobs start in `start_workers()`, each with a `"running"` flag listed in `/healthz` `busy` (`APP-STANDARD.md` 3).

- **Monzo:** poll every 5 minutes for transactions since the last one seen, plus balances and pots. *(Builder's call, made in this spec: polling avoids exposing a webhook on the tunnel, and a 5-minute delay is fine for budget alerts. Webhooks can come later if wanted.)*
- **Enable Banking accounts:** poll balances and transactions every 3 hours, within each bank's daily access limit (Open Banking typically allows 4 unattended reads a day). Builder checks the limit for each bank and schedules within it.
- **Fallback for any account** *(builder's call)*: if Enable Banking can't serve Chase or Capital One (not listed, not on the free tier, or too few reads a day), that account uses the same CSV and manual-balance route as Zable. So build the importer as a provider interface (`monzo`, `enable_banking`, `csv`, `manual`), not as one hard-wired Enable Banking integration. Missed-payment detection on a manual account relies on Marc's import, and the alert says so.
- **Zable:** a CSV upload page, with a column-mapping step remembered per account, and/or "set balance" for when there's no CSV.
- **Deduplication:** on the provider's transaction ID. Where there isn't one (CSV, some Open Banking pending items), use a hash of (account, date, amount, description). Pending transactions are replaced when they settle.
- **Backfill on reconnect:** straight after any (re)approval, pull the full history available. For Monzo, do it inside the 5-minute window. Fill the gap and deduplicate.
- **Balances are the truth.** Every sync stores the balance the bank reports. If the transactions don't add up to it, show a quiet "doesn't reconcile" marker on that account.
- **Consent expiry:** store each connection's expiry. ntfy at 7 days, 2 days and on the day, each with a link to the reconnect page. Once lapsed, one reminder a day. Each account shows "Last synced 2h ago" (`DESIGN-SPEC.md` 15 relative time), and anything over 24 hours old shows in the warning tone.

### 5.2 Categories

- A small fixed set to start: Groceries, Eating out, Bills, Transport, Shopping, Entertainment, Personal care, Debt payments, Transfers (excluded from spending), Income, Other. Marc can add more.
- **Auto-categorise:** Monzo's own category first, then Marc's rules (merchant or description contains → category). Re-categorising a transaction offers "always do this for <merchant>", which makes a rule.
- **Transfers between Marc's own accounts** (Monzo ↔ Chase, card repayments) are detected by matching amount and date across accounts, and excluded from spending.
- A **shared household** tag sits separately from the category, on any transaction. *(Builder's call:)* the Spending page shows the monthly total of shared spending, by category. Money Marc receives towards shared costs can be tagged **shared contribution**: it's left out of income and shown as a net figure ("shared £640, contributions £200, net £440"). There's no expected split and no settle-up.

### 5.3 Safe to spend until payday

- **Payday:** Marc sets the rule (for example "last working day of the month", or a fixed date with weekend/bank-holiday handling) and which account his pay lands in. Bank holidays come from the GOV.UK bank holidays JSON, cached.
- **Safe to spend** = balance of the spending account(s), minus bills due before the next payday that come out of those accounts, minus the minimum (or planned) card payments due before payday, minus whatever's left of this week's food budget and the remaining weeks' food budgets until payday.
- **Which balances count:** only accounts Marc marks as "spending" in Settings. The default is the Monzo current account alone. Pots and savers are excluded unless he marks them.
- **Card spending** *(builder's call, made in this spec)*: each card has a mode, **pay in full** or **paying down**. On a pay-in-full card, spending since the last statement is subtracted from safe to spend straight away, because that money is already committed even though it hasn't left an account yet. On a paying-down card, only the planned or minimum payment due before payday is subtracted. Defaults: Capital One and Zable are **pay in full**; Monzo Flex is **paying down**, and its next monthly instalment is subtracted if it's collected before payday.
- **Food pot on** *(builder's call)*: the food money has already left the spending account, so the remaining food budget isn't subtracted again. Spending from the pot still counts against the weekly food budget, by category, as usual.
- Shown as one big number with a "per day" figure under it, on the Today page and in the API status.

### 5.4 Food budget

- A **weekly** budget (Monday to Sunday) for Groceries and for Eating out, each with its own limit.
- "Food left this week" for each, on Today.
- **Optional Monzo pot:** on payday (or every Monday), top a chosen pot up to the week's or month's food amount using the Monzo API's pot deposit. This is the only money movement the app ever makes. It's off until Marc turns it on, and the setting says exactly what it does: "Moves money from your Monzo current account into the pot you pick. Nothing else is ever moved."

### 5.5 Bills

- A bills list: name, amount, account, day of month (or rule), category. Bills are **suggested** from recurring transactions (same merchant, similar amount, monthly). Marc confirms them; nothing is added silently.
- Monzo direct debits and standing orders can seed the list if the API provides them. The builder checks.
- A calendar/list view of the next 31 days.
- If a bill hasn't appeared within 3 days of its date, or comes in more than 10% above its usual amount, send ntfy.

### 5.6 Credit health

Per credit card (Capital One, Zable, Monzo Flex, and any others):
- **Marc enters:** credit limit (unless the bank reports it), statement day, payment due day, APR, and whether a direct debit is set up (and for what: minimum, fixed amount or full balance).
- **Utilisation** per card and overall, as current balance ÷ limit.
- **Before-statement warning:** 3 days before a statement date, if that card's utilisation is over Marc's threshold (default **25%**), send ntfy: "Capital One statement on 12 Dec. Balance £640 of £1,500 (43%). Paying £265 before then gets it under 25%."
- **Payment due:** ntfy 3 days before every card's due date if no direct debit is recorded, or as a heads-up if there is one. After the due date, check that a payment arrived; if it didn't, send an urgent ntfy.
- **On-time record:** a simple monthly tick per card, from detected payments.
- **Hard searches:** a log (date, lender, product, accepted?). Today shows "2 in the last 6 months".
- **Credit score:** a monthly manual entry (source: ClearScore, Experian, Equifax; score; date), drawn as a line chart. A reminder on the 1st of each month.
- **Tips:** short, fixed, accurate copy where it's relevant: keep cleared cards open, be on the electoral roll, keep utilisation low on statement day, space out applications. No other advice engine.

### 5.7 Debt and the lump sum

- **Debts:** every card plus any loans (manual: lender, balance, APR, minimum payment, end date). Card balances come from sync.
- **Lump-sum planner:** Marc enters the amount he expects (the ex gratia payment) and an amount to keep back as a buffer. The app suggests an allocation: highest APR first, each card cleared to £0, and **"keep open"** marked on every cleared card. Interest-bearing Flex plans are prime candidates; interest-free Flex plans come last, since clearing them early saves nothing. Marc can adjust it, and it shows what's left over or still owed.
- **Payoff projection** for what remains: the avalanche method by default, with snowball as an option. Monthly amount set by Marc. Shows each debt's payoff date and the total interest.
- **Tax note** (fixed copy): the first £30,000 of a genuine ex gratia termination payment is normally tax-free; pay in lieu of notice is taxed as normal pay. Check the settlement letter. Information only, no calculation.

### 5.8 Weekly summary

Sunday at 18:00 (configurable), one ntfy: spent this week against budget for each food line, safe to spend until payday, bills due in the next 7 days, any card over the utilisation threshold, and any connection needing re-approval.

## 6. ntfy

- Self-hosted server per `API-STANDARD.md` 8, with the app's own write-only token (secretbox). Settings has a topic, and a **Send test** button.
- Priorities: urgent for a missed card payment; high for a statement warning or a lapsed connection; default for everything else.
- **Caps:** each alert type fires at most once per subject per period (a food line's 75% alert once a week; a statement warning once per statement). A global quiet time (default 22:00–07:00) holds everything except urgent ones until morning.
- Every alert has a click URL to the relevant page.
- Alert types, each with its own on/off switch in Settings: food 75%/100%, safe-to-spend below £X, bill late or higher than usual, statement utilisation, payment due, payment missed, consent expiring or lapsed, sync failing for over 24 hours, weekly summary, monthly score reminder.

## 7. Pages

Nav (5 for phones, `DESIGN-SPEC.md` 6): **Today**, **Spending**, **Bills**, **Credit**, **Debt**. Settings goes in the sidebar footer, or under More.

```
Today
┌──────────────────────────────────────────────┐
│  Safe to spend until payday (Fri 30 Jan)      │
│  £412            ≈ £16 a day · 25 days        │
├──────────────┬───────────────────────────────┤
│ Groceries    │ £38 left of £90 this week ▓▓▓░ │
│ Eating out   │ £5 left of £30          ▓▓▓▓░ │
├──────────────┴───────────────────────────────┤
│ Next 7 days: Council tax £168 Tue · Capital   │
│ One due Thu (DD set) · Zable statement Sat 31%│
├──────────────────────────────────────────────┤
│ Accounts  Monzo £1,204 · 5m ago               │
│           Chase £230 · 2h ago                 │
│           Capital One –£640 / £1,500 (43%)    │
│           Zable –£120 / £500 (24%) · CSV 6d   │
└──────────────────────────────────────────────┘
```

- **Spending:** the transaction list (filter by account, category, shared tag, date), inline re-categorise, rules, and a monthly category breakdown chart.
- **Bills:** the next 31 days, the bills list, suggested bills waiting for confirmation.
- **Credit:** a card for each credit card (utilisation bar, statement and due dates, DD status), the score chart, the hard-search log, the tips.
- **Debt:** debts table, lump-sum planner, payoff projection chart.
- **Settings:** connections (connect/reconnect each bank, expiry, last sync), payday rule, budgets, alert switches and thresholds, ntfy, API tokens, password, Design system card last (`APP-STANDARD.md` 4).

The look follows `DESIGN-SPEC.md` throughout: components from section 7, charts from section 11, writing from section 15 (£, 4 Nov 2026, 24-hour times). Money figures use en-GB grouping and two decimals in tables; whole pounds in headline numbers.

**Accent:** no category fits perfectly. **Builder's default: Home (teal)**, since it's a personal household app; Marc can override. Green is banned as an accent (`DESIGN-SPEC.md` 3.3) even though it's the obvious "money" colour.

## 8. Data (outline, not final)

`accounts` (provider, external id, name, type current/savings/credit, currency, credit_limit, statement_day, due_day, apr, dd_type, connection_id, last_synced_at, balance, balance_at) · `connections` (provider, status, consent_expires_at, last_error) · `transactions` (account, external_id, dedupe_hash, booked_at, amount_pence, description, merchant, category, shared bool, pending bool, transfer_pair_id) · `categories` · `rules` · `bills` · `budgets` · `debts` (for loans not covered by an account) · `lump_sum_plan` · `credit_scores` · `hard_searches` · `alerts_sent` (type, subject, period, sent_at, for caps) · `settings` · `events` (`API-STANDARD.md` 8).

All money is stored as **integer pence**. Times are stored in UTC and shown in Europe/London.

## 9. Outside API (phase 5)

Per `API-STANDARD.md`, LAN only:
- `/api/v1/status`: headline "£412 safe to spend until Fri 30 Jan"; counts for safe_to_spend, groceries_left, eating_out_left, bills_next_7d, max_utilisation (warning tone over the threshold).
- Feeds: `upcoming` (bills and card dates, next 14 days) and `alerts`.
- So Docket's briefs (and a Vital Signs screen, if wanted) can show the number without Marc opening the app.

## 10. Build order

1. **Skeleton and sync:** app standard shell, login, secretbox, Monzo OAuth and polling, Enable Banking connect and polling, Zable CSV, transactions list, deduplication, backfill, consent expiry tracking and its ntfy alerts.
2. **Spending:** categories, rules, transfer detection, shared tag, weekly food budgets with alerts, payday rule, safe to spend, Today page.
3. **Bills and credit:** bills with suggestions, statement and due-date alerts, utilisation, hard searches, score entry, weekly summary.
4. **Debt:** lump-sum planner and payoff projection.
5. **API and pot top-up:** `/api/v1/` status and feeds; optional Monzo food pot top-up.

Phase 1 alone is worth deploying: knowing every balance in one place, with sync health, is the foundation for everything else.

## 11. Left to the builder

- Exact Enable Banking setup (redirect URL rules, ASPSP names for Chase UK and Capital One UK, credit-limit availability, daily access limits).
- Whether Zable is on Enable Banking after all.
- Which Monzo endpoints give direct debits and standing orders.
- Transfer-matching tolerances, recurring-bill detection thresholds.
- Table and index detail, the page layouts within the design system's components, the app icon glyph.
- Tests: deduplication, transfer detection, safe-to-spend arithmetic around paydays, weekends and bank holidays, utilisation warnings, alert caps, and `tests/test_caching.py` per `APP-STANDARD.md` 12.
