"""Regressions for the 2026-12-19 deep review (Claude): every finding either
reproduced-and-fixed here, or proven already closed by an earlier pass."""
import json, os, pathlib, sys, tempfile, threading, unittest
import urllib.request, urllib.error
sys.path.insert(0, '.')
from datetime import datetime, timezone
from app_core import (validate_project, parse_deadline, parse_announcement,
                      enrich, health_score, conflicts, conflict_count,
                      focus_strip, reminders, filter_projects, to_csv,
                      from_csv, to_ics, from_ics, assistant_answer,
                      endurance_readiness, calendar_month)

NOW = datetime(2026, 12, 19, tzinfo=timezone.utc)
ROOT = pathlib.Path(__file__).parent.parent


def proj(name="X", status="building", deadline="2026-12-18T00:00:00+00:00", **kw):
    p = {"id": name, "name": name, "kind": "hackathon", "status": status,
         "priority": "normal", "deadline_utc": deadline, "url": "https://x.co",
         "prize": "", "notes": "n", "owner": "", "tags": ["t"]}
    p.update(kw)
    return p


class ExportImportRoundTrip(unittest.TestCase):
    def test_deadline_utc_alias_accepted_strictly(self):
        p = validate_project({"name": "X", "deadline": "2027-01-01 00:00 UTC"})
        again = validate_project(dict(p))  # exported shape re-imports
        self.assertEqual(again["deadline_utc"], p["deadline_utc"])

    def test_deadline_utc_still_validated(self):
        for bad in ("2027-01-01", "2027-01-01 00:00", "9999-01-01 00:00 UTC", 123, None):
            with self.assertRaises(ValueError, msg=repr(bad)):
                validate_project({"name": "X", "deadline_utc": bad})

    def test_deadline_and_deadline_utc_disagree_refused(self):
        with self.assertRaises(ValueError):
            validate_project({"name": "X", "deadline": "2027-01-01 00:00 UTC",
                              "deadline_utc": "2027-01-02T00:00:00+00:00"})
        ok = validate_project({"name": "X", "deadline": "2027-01-01 07:00 WIB",
                               "deadline_utc": "2027-01-01T00:00:00+00:00"})
        self.assertEqual(ok["deadline_utc"], "2027-01-01T00:00:00+00:00")


class SubmittedJudgingNotOverdue(unittest.TestCase):
    def test_awaiting_statuses_never_overdue(self):
        for st in ("submitted", "judging"):
            p = proj(st, st)
            self.assertEqual(enrich(p, NOW)["countdown"]["urgency"], "done")
            self.assertEqual(focus_strip([p], NOW), [])
            self.assertEqual(reminders([p], now=NOW), [])
            self.assertIn("Nothing overdue", assistant_answer([p], "overdue", NOW)["answer"])
            self.assertEqual(endurance_readiness([p], NOW)["overdue"], 0)
            self.assertEqual(calendar_month([p], 2026, 12)["summary"]["overdue"], 0)
            # no time-pressure health penalty once the work is in
            self.assertEqual(health_score(p, NOW), 100)

    def test_building_still_overdue(self):
        p = proj("B", "building")
        self.assertEqual(enrich(p, NOW)["countdown"]["urgency"], "overdue")
        self.assertEqual(len(focus_strip([p], NOW)), 1)
        self.assertEqual(endurance_readiness([p], NOW)["overdue"], 1)

    def test_awaiting_never_conflicts(self):
        a = proj("A", "submitted", "2026-12-20T00:00:00+00:00")
        b = proj("B", "building", "2026-12-20T01:00:00+00:00")
        self.assertEqual(conflicts([a, b], now=NOW), [])
        self.assertEqual(conflict_count([a, b], now=NOW), 0)

    def test_conflict_limit_and_count_agree(self):
        items = [proj(f"P{i}", "building", "2026-12-20T00:00:00+00:00") for i in range(10)]
        self.assertEqual(conflict_count(items, now=NOW), 45)
        self.assertEqual(len(conflicts(items, now=NOW, limit=5)), 5)
        self.assertEqual(len(conflicts(items, now=NOW)), 45)


class ParserDaypartsAndLocal(unittest.TestCase):
    def test_malam_hours(self):
        cases = {"1.00 malam": "2026-12-21T18:00:00+00:00",   # 01:00 WIB
                 "12.00 malam": "2026-12-21T17:00:00+00:00",  # 00:00 WIB
                 "7.00 malam": "2026-12-22T12:00:00+00:00",   # 19:00 WIB
                 "12.00 siang": "2026-12-22T05:00:00+00:00",  # 12:00 WIB
                 "1.00 siang": "2026-12-22T06:00:00+00:00",   # 13:00 WIB
                 "1.00 pagi": "2026-12-21T18:00:00+00:00"}    # 01:00 WIB
        for phrase, want in cases.items():
            got = parse_announcement(
                f"Deadline 22 Desember 2026 pukul {phrase} WIB")["deadline_utc"]
            self.assertEqual(got, want, phrase)

    def test_local_word_is_not_a_zone_claim(self):
        r = parse_announcement("Local hackathon submissions close 21 Dec 2026 18:00 UTC")
        self.assertEqual(r["deadline_utc"], "2026-12-21T18:00:00+00:00")

    def test_local_time_as_zone_refused(self):
        with self.assertRaises(ValueError) as cm:
            parse_announcement("Submissions close 21 Dec 2026 18:00 local time")
        self.assertIn("local time", str(cm.exception))

    def test_date_only_never_guesses_midnight(self):
        with self.assertRaises(ValueError) as cm:
            parse_announcement("Deadline 2026-12-22 WIB")
        self.assertIn("no time", str(cm.exception))
        with self.assertRaises(ValueError) as cm:
            parse_deadline("2026-12-22 WIB")
        self.assertIn("needs a time", str(cm.exception))
        with self.assertRaises(ValueError):
            parse_deadline("2026-12-22T00:00:00+00:00".replace("T00:00:00", ""))


