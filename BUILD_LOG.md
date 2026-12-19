# Build log — Deadline Ops (Endurance)

Honest timeline inside the Code Olympics Winter Championship 2026 window
(kickoff 18 Dec 2026 18:00 UTC, submissions close 21 Dec 2026 18:00 UTC).
Commit times below are the real `git log` times (WIB = UTC+7); nothing
here is backdated. Verify with `git log --format='%h %ad %s'`.

AI disclosure, same as the README: built with Muse (AI agent)
directed, decided and playtested by Ilham, with Grok as a parallel idea
source Ilham requested and a Claude review pass that reproduced real
bugs. Ideas were re-implemented on this zero-dependency stdlib codebase
with their own tests, not copied.

## 19 Dec 2026 (WIB)

- ~15:25 — Registered for Code Olympics (confirmation email).
- ~16:51 — Rival scan of public repos: Precision crowded (46 of 56
  visible), Endurance empty. Pivoted from a Precision parser backup
  (kept local, not submitted) to building a complete Endurance system.
  The fit is natural, not just opportunistic: a deadline system only
  earns trust if the whole loop (UI, API, storage, audit, reminders,
  export) holds together under abuse, which is exactly what this lane
  rewards.
- 16:55 — First commit `6046ebd`: CRUD, countdown, audit, import/export.
- 17:10–18:14 — Sidebar, local rule-based assistant, logo, UI polish,
  command palette, templates, focus strip (`3fcea56`…`7c9ed19`).
  Early submission sent ~18:14 (resubmission allowed; last one counts).
- 18:33–18:56 — Empty-by-default dashboard (no fake seed as default),
  fake login removed, deadline-year clamp, CSRF guards, announcement
  parser EN/ID, calendar, reminders, self-check, soak (`28afb0b`,
  `35ef954`).
- 19:11–19:51 — Logo/typography chosen by Ilham from preview sheets;
  track tools for all four lanes; separate sidebar page views; parser,
  calendar, reminders, AI and audit deepened (`5ae82e6`, `04b1fa8`,
  `9e8aad0`).
- 20:23 — CI workflow (Python 3.9–3.13) + MIT LICENSE + multi-cycle
  soak evidence (`859fd61`).
- 20:29–20:56 — Hostile-audit fixes: nine regression bugs, then the
  Claude review pass (submitted/judging never overdue, export re-import,
  parser malam/local, ICS/CSV round-trip, dedupe, scoped search, capped
  conflicts, soak survivor assert) with regression tests (`0a02a15`,
  `36051a5`, `370eaeb`, `8857d91`, `1cda79e`, `b4835a7`).
- 21:03 — CI runner pinned to ubuntu-24.04 so Python 3.9 exists;
  Actions green on head (`c36e5df`, workflow edit via GitHub web UI).
- 21:24–22:51 — Server-mode demo video, then a live full-screen
  re-record with narration after Ilham rejected the silent cut; README
  and submission draft synced to the new video, old video unlisted
  (`130e17d`, `00312ee`). Resubmitted ~23:06.
- ~23:44–23:47 — A review pass found remaining evidence gaps; fixed
  the ones that were real: this build log, a Python/JS parity test for
  the static mirror (`tests/test_parity.py`, 212 tests total), and a
  sharper README opening.
- ~23:59 — Froze the submission as release tag `v1.0-submission` on
  the green head, then polished this log's wording in one small docs
  commit and re-pointed the tag at the polished head. No feature or
  refactor changes after the freeze.

## What "endurance" means here, checkably

This is endurance as system resilience, not as hours claimed: the
build itself was one focused evening inside the window, and the claim
is that the delivered system keeps holding together under abuse.

- Scope delivered end to end: UI → REST API → SQLite → hash-chained
  audit, plus parser, calendar, reminders, templates, track tools,
  assistant, palette, ICS/CSV/JSON in-out, PWA shell — one command,
  zero dependencies (`python3 server.py`).
- It holds together under abuse: 212 tests, self-check
  (`python3 server.py --selfcheck`), and a measured crash-recovery
  soak (369 creates survived 3 SIGKILL restarts, audit chain valid;
  process-crash recovery, not power-loss durability — see README).
- Two runtimes, one rule set: the static demo mirrors the server rules
  in JS, and `tests/test_parity.py` runs both implementations on the
  same valid/refused inputs and requires identical answers.
