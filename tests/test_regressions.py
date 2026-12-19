import sys, unittest
sys.path.insert(0, '.')
from app_core import (validate_project, enrich, to_ics, from_csv, from_ics,
                      audit_report, assistant_answer, precision_certificate,
                      sprint_line_count, freestyle_prompt, calendar_month)

BASE = {"id": "x1", "name": "X", "kind": "hackathon", "status": "building",
        "priority": "normal", "tags": [], "url": "", "notes": "", "prize": ""}

class ClaudeBugRegressions(unittest.TestCase):
    def test_offset_deadline_zones_converted(self):
        e = enrich({**BASE, "deadline_utc": "2026-12-22T01:00:00+07:00"})
        self.assertEqual(e["deadline_utc"], "2026-12-21T18:00:00+00:00")
        self.assertEqual(e["zones"]["WIB"], "2026-12-22 01:00 WIB")
        self.assertEqual(e["zones"]["UTC"], "2026-12-21 18:00 UTC")
        cal = calendar_month([{**BASE, "deadline_utc": "2026-12-22T01:00:00+07:00"}], 2026, 12, "WIB")
        self.assertIn("22", cal["by_day"])

    def test_null_name_deadline_refused(self):
        with self.assertRaises(ValueError):
            validate_project({"name": None, "deadline": "2027-01-01 00:00 UTC"})
        with self.assertRaises(ValueError):
            validate_project({"name": "X", "deadline": None})
        with self.assertRaises(ValueError):
            validate_project({"name": "X", "deadline": "2027-01-01 00:00 UTC", "url": None})

    def test_url_newline_refused_and_ics_not_injectable(self):
        with self.assertRaises(ValueError):
            validate_project({"name": "X", "deadline": "2027-01-01 00:00 UTC",
                              "url": "https://example.com\nBEGIN:VEVENT"})
        ics = to_ics([{**BASE, "deadline_utc": "2027-01-01T00:00:00+00:00",
                       "url": "https://example.com\r\nX-INJECT:1", "name": "a\rb"}])
        self.assertNotIn("X-INJECT", ics)
        self.assertIn(r"SUMMARY:a\nb", ics)

    def test_import_non_text_and_ics_comma(self):
        with self.assertRaises(ValueError): from_csv(123)
        with self.assertRaises(ValueError): from_ics(None)
        items = from_ics("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nSUMMARY:Hello\\, world\r\n"
                         "DTSTART:20270101T000000Z\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
        self.assertEqual(items[0]["name"], "Hello, world")

    def test_audit_report_anchor_and_non_dict(self):
        rows = [{"id": 1, "ts": "t", "action": "create", "project_id": "x",
                 "detail": "{}", "prev": "GENESIS", "hash": "abc"}]
        r = audit_report(rows)
        self.assertFalse(r["chain_valid"])
        self.assertEqual(r["anchor"]["head"], "abc")
        r2 = audit_report(["junk"])
        self.assertFalse(r2["chain_valid"])
        self.assertEqual(r2["broken_at"]["index"], 0)

    def test_assistant_ics_alarms_and_explain_not_plan(self):
        a = assistant_answer([], "export")
        self.assertIn("7d, 48h, 24h, 1h", a["answer"])
        self.assertNotEqual(assistant_answer([], "explain this")["intent"], "plan")

    def test_precision_weekday_consistent_wib(self):
        c = precision_certificate("deadline 22 Dec 2026 01:00 WIB")
        self.assertEqual(c["weekday"], {"en": "Tuesday", "id": "Selasa"})

    def test_sprint_freestyle_whole_numbers_only(self):
        with self.assertRaises(ValueError): sprint_line_count("x=1", True)
        with self.assertRaises(ValueError): sprint_line_count("x=1", 300.5)
        with self.assertRaises(ValueError): freestyle_prompt("s", True)
        with self.assertRaises(ValueError): freestyle_prompt("s", 2.5)

    def test_write_txn_and_origin_guard_in_server(self):
        src = open("server.py").read()
        self.assertEqual(src.count('c.execute("BEGIN IMMEDIATE")'), 3)
        self.assertNotIn("forbidden origin\")\n                break", src)

if __name__ == "__main__":
    unittest.main()
