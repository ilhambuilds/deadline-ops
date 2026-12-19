# Deadline Ops — live server demo video (YouTube)

Published: https://youtu.be/fW_CkUvYark

Live full-screen recording (170 seconds, masculine English narration,
burned-in Inter bold captions, arrow cursor) of the real local server:
dashboard starts empty, a project is created and saved, then My Deadlines,
Focus/Today, announcement parser, Calendar, Reminder center, Templates,
Track tools, local AI assistant, Ctrl+K command palette, Audit log
self-check, Timeline/Table, and back to Dashboard with updated stats,
all from the same API + SQLite data. Script:
`docs/deadline-ops-live-test-script.md`. The earlier silent cut was
superseded by this live version.

## Title

Deadline Ops — Live Server Demo: API + SQLite, Strict Timezones, 208 Tests (Code Olympics Endurance)

## Description

Deadline Ops is a deadline command center for a solo builder juggling hackathons, bounties, airdrops and game jams across Indonesian time zones (WIB / WITA / WIT / UTC). This live recording shows the full server mode: one command, python3 server.py, serves the dashboard UI plus a REST API backed by SQLite. Standard library only, zero dependencies, no API keys.

What you see, all from the same live data:
- Empty dashboard, then a real project created and saved
- My Deadlines with live countdown, health score, and one instant in WIB, WITA, WIT and UTC
- Focus/Today triage, search and filters
- Announcement parser turning event text into a tracked project
- Calendar with zone switching and conflict days
- Reminder center, 14 days down to 30 minutes, with ICS alarms
- Templates, track tools for all four Code Olympics lanes, local rule-based assistant, Ctrl+K command palette
- Audit log with hash chain verified live, Timeline and Table views, JSON/CSV/ICS export

Live demo (static localStorage mode, same UI and rules): https://deadline-ops-d71.pages.dev/
Source code and full server: https://github.com/ilhambuilds/deadline-ops
Run it yourself: clone the repo, run python3 server.py, open http://127.0.0.1:8765

Built for the Code Olympics Winter Championship 2026, Endurance discipline. 212 tests pass (video recorded at 208).

AI disclosure: this project and this demo video were built with AI assistance, directed, decided and playtested by Ilham. The recording is a real capture of the running local server; narration and captions were produced with AI assistance.

## Tags

deadline ops, code olympics, endurance, hackathon, timezone, WIB WITA WIT UTC, python, sqlite, rest api, audit log, hash chain, deadline tracker, productivity, solo builder

- [x] Published and linked from README.md: https://youtu.be/fW_CkUvYark
