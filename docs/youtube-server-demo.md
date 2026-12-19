# Deadline Ops — server-mode demo video (YouTube)

Published: https://youtu.be/6RS5WuBJEbM

Video file: `docs/deadline-ops-server-demo.mp4` (1920x1080, 85 seconds, burned-in English captions, silent)
Thumbnail: `docs/deadline-ops-server-demo-thumbnail.png` (1280x720)
Captions file: `docs/deadline-ops-server-demo.srt` (upload as English subtitles)

## Title (copy exactly)

Deadline Ops — Server Mode Demo: API + SQLite, Strict Timezones, 208 Tests (Code Olympics Endurance)

## Description (copy exactly)

Deadline Ops is a deadline command center for a solo builder juggling hackathons, bounties, airdrops and game jams across Indonesian time zones (WIB / WITA / WIT / UTC). This video shows the full server mode running locally: one command, python3 server.py, serves the dashboard UI plus a REST API backed by SQLite. Standard library only, zero dependencies, no API keys.

What you see in this demo:
0:00 Server mode dashboard (API + SQLite) with sample data and 48-hour conflict warnings
0:09 Strict timezone refusal — a deadline without a zone is rejected with HTTP 400, never guessed
0:19 Announcement parser — paste event text, get one strict deadline in WIB, WITA, WIT and UTC
0:29 Calendar — month grid grouped by zone, busiest-day and conflict-day summary
0:37 Reminder center — 14 days down to 30 minutes, escalation, snooze, ICS alarms
0:45 Track tools — Precision certificate, Sprint line cap, Freestyle prompts, Endurance readiness
0:56 Audit log — every change hash-chained and re-verified, self-check OK
1:06 Evidence — 208 tests pass; measured crash-recovery soak: 369 creates survived 3 SIGKILL restarts with the audit chain valid (process-crash recovery, not power-loss durability)
1:17 Try it yourself

Live demo (static localStorage mode, same UI and rules): https://deadline-ops-d71.pages.dev/
Source code and full server: https://github.com/ilhambuilds/deadline-ops
Run the full system yourself: clone the repo, then run `python3 server.py` and open http://127.0.0.1:8765

Built for the Code Olympics Winter Championship 2026, Endurance discipline.

AI disclosure: This project and this demo video were built with AI assistance. The screenshots and terminal output in the video are real captures from the running server (temporary demo database with clearly labelled sample data); the test count (208) and self-check output were captured live during production, and the soak numbers are the measured results documented in the repository README. Captions were written and burned in with AI assistance. No voiceover is used.

## Tags (optional)

deadline ops, code olympics, endurance, hackathon, timezone, WIB WITA WIT UTC, python, sqlite, rest api, audit log, hash chain, deadline tracker, productivity, solo builder

## Upload checklist for the uploader

- [x] Upload `docs/deadline-ops-server-demo.mp4`, set the title and description above
- [ ] Set thumbnail to `docs/deadline-ops-server-demo-thumbnail.png`
- [ ] Upload `docs/deadline-ops-server-demo.srt` as English subtitles (captions are also burned in)
- [ ] Answer YouTube's altered/AI content question honestly: AI assistance was used (see disclosure in the description)
- [x] After publishing, add the real YouTube link to README.md: https://youtu.be/6RS5WuBJEbM
