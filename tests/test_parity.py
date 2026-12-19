"""Python/JS parity: the static demo mirrors server rules in JS.

Two runtimes, one rule set: app_core.py (server) and the JS mirror in
index.html (static localStorage demo) must agree on strict timezone
parsing/refusal, announcement parsing/refusal, four-zone rendering and
health scoring for the same inputs. This test extracts the mirror
functions from index.html and runs them under node; it skips cleanly
where node is unavailable (the Python rules are covered elsewhere).
"""
import json
import re
import shutil
import subprocess
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import app_core as c

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")

DEADLINES_OK = [
    "2026-12-22 01:00 WIB",
    "2026-12-21 18:00 UTC",
    "2026-12-22 02:00 WITA",
    "2026-12-22 03:00 WIT",
    "2026-12-21T18:00:00Z",
    "2026-12-22T01:00:00+07:00",
]
DEADLINES_REFUSED = [
    "2026-12-22 01:00",          # no timezone: never guessed
    "2026-12-22",                # date only: no midnight guess
    "2026-12-22 WIB",            # zone but no time
    "2026-02-30 01:00 WIB",      # impossible calendar date
    "1999-12-22 01:00 WIB",      # year out of range
    "not a deadline",
    "",
]
ANNOUNCEMENTS_OK = [
    "Submissions close 21 Dec 2026 18:00 UTC",
    "Deadline Selasa 22 Desember 2026 pukul 01.00 WIB",
    "Deadline 22 Desember 2026 pukul 7.30 malam WIB",
    "Closes December 21, 2026 at 6:00 pm UTC",
    "End of day 21 Dec 2026 UTC",
]
ANNOUNCEMENTS_REFUSED = [
    "Deadline 22 Desember 2026 pukul 01.00",            # no zone
    "Deadline Senin 22 Desember 2026 pukul 01.00 WIB",  # wrong weekday
    "Deadline 12/22/2026 01:00 WIB",                    # ambiguous numeric
    "Deadline 22 Dec 2026 01:00 CST",                   # ambiguous zone abbr
    "Deadline 22 Dec 2026 WIB",                         # no time
    "No dates here at all",
]


def _extract(html, marker):
    i = html.index(marker)
    j = html.index("{", i)
    depth = 0
    for k in range(j, len(html)):
        if html[k] == "{":
            depth += 1
        elif html[k] == "}":
            depth -= 1
            if depth == 0:
                return html[i:k + 1]
    raise AssertionError(f"unbalanced JS mirror piece: {marker}")


def js_mirror_source():
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    parts = []
    for marker in ("const Z=", "const ACTIONABLE=", "const MONTHS_JS=",
                   "const WD_JS="):
        i = html.index(marker)
        parts.append(html[i:html.index(";", i) + 1])
    for marker in ("function parseDeadline(s)", "function zones(d)",
                   "function health(p)", "function parseAnnouncementJS(text)"):
        parts.append(_extract(html, marker))
    return "\n".join(parts)


@unittest.skipUnless(NODE, "node not available; JS mirror parity not run")
class Parity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        driver = """
const cases=JSON.parse(require('fs').readFileSync(0,'utf8'));
const out={deadlines:[],announcements:[],zones:[],health:[]};
for(const s of cases.deadlines){try{out.deadlines.push({ok:parseDeadline(s).toISOString()})}catch(e){out.deadlines.push({err:String(e.message||e)})}}
for(const s of cases.announcements){try{let r=parseAnnouncementJS(s);out.announcements.push({ok:r.deadline_utc,zones:r.zones})}catch(e){out.announcements.push({err:String(e.message||e)})}}
for(const s of cases.zones){out.zones.push(zones(new Date(s)).split('<br>'))}
for(const p of cases.health){out.health.push(health(p))}
process.stdout.write(JSON.stringify(out));
"""
        now = datetime.now(timezone.utc)
        cls.health_cases = [
            {"status": "building", "priority": "critical", "url": "", "notes": "",
             "tags": [], "deadline_utc": (now + timedelta(hours=10)).isoformat()},
            {"status": "submitted", "priority": "normal", "url": "https://x.dev",
             "notes": "n", "tags": ["a"],
             "deadline_utc": (now - timedelta(days=2)).isoformat()},
            {"status": "idea", "priority": "normal", "url": "", "notes": "n",
             "tags": ["a"], "deadline_utc": (now + timedelta(days=30)).isoformat()},
            {"status": "won", "priority": "normal", "url": "", "notes": "",
             "tags": [], "deadline_utc": (now - timedelta(days=1)).isoformat()},
        ]
        payload = {"deadlines": DEADLINES_OK + DEADLINES_REFUSED,
                   "announcements": ANNOUNCEMENTS_OK + ANNOUNCEMENTS_REFUSED,
                   "zones": ["2026-12-21T18:00:00Z"],
                   "health": cls.health_cases}
        proc = subprocess.run([NODE, "-e", js_mirror_source() + driver],
                              input=json.dumps(payload), capture_output=True,
                              text=True, timeout=30)
        if proc.returncode != 0:
            raise AssertionError(f"node mirror run failed: {proc.stderr[:500]}")
        cls.js = json.loads(proc.stdout)

    def test_deadline_parity(self):
        for s, js in zip(DEADLINES_OK + DEADLINES_REFUSED, self.js["deadlines"]):
            with self.subTest(s=s):
                try:
                    py = c.parse_deadline(s).astimezone(timezone.utc)
                except ValueError:
                    self.assertIn("err", js, f"JS accepted refused input {s!r}")
                else:
                    self.assertIn("ok", js, f"JS refused valid input {s!r}: {js}")
                    self.assertEqual(datetime.fromisoformat(js["ok"].replace("Z", "+00:00")), py)

    def test_announcement_parity(self):
        for s, js in zip(ANNOUNCEMENTS_OK + ANNOUNCEMENTS_REFUSED,
                         self.js["announcements"]):
            with self.subTest(s=s):
                try:
                    py = c.parse_announcement(s)
                except ValueError:
                    self.assertIn("err", js, f"JS accepted refused announcement {s!r}")
                else:
                    self.assertIn("ok", js, f"JS refused valid announcement {s!r}: {js}")
                    self.assertEqual(
                        datetime.fromisoformat(js["ok"].replace("Z", "+00:00")),
                        datetime.fromisoformat(py["deadline_utc"]))
                    self.assertEqual(js["zones"], py["zones"])

    def test_zones_parity(self):
        py = c.fmt_zones(datetime(2026, 12, 21, 18, 0, tzinfo=timezone.utc))
        self.assertEqual(self.js["zones"][0],
                         [py[z] for z in ("UTC", "WIB", "WITA", "WIT")])

    def test_health_parity(self):
        for p, js in zip(self.health_cases, self.js["health"]):
            with self.subTest(status=p["status"]):
                self.assertEqual(js, c.health_score(p))


if __name__ == "__main__":
    unittest.main()
