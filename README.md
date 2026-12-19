# Deadline Ops — Endurance

**Discipline: Endurance** (Code Olympics Winter Championship 2026).

A complete command center for a solo builder juggling hackathons, bounties,
airdrops and game jams across Indonesian time zones. One system, end to end:
browser UI → REST API → SQLite → hash-chained audit log.

**Live demo:** https://hype-call-v930-preview.pages.dev/deadline-ops.html
(static localStorage mode; run the server below for the full API + SQLite system)

## Run (one command)

```bash
python3 server.py            # http://127.0.0.1:8765
```

Standard library only. No install, no API keys. Click **Load seed demo** for
five real projects. The same `index.html` also works as a static live demo
(localStorage mode) when hosted without the API.

## Test (one command)

```bash
python3 -m unittest discover -s tests
```

43 tests: timezone conversion (WIB/WITA/WIT/UTC/offsets), refusal of
timezone-less and impossible deadlines, countdown urgency, validation,
filtering, CSV round-trip and hostile CSV, audit hash chain, full API
CRUD/seed/import/export/stats, XSS-as-data, `javascript:` URL refusal,
CSV formula-injection escaping.

## What it does

- **CRUD** projects: name, kind, status, priority, deadline, URL, prize, tags, notes
- **Countdown** live per second with urgency (overdue / critical <24h / soon <3d / ok)
- **Four-zone table** on every card: WIB, WITA, WIT, UTC — deadline must carry a
  timezone; ambiguous input is refused, never guessed
- **Filter & search** by text, status, kind, tag, urgency
- **Import / export** JSON and CSV (1 MB / 1000-row caps)
- **Audit log** with SHA-256 hash chain; `/api/audit` re-verifies the whole chain
- **Stats API**: totals by status/kind/urgency, next deadline
- **Seed demo** with real projects, idempotent

## API

`GET /api/projects?q=&status=&kind=&tag=&urgency=` · `POST /api/projects` ·
`PUT /api/projects/:id` · `DELETE /api/projects/:id` · `POST /api/seed` ·
`POST /api/import` · `GET /api/export.json|csv` · `GET /api/stats` ·
`GET /api/audit` · `GET /api/health`

## Decisions & honest limits

- Fixed UTC offsets for WIB/WITA/WIT (Indonesia has no DST) — exact, no tz database needed.
- Single-user local system; no accounts/auth (binds 127.0.0.1 only).
- Audit hash is tamper-evidence, not a signature.
- Static demo mode stores data in the browser; server mode is authoritative.

## AI use

Built with Muse (AI agent) directed and playtested by Ilham, inside the
Code Olympics window. Every claim above is covered by the test suite.
