# Deadline Ops — Endurance

[![tests](https://github.com/ilhambuilds/deadline-ops/actions/workflows/test.yml/badge.svg)](https://github.com/ilhambuilds/deadline-ops/actions/workflows/test.yml)

**Hackathon deadlines die on timezones, so this tool refuses ambiguous
input instead of guessing.** Paste an English or Indonesian announcement;
Deadline Ops extracts one strict deadline with a WIB/WITA/WIT/UTC table —
or refuses, with a reason, when the zone is missing, the date is
ambiguous, or the weekday is wrong.

**Discipline: Endurance** (Code Olympics Winter Championship 2026).
Build timeline, honestly logged: [BUILD_LOG.md](BUILD_LOG.md).

A complete command center for a solo builder juggling hackathons, bounties,
airdrops and game jams across Indonesian time zones. One system, end to end:
browser UI → REST API → SQLite → hash-chained audit log.

**Measured crash evidence:** 3 SIGKILL cycles mid-write, 369/369
client-counted creates survived restart, audit hash chain valid
(full table under Measured endurance evidence below).

**Live demo:** https://deadline-ops-d71.pages.dev/
(static localStorage mode only: no SQLite and no hash-chained audit there;
run the server below for the full API + SQLite system)

**Server-mode demo video:** https://youtu.be/fW_CkUvYark
(170 seconds, live full-screen recording of the local server with narration:
create and save a project, countdown in WIB/WITA/WIT/UTC, announcement
parser, calendar, reminders, templates, track tools, local assistant,
command palette, hash-chained audit log, Timeline/Table and export, all
from the same live API + SQLite data)

## Judge tour (60 seconds)

1. Open the live demo and click **Sample demo**, then open any project
   card: one deadline shown in WIB, WITA, WIT and UTC at once
2. Paste an announcement with no timezone into the parser: it refuses
   with a reason instead of guessing, then add the zone and it accepts
3. In server mode, open the audit log and run the tamper check: every
   write is hash-chained, and editing a stored row is detected, not hidden

That loop is the whole claim: strict input, four-zone truth, and a
record that survives being killed mid-write (measured soak below).

![Deadline Ops dashboard page](docs/deadline-ops-separate-pages-desktop.png)

![Deadline Ops AI assistant page on mobile](docs/deadline-ops-separate-pages-mobile.png)

![Deadline Ops track tools](docs/deadline-ops-track-tools-desktop.png)

## Run (one command)

```bash
python3 server.py            # http://127.0.0.1:8765
```

Standard library only. No install, no API keys. The dashboard **starts
empty** so you add your own deadlines first; **Load sample demo (optional)**
adds four neutral, clearly labelled sample projects with deadlines relative
to load time, without replacing your own projects. The same `index.html`
also works as a static live demo (localStorage mode) when hosted without
the API.

## Test (one command)

```bash
python3 -m unittest discover -s tests
```

212 tests: timezone conversion (WIB/WITA/WIT/UTC/offsets), refusal of
timezone-less and impossible deadlines, countdown urgency, validation,
filtering, CSV round-trip and hostile CSV, audit hash chain, full API
CRUD/seed/import/export/stats, XSS-as-data, `javascript:` URL refusal,
CSV formula-injection escaping, health score, 48-hour conflict detector,
ICS export escaping, PWA root-scope service worker, UI guards
(self-hosted Inter variable font, no Google Fonts request, mobile blur off,
focus/empty/skeleton states, professional inline SVG icons with no emoji icons),
command-palette search, the three templates, announcement parsing (EN/ID
including malam dayparts, weekday-verified, ambiguous/no-zone/date-only
refusal), submitted/judging never counted overdue or in conflicts,
export-to-import round-trip with duplicate skipping, field-scoped search,
ICS/CSV escape round-trips, capped stats conflicts, calendar month grouping,
reminder offsets (14d-30m, escalation, snooze, unknown-offset refusal), calendar week view + month summary/conflict days, assistant plan/calendar/audit/parser intents (EN/ID), audit tamper detail + filter/export, precision refusal repair, parser IANA/UTC+7/end-of-day/business-days + name/url/prize extraction, ICS VALARM + ICS import refusal, self-check and
crash-recovery soak, Focus/Today bucketing and
urgency sort, empty-by-default dashboard, neutral optional sample demo
(relative deadlines, notes/tags on every entry), and hardening regressions (out-of-range years,
corrupt stored rows, CSRF guards, 400-vs-500 split, no fake login UI), the four track tools (precision certificate + tamper verify, sprint line-cap stats, deterministic freestyle variants, endurance readiness actions), separate sidebar page views (one menu opens only its own page, legacy hashes still route), and Python/JS parity (the static mirror must accept and refuse exactly what the server core does).

## Measured endurance evidence

Crash-recovery soak, run 2026-12-19 on this codebase (measured output of
`python3 scripts/soak.py --seconds 20 --workers 8 --cycles 3`, not estimates):
8 concurrent workers create projects and read stats while the server is
killed with SIGKILL mid-write and restarted on the same SQLite database,
three cycles in a row.

| Measure | Result |
| --- | --- |
| Total run | 61.14 s (3 kill cycles × 20 s load, 8 workers) |
| Projects created (client-counted successes) | 369 |
| Stats reads | 349 |
| Client errors | 24 (the in-flight requests interrupted by each SIGKILL: 8 workers × 3 kills) |
| Projects present after final restart | 369 — every counted create survived |
| Corrupt rows skipped | 0 |
| Audit entries / hash chain valid | 369 / yes |
| SQLite integrity / journal mode | `ok` / WAL |
| Self-check after restart | ok |

A single 60-second cycle (`--seconds 60 --workers 8`) measured the same
shape: 362 created, 362 present after restart, 8 interrupted-request errors,
audit chain valid, integrity `ok`. Throughput is about 6 creates/second
under this load — the honest trade-off of a single-user system where every
write also appends to the hash-chained audit log; correctness under crash
is the claim, not raw write speed. Honest scope of the soak: it kills the
server *process* (SIGKILL) mid-write, it does not simulate OS crash or
power loss. With WAL + `synchronous=NORMAL`, committed transactions
survive a process crash; an OS crash or power loss could still lose the
most recent commits, so the claim is process-crash recovery, not
power-loss durability. The soak's `ok` verdict also requires every
client-counted create to be present after the final restart
(`projects_after_restart >= created`). A GitHub Actions workflow
(`.github/workflows/test.yml`) runs the full test suite + self-check +
quick 2-cycle soak on Python 3.9–3.13 on every push and pull request;
the suite needs no third-party packages (the icon alpha check is
stdlib-only), so a bare runner is enough.

## What it does

- **CRUD** projects: name, kind, status, priority, deadline, URL, prize, tags, notes
- **Countdown** live per second with urgency (overdue / critical <24h / soon <3d / ok; submitted/judging past the deadline read `done`, never overdue — the work is already in)
- **Four-zone table** on every card: WIB, WITA, WIT, UTC — deadline must carry a
  timezone; ambiguous input is refused, never guessed
- **Command palette** (`Ctrl`/`Cmd`+`K`): search every action and every
  project, arrow-key navigate, Enter to run — templates, views, exports,
  focus, notifications, or jump straight into editing a project
- **Focus / Today strip**: overdue + due <24h/<48h actionable projects
  (idea/registered/building only; submitted/judging await results and are
  excluded from Focus, conflicts, reminders and overdue counts), sorted by
  urgency (then priority, then lowest health), health bar and one-click Edit
- **Templates**: Hackathon 72h, Bounty and Game Jam create a pre-filled entry
  with a deadline counted from now (72h / 7d / 48h), checklist notes and tags,
  then open it for editing
- **Filter & search** by text (name/kind/status/priority/prize/notes/owner/url/tags only, so `wib` does not match everything), status, kind, tag, urgency
- **Three views**: Cards, Table and Timeline of the same filtered projects
- **Health score** 0-100 per project, computed from time pressure, status
  and completeness (missing URL/notes/tags); average health in stats + AI
- **Conflict detector**: warns when open deadlines land within 48 hours and
  names which one to focus first (earlier deadline; lower health breaks ties)
- **Announcement parser**: paste event text (English/Indonesian) and get one
  strict deadline with a four-zone table, trace, suggested name/kind/URL/prize,
  language and warnings — Asia/Jakarta, UTC+7, explicit end-of-day and
  business-day phrases understood — or an honest refusal with a repair hint
  for no timezone, ambiguous slash dates, wrong weekdays or multiple
  deadlines; one click fills the add form. `POST /api/parse-announcement`
- **Calendar view**: month grid in a selectable zone (WIB/WITA/WIT/UTC) with
  busiest-day and conflict-day summary, plus a week view API
  (`/api/calendar?view=week`), prev/next month, click a chip to edit
- **Reminder center**: 14d / 7d / 3d / 48h / 24h / 12h / 1h / 30m offsets you
  can toggle, escalation level + concrete action per reminder, due and
  upcoming list, snooze 1h, dismiss, opt-in browser alerts, and the core
  7d/48h/24h/1h offsets as VALARM alarms inside exported ICS (`/api/reminders`;
  unknown offsets are refused, never silently ignored)
- **Import / export** JSON, CSV and **ICS calendar** (1 MB / 1000-row caps);
  exported JSON re-imports as-is (`deadline_utc` accepted with the same
  strict validation), re-importing the same file skips duplicates and
  reports `skipped_duplicates` instead of doubling rows, CSV formula-escape
  and ICS text escapes round-trip, and ICS import refuses events whose
  DTSTART has no known timezone or whose URL contains whitespace
- **Browser notifications** (opt-in): critical deadlines under 24h, once per
  project per day, only after the user grants permission
- **Self-check + soak**: `python3 server.py --selfcheck` verifies SQLite
  integrity, the audit chain + anchor, parser conversion/refusal and ICS
  alarms; `python3 scripts/soak.py` hammers concurrent writes, kills the
  server with SIGKILL mid-flight, restarts and re-verifies integrity, the
  audit chain and zero corrupt rows, printing measured JSON
  (`--cycles N` repeats the kill/restart cycle; see measured evidence above)
- **PWA**: root-scope service worker + manifest, offline shell when served
  from `/` (API responses are never cached)
- **Audit log** (server mode) with SHA-256 hash chain; `/api/audit` re-verifies the whole
  chain and names the exact broken entry + reason if tampered, filters by
  action/text, counts by action, and exports the anchor as JSON
  (`/api/audit/export.json`). Static mode keeps a plain local audit list
  on the device — no hash chain there, and the UI says so
- **Stats API**: totals by status/kind/urgency, next deadline
- **Empty by default**: a fresh dashboard has zero projects and a clear
  “Add your first project” state. The optional sample demo adds four neutral
  sample projects, is idempotent, and never replaces your own projects
- **Separate sidebar pages**: Dashboard, My Deadlines, Focus / Today, Projects,
  Audit log, AI assistant, Calendar, Reminders, Parse announcement, Track
  tools, Templates, Timeline and Table view each open as their own page view
  (`#/dashboard`, `#/deadlines`, `#/focus`, …) — clicking a menu shows only
  that page, never the whole stack. Shared panels (the deadlines list and
  the project form) move into the active page, the hero heading follows the
  page, and old anchor hashes (`#focusPanel`, `#auditPanel`, …) still route
  to the right page. Single-user local system — no account, no password,
  nothing to log into
- **Track tools (all four lanes, one system)**: **Precision** issues a
  bilingual deadline proof certificate (strict parse, four-zone table,
  SHA-256 digest, downloadable JSON; verification re-parses the original
  text and names any tampered field — tamper-evidence, not a signature);
  **Sprint** counts every physical line against the 300-line cap with
  code/comment/blank split, budget percentage, longest line, cut needed,
  language guess, duplicate/TODO/dense-line analysis and suggestions;
  **Freestyle** makes deterministic seeded idea prompts (mechanic + twist +
  constraint, up to 5 scored variants with a build plan) that turn into a
  tracked deadline in one click; **Endurance** scores weighted system
  readiness from live data with checks, risks, next-7-days, weakest
  project, next deadline and concrete next actions. Precision also issues
  a refusal certificate with EN/ID repair hints (`/api/tools/precision/refusal`). Same rules in
  server mode (`/api/tools/*`) and static mode (JS mirror), reachable from
  the sidebar and the Ctrl/Cmd+K palette
- **AI assistant (local, rule-based)**: plan-today / rencana hari ini,
  next, critical, overdue, conflicts, health, calendar week, reminders,
  audit, parser, track tools, export and summary intents (EN/ID) with
  evidence + next actions, from your own project data on this device
  (`/api/assistant?q=`) — no API key, nothing sent anywhere, not an LLM
- **Clean dashboard UI**: flush sidebar with a red New Deadline action,
  top search bar (Ctrl/Cmd+K), four stat tiles (total / due soon / overdue /
  completed), All-Upcoming-Overdue-Completed tabs, an Upcoming + Quick
  Actions rail and a calendar empty state over a lightweight
  black-blue-red gradient, Inter variable typography self-hosted from
  `fonts/` (48 KB woff2, OFL-1.1, cached by the service worker so the PWA
  stays offline-friendly with no Google Fonts request), 8px spacing, semantic status badges,
  active sidebar indicator, skeleton and empty states, a professional
  inline SVG icon system (stroke icons, no emoji icons), visible focus
  rings, Inter tabular-numeric countdowns, static gradient title, and
  the minimal D+O alarm-clock icon Ilham picked from the logo sheet, black background removed so the transparent logo (`logo.webp`, with `favicon.png` for the browser icon) blends into the sidebar, beside a thin gradient Inter wordmark; UI text stays thin and colored to match. Backdrop
  blur is disabled on mobile so phones do not pay for the glass effect

## API

`GET /api/projects?q=&status=&kind=&tag=&urgency=` · `POST /api/projects` ·
`PUT /api/projects/:id` · `DELETE /api/projects/:id` · `POST /api/seed` ·
`POST /api/import` · `GET /api/export.json|csv|ics` · `GET /api/stats` · `GET /api/focus` · `GET /api/templates` ·
`POST /api/templates/:key` · `GET /api/palette?q=` · `POST /api/parse-announcement` ·
`GET /api/calendar?year=&month=&zone=` · `GET /api/calendar?view=week&zone=` ·
`GET /api/reminders?offsets=` · `GET /api/assistant?q=` · `GET /api/selfcheck` ·
`GET /api/audit?action=&q=` · `GET /api/audit/export.json` · `GET /api/health` · `POST /api/tools/precision` ·
`POST /api/tools/precision/verify` · `POST /api/tools/precision/refusal` · `POST /api/tools/sprint` ·
`GET /api/tools/freestyle?seed=&count=` · `GET /api/tools/endurance`

## Architecture

```
index.html  (single file, no build step) + fonts/ (self-hosted Inter woff2)
  ├─ server mode : fetch /api/* ──► server.py (stdlib http.server, 127.0.0.1)
  │                                   ├─ app_core.py  validation · zones · countdown
  │                                   │               health · conflicts · focus
  │                                   │               palette · templates · CSV/ICS · parser
  │                                   │               calendar · reminders
  │                                   └─ SQLite (projects + hash-chained audit)
  └─ static mode : same file hosted alone ──► localStorage, identical rules
                                             mirrored in JS (sample demo, health,
                                             conflicts, focus, palette, templates,
                                             announcement parser, calendar,
                                             reminders, track tools, assistant)
sw.js + manifest.webmanifest : root-scope PWA, API responses never cached
tests/ : 212 unittest cases over core logic, the HTTP API and UI guards
.github/workflows/test.yml : CI on push/PR (tests + self-check + quick soak,
                             Python 3.9–3.13, stdlib only, no Pillow needed)
```

One core, two runtimes: the Python `app_core.py` is the source of truth and
the static demo mirrors its rules in JS, because the hosted demo has no
server to ask. That duplication is a deliberate trade-off, and it is kept
honest by `tests/test_parity.py`: it extracts the JS mirror from
`index.html`, runs it under node on the same valid and refused inputs as
the Python core (strict deadlines, EN/ID announcements, four-zone
rendering, health scoring), and requires identical answers. It skips
cleanly where node is unavailable. Zero dependencies —
`python3 server.py` is the whole setup.

Try the tamper-evidence yourself (server mode): create a project, stop
the server, edit one row in the `audit` table of `deadline_ops.db` with
any SQLite tool, restart, then open `/api/audit` or run
`python3 server.py --selfcheck` — verification fails and names the exact
broken entry. It is tamper-evidence, not a signature.

## Why this is an Endurance entry

Endurance is shipping a complete system inside a fixed window and keeping it
alive under deadline pressure. Deadline Ops starts empty for the user's own
deadlines, refuses ambiguous timezone input instead of guessing, surfaces the
next 48 hours before they become a crunch (Focus strip + conflict detector),
and in server mode every change lands in a hash-chained audit log that
re-verifies itself (static mode keeps a plain local list). Complete means
the whole loop works: create → countdown → focus → export
(JSON/CSV/ICS) → audit, in server mode and as a static PWA.

## Innovations

- **Strict-timezone refusal**: a deadline without a zone is rejected with a
  reason, never silently assumed — the failure mode that actually kills
  hackathon submissions across WIB/WITA/WIT.
- **Four-zone truth table** on every card (WIB · WITA · WIT · UTC) from one
  stored UTC instant.
- **Health + conflict + focus triage**: a transparent 0-100 health score,
  48-hour deadline-collision warnings, and an urgency-sorted Focus strip.
- **Command palette over actions *and* data** (`Ctrl`/`Cmd`+`K`), mirrored in
  the API (`/api/palette`) with the same search rules.
- **Hash-chained audit log** in SQLite; `/api/audit` replays and verifies the
  whole chain, so tampering is evident.
- **Honest local AI**: a rule-based assistant over your own data — no API key,
  nothing leaves the device, and it says plainly that it is not an LLM.

## Decisions & honest limits

- Fixed UTC offsets for WIB/WITA/WIT (Indonesia has no DST) — exact, no tz database needed.
- Single-user local system (binds 127.0.0.1 only), no account or password;
  the AI assistant is fixed local rules, not an LLM.
- Deadlines must land in years 2000-2100; out-of-range input is refused
  before anything is stored, and a corrupt stored row is skipped and
  reported (`corrupt_skipped`) instead of breaking the whole list.
- Writes require `Content-Type: application/json` and a local Host with a
  same-origin Origin/Referer when present (CSRF / DNS-rebinding guard);
  client input errors are 400, unexpected failures are a generic 500.
- Audit hash is tamper-evidence, not a signature, and the hash chain exists
  in server mode (SQLite) only; the static demo's audit list is plain.
- Static demo mode stores data in the browser; server mode is authoritative.
- The soak proves process-crash (SIGKILL) recovery under WAL +
  `synchronous=NORMAL`, not OS-crash/power-loss durability.
- A fresh static or server dashboard starts with zero projects. The optional
  sample demo is neutral sample data only; loading it merges/upserts those
  samples and does not replace projects the user added.

## AI use

Built with **Muse** (AI agent) directed and playtested by Ilham, inside the
Code Olympics window, with **Grok** as a parallel idea source (see below)
and a **Claude** review pass that reproduced two real bugs (an out-of-range
deadline year poisoning the stored list, and missing CSRF guards); both are
fixed here with regression tests, and the fake demo login Claude flagged as
filler was removed rather than defended. A later Claude pass cloned the repo,
re-ran the test suite and the soak itself, and suggested CI, a license and a
longer multi-cycle soak with the numbers in the README; the license, the
measured multi-cycle soak and the CI workflow
(`.github/workflows/test.yml`, Python 3.9–3.13) are all in the repo. A
further deep Claude review then reproduced a batch of edge bugs —
submitted/judging projects counted overdue forever, exported JSON that
would not re-import, Indonesian `malam` hours parsed 12 hours off, the
word "Local" rejected as a timezone, ICS/CSV escape round-trip drift,
duplicate-doubling imports, over-matching search, cryptic type errors, a
Pillow-dependent test that would fail CI, and uncapped stats conflicts —
each fixed here with a regression test in `tests/test_claude_review.py`
(the review's lost-update and URL-injection items were already closed by
the previous pass and are now pinned by concurrency/round-trip tests). The Cards/Table/Timeline views, health score, conflict
detector, ICS export, browser notifications and PWA ideas were suggested by
Grok in a parallel draft Ilham requested; they were re-implemented here on the
stdlib codebase with their own tests rather than copied, because that draft
had no tests and several validation/XSS gaps. Grok also suggested the command palette, the Hackathon-72h/Bounty/Game-Jam
templates, the Focus/Today strip and the UI polish direction (typography, spacing, hierarchy, semantic badges, sidebar
indicator, empty/skeleton states and focus rings, including the Inter
typography); Inter is self-hosted here instead of loaded from Google Fonts,
and mobile blur stays disabled instead of adding heavier glass. The API, timezone, validation and audit claims above
are covered by the test suite; the UI was checked in desktop and mobile
previews.

## License

MIT — see [LICENSE](LICENSE). The self-hosted Inter font in `fonts/` is
licensed separately under the SIL Open Font License 1.1
(`fonts/LICENSE-Inter.txt`).