class IcsCsvImport(unittest.TestCase):
    def test_ics_evil_url_and_name_cannot_inject_event(self):
        evil = proj("Evil\r\nBEGIN:VEVENT\r\nSUMMARY:Fake", "building",
                    "2027-01-01T00:00:00+00:00",
                    url="https://x.co/\r\nBEGIN:VEVENT\r\nSUMMARY:Fake")
        ics = to_ics([evil])
        lines = ics.split("\r\n")
        self.assertEqual(lines.count("BEGIN:VEVENT"), 1)
        self.assertNotIn("SUMMARY:Fake", lines)

    def test_ics_roundtrip_comma_semicolon_backslash(self):
        p = proj("Probe, one; two", "registered", "2027-01-01T00:00:00+00:00",
                 notes="a, b; c")
        back = from_ics(to_ics([p]))[0]
        self.assertEqual(back["name"], "Probe, one; two")
        self.assertIn("a, b; c", back["notes"])
        self.assertNotIn("\\,", back["notes"])

    def test_ics_import_bad_url_refused(self):
        ics = ("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nSUMMARY:X\r\n"
               "DTSTART:20270101T000000Z\r\nURL:https://x.co/ BEGIN:VEVENT\r\n"
               "END:VEVENT\r\nEND:VCALENDAR\r\n")
        with self.assertRaises(ValueError):
            from_ics(ics)

    def test_csv_formula_escape_roundtrips(self):
        p = proj("-cmd", "registered", "2027-01-01T00:00:00+00:00",
                 notes="=evil", prize="+100", owner="@me")
        text = to_csv([p])
        self.assertIn("'-cmd", text)  # still escaped for spreadsheets
        back = from_csv(text)[0]
        self.assertEqual(back["name"], "-cmd")
        self.assertEqual(back["notes"], "=evil")
        self.assertEqual(back["prize"], "+100")
        self.assertEqual(back["owner"], "@me")

    def test_csv_missing_optional_columns_default(self):
        rows = from_csv("name,deadline\nSolo,2027-01-01T00:00:00+00:00\n")
        self.assertEqual(rows[0]["kind"], "hackathon")
        self.assertEqual(rows[0]["owner"], "")


class SearchScope(unittest.TestCase):
    def test_search_does_not_match_everything(self):
        items = [proj("Alpha", "registered", "2027-01-01T00:00:00+00:00"),
                 proj("Beta", "building", "2027-01-02T00:00:00+00:00")]
        for q in ("wib", "status", "countdown", "zones", "health"):
            self.assertEqual(filter_projects(items, q=q), [], q)
        self.assertEqual([p["name"] for p in filter_projects(items, q="alpha")], ["Alpha"])
        self.assertEqual([p["name"] for p in filter_projects(items, q="registered")], ["Alpha"])


class ErrorMessages(unittest.TestCase):
    def test_null_and_wrong_type_fields_are_clear(self):
        cases = [({"name": None, "deadline": "2027-01-01 00:00 UTC"}, "name required"),
                 ({"name": 123, "deadline": "2027-01-01 00:00 UTC"}, "name required"),
                 ({"name": "X", "deadline": 123}, "deadline must be text"),
                 ({"name": "X", "deadline": "2027-01-01 00:00 UTC", "kind": None}, "kind must be one of"),
                 ({"name": "X", "deadline": "2027-01-01 00:00 UTC", "status": 5}, "status must be one of"),
                 ({"name": "X", "deadline": "2027-01-01 00:00 UTC", "tags": None}, "tags must be a list"),
                 ({"name": "X", "deadline": "2027-01-01 00:00 UTC", "tags": [1]}, "tags must be text"),
                 ({"name": "X", "deadline": "2027-01-01 00:00 UTC", "notes": 5}, "notes must be text")]
        for payload, want in cases:
            with self.assertRaises(ValueError, msg=str(payload)) as cm:
                validate_project(payload)
            self.assertIn(want, str(cm.exception), payload)


