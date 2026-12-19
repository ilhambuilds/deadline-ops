import json, os, pathlib, sys, unittest
from datetime import datetime, timezone, timedelta
sys.path.insert(0, '.')
from app_core import validate_project, health_score, conflicts, to_ics, enrich, sample_seed

NOW = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)
def proj(name, deadline, **kw):
    return validate_project({"name": name, "deadline": deadline, **kw})

class Health(unittest.TestCase):
    def test_won_is_100(self):
        self.assertEqual(health_score(proj("X", "2026-12-22 01:00 WIB", status="won"), NOW), 100)
    def test_overdue_open_drops(self):
        p = proj("X", "2026-12-18 01:00 WIB", status="building", url="https://x.dev", notes="n")
        self.assertEqual(health_score(p, NOW), 50)  # 100-45 overdue -5 missing tags
    def test_critical_priority_and_gaps(self):
        p = proj("X", "2026-12-20 01:00 WIB", status="building", priority="critical")
        self.assertEqual(health_score(p, NOW), 50)  # 100-25 critical -10 priority -5 url -5 notes -5 tags
    def test_clamped(self):
        p = proj("X", "2026-12-18 01:00 WIB", status="idea", priority="critical")
        self.assertGreaterEqual(health_score(p, NOW), 0)
    def test_enrich_carries_health(self):
        self.assertIn("health", enrich(proj("X", "2026-12-22 01:00 WIB"), NOW))

class Conflicts(unittest.TestCase):
    def test_seed_has_conflicts(self):
        items = [validate_project(s) for s in sample_seed(NOW)]
        pairs = {(c["a"], c["b"]) for c in conflicts(items, now=NOW)}
        self.assertIn(("Sample hackathon sprint", "Sample game jam entry"), pairs)
    def test_far_apart_none(self):
        items = [proj("A", "2026-12-22 01:00 WIB"), proj("B", "2027-02-01 01:00 WIB")]
        self.assertEqual(conflicts(items, now=NOW), [])
    def test_closed_status_ignored(self):
        items = [proj("A", "2026-12-22 01:00 WIB", status="won"),
                 proj("B", "2026-12-22 02:00 WIB", status="building")]
        self.assertEqual(conflicts(items, now=NOW), [])
    def test_focus_is_earlier_deadline(self):
        items = [proj("Later", "2026-12-23 01:00 WIB"), proj("Earlier", "2026-12-22 01:00 WIB")]
        c = conflicts(items, now=NOW)
        self.assertEqual(len(c), 1); self.assertEqual(c[0]["focus"], "Earlier")
    def test_window_respected(self):
        items = [proj("A", "2026-12-22 01:00 WIB"), proj("B", "2026-12-23 13:00 WIB")]
        self.assertEqual(len(conflicts(items, window_hours=48, now=NOW)), 1)
        self.assertEqual(conflicts(items, window_hours=24, now=NOW), [])

class Ics(unittest.TestCase):
    def test_ics_shape_and_crlf(self):
        out = to_ics([proj("A", "2026-12-22 01:00 WIB")], NOW)
        self.assertTrue(out.startswith("BEGIN:VCALENDAR\r\n"))
        self.assertIn("DTSTART:20261221T180000Z", out)
        self.assertTrue(out.endswith("END:VCALENDAR\r\n"))
    def test_ics_escapes_hostile_text(self):
        p = proj("A;B,C\\D", "2026-12-22 01:00 WIB", notes="line1\nline2;inject")
        out = to_ics([p], NOW)
        self.assertIn("SUMMARY:A\\;B\\,C\\\\D", out)
        self.assertIn("line1\\nline2\\;inject", out)
        self.assertNotIn("\nline2", out.replace("\r\n", ""))
    def test_ics_url_only_http(self):
        p = proj("A", "2026-12-22 01:00 WIB", url="https://example.com/x")
        self.assertIn("URL:https://example.com/x", to_ics([p], NOW))

class Pwa(unittest.TestCase):
    def test_sw_root_scope_and_api_uncached(self):
        sw = pathlib.Path("sw.js").read_text()
        self.assertIn("'/index.html'", sw)
        self.assertIn("startsWith('/api/')", sw)
    def test_manifest_root_scope_icons(self):
        m = json.loads(pathlib.Path("manifest.webmanifest").read_text())
        self.assertEqual(m["scope"], "/"); self.assertEqual(m["start_url"], "/")
        self.assertTrue(any(i["sizes"] == "512x512" for i in m["icons"]))
    def test_index_registers_root_sw_and_views(self):
        html = pathlib.Path("index.html").read_text()
        self.assertIn("register('/sw.js')", html)
        for v in ("cards", "table", "timeline"):
            self.assertIn(f'data-view="{v}"', html)
        self.assertIn("exportICS", html); self.assertIn("enableNotify", html)

if __name__ == "__main__":
    unittest.main()