class JsMirrorGuards(unittest.TestCase):
    HTML = (ROOT / "index.html").read_text()

    def test_actionable_mirror(self):
        self.assertIn("const ACTIONABLE=['idea','registered','building']", self.HTML)
        self.assertIn("ACTIONABLE.includes(p.status)", self.HTML)
        self.assertNotIn("JSON.stringify(p).toLowerCase().includes(q)", self.HTML)

    def test_static_audit_wording_is_honest(self):
        self.assertIn("plain local audit list on this device (no hash chain)", self.HTML)
        self.assertNotIn("every change is hash-chained", self.HTML)

    def test_ics_url_guard_and_import_dedupe_mirror(self):
        self.assertIn("if(validUrl(p.url)&&p.url)lines.push('URL:'", self.HTML)
        self.assertIn("function mergeImported(incoming)", self.HTML)
        self.assertIn("function icsUnescape(v)", self.HTML)

    def test_parser_mirror(self):
        self.assertIn("ap=='malam'", self.HTML)
        self.assertIn("local time", self.HTML)
        self.assertIn("refusing to guess midnight", self.HTML)

    def test_service_worker_cache_bumped(self):
        self.assertIn("deadline-ops-v14", (ROOT / "sw.js").read_text())


class ApiRegressions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import server
        cls.server = server
        cls.old_db = server.DB
        fd, cls.dbpath = tempfile.mkstemp(suffix=".db")
        os.close(fd); os.remove(cls.dbpath)
        server.DB = cls.dbpath
        from http.server import ThreadingHTTPServer
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), server.H)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.server.DB = cls.old_db
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(cls.dbpath + suffix):
                os.remove(cls.dbpath + suffix)

    def req(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data,
                                   method=method, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(r) as resp:
                return resp.status, json.loads(resp.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def test_export_reimport_is_noop_with_skipped_count(self):
        s, p = self.req("POST", "/api/projects",
                        {"name": "RoundTrip", "deadline": "2027-06-01 00:00 UTC"})
        self.assertEqual(s, 201)
        s, exp = self.req("GET", "/api/export.json")
        mine = [x for x in exp["projects"] if x["name"] == "RoundTrip"]
        s, j = self.req("POST", "/api/import", {"projects": mine})
        self.assertEqual((j["imported"], j["skipped_duplicates"]), (0, 1))

    def test_import_twice_dedupes_csv_and_json(self):
        payload = {"projects": [{"name": "DupJson", "deadline": "2027-07-01 00:00 UTC"}]}
        self.assertEqual(self.req("POST", "/api/import", payload)[1]["imported"], 1)
        j = self.req("POST", "/api/import", payload)[1]
        self.assertEqual((j["imported"], j["skipped_duplicates"]), (0, 1))
        csv_text = ("name,kind,status,priority,deadline,url,prize,tags,notes\n"
                    "DupCsv,other,registered,normal,2027-07-02T00:00:00+00:00,,,,\n")
        self.assertEqual(self.req("POST", "/api/import", {"csv": csv_text})[1]["imported"], 1)
        j = self.req("POST", "/api/import", {"csv": csv_text})[1]
        self.assertEqual((j["imported"], j["skipped_duplicates"]), (0, 1))

    def test_put_delete_require_api_prefix(self):
        s, p = self.req("POST", "/api/projects",
                        {"name": "Prefix", "deadline": "2027-08-01 00:00 UTC"})
        pid = p["id"]
        self.assertEqual(self.req("PUT", f"/foo/{pid}", {"name": "Nope"})[0], 404)
        self.assertEqual(self.req("DELETE", f"/foo/{pid}")[0], 404)
        self.assertEqual(self.req("PUT", f"/api/projects/{pid}/extra", {"name": "Nope"})[0], 404)
        s, j = self.req("GET", "/api/projects?q=Prefix")
        self.assertEqual(j["count"], 1)  # untouched

    def test_name_null_error_is_clear(self):
        s, j = self.req("POST", "/api/projects",
                        {"name": None, "deadline": "2027-01-01 00:00 UTC"})
        self.assertEqual(s, 400)
        self.assertIn("name required", j["error"])

    def test_concurrent_put_different_fields_both_survive(self):
        s, p = self.req("POST", "/api/projects",
                        {"name": "Race", "deadline": "2027-09-01 00:00 UTC",
                         "notes": "orig", "prize": "orig"})
        pid = p["id"]
        threads = [threading.Thread(target=self.req, args=("PUT", f"/api/projects/{pid}", {"notes": "from-A"})),
                   threading.Thread(target=self.req, args=("PUT", f"/api/projects/{pid}", {"prize": "from-B"}))]
        [t.start() for t in threads]; [t.join() for t in threads]
        s, j = self.req("GET", "/api/projects?q=Race")
        self.assertEqual((j["projects"][0]["notes"], j["projects"][0]["prize"]),
                         ("from-A", "from-B"))

    def test_stats_conflicts_capped_with_total(self):
        many = {"projects": [{"name": f"Cap{i}", "status": "building",
                              "deadline": "2027-10-01 00:00 UTC"} for i in range(30)]}
        self.req("POST", "/api/import", many)
        s, stats = self.req("GET", "/api/stats")
        self.assertLessEqual(len(stats["conflicts"]), 100)
        self.assertGreaterEqual(stats["conflicts_total"], 435)
        self.assertTrue(stats["conflicts_truncated"])
        self.assertIn("done", stats["urgency"])


if __name__ == "__main__":
    unittest.main()
