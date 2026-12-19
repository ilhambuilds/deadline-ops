import json, os, pathlib, sqlite3, sys, threading, unittest
import urllib.request, urllib.error
sys.path.insert(0, '.')
os.environ.setdefault("DEADLINE_OPS_DB", "/tmp/deadline_ops_test.db")
import server
from app_core import parse_deadline, partition_stored
from http.server import ThreadingHTTPServer

srv = ThreadingHTTPServer(("127.0.0.1", 0), server.H)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
HTML = (pathlib.Path(__file__).parent.parent / "index.html").read_text()


def req(path, method="GET", data=None, headers=None, raw=None):
    body = raw if raw is not None else (json.dumps(data).encode() if data is not None else None)
    h = {"Content-Type": "application/json"}
    if headers:
        h.update(headers)
    r = urllib.request.Request(f"http://127.0.0.1:{port}" + path, method=method,
                               data=body, headers=h)
    try:
        with urllib.request.urlopen(r) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


class DeadlineRange(unittest.TestCase):
    def test_year_9999_refused(self):
        with self.assertRaises(ValueError):
            parse_deadline("9999-12-31 23:59 UTC")

    def test_years_outside_2000_2100_refused(self):
        for s in ("1999-12-31 23:59 UTC", "2101-01-01 00:00 UTC",
                  "2000-01-01 00:30 WIB"):  # last is 1999 in UTC
            with self.assertRaises(ValueError, msg=s):
                parse_deadline(s)

    def test_boundary_years_accepted(self):
        self.assertEqual(parse_deadline("2100-12-31 23:59 UTC").year, 2100)
        self.assertEqual(parse_deadline("2026-12-22 01:00 WIB").isoformat(),
                         "2026-12-21T18:00:00+00:00")

    def test_partition_stored_skips_corrupt(self):
        good = {"id": "a", "name": "Ok", "kind": "hackathon", "status": "building",
                "priority": "high", "deadline_utc": "2027-01-01T00:00:00+00:00",
                "url": "", "prize": "", "notes": "", "tags": []}
        bad = dict(good, id="b", deadline_utc="9999-12-31T23:59:00+00:00")
        valid, corrupt = partition_stored([good, bad, "junk", None])
        self.assertEqual([p["id"] for p in valid], ["a"])
        self.assertEqual(corrupt, 3)


class ApiHardening(unittest.TestCase):
    def test_9999_create_refused_and_system_survives(self):
        s, _ = req("/api/projects", "POST",
                   {"name": "Huge", "deadline": "9999-12-31 23:59 UTC"})
        self.assertEqual(s, 400)
        s, j = req("/api/projects")
        self.assertEqual(s, 200)
        self.assertNotIn("Huge", [p["name"] for p in j["projects"]])
        s, _ = req("/api/stats")
        self.assertEqual(s, 200)

    def test_corrupt_row_skipped_and_reported(self):
        req("/api/seed", "POST", {})
        c = sqlite3.connect(server.DB)
        c.execute("INSERT OR REPLACE INTO projects(id,data,created,updated) VALUES(?,?,?,?)",
                  ("corrupt1", json.dumps({"id": "corrupt1", "name": "Poison",
                                            "kind": "hackathon", "status": "building",
                                            "priority": "high",
                                            "deadline_utc": "9999-12-31T23:59:00+00:00",
                                            "tags": []}), "x", "x"))
        c.execute("INSERT OR REPLACE INTO projects(id,data,created,updated) VALUES(?,?,?,?)",
                  ("corrupt2", "{not json", "x", "x"))
        c.commit(); c.close()
        try:
            s, j = req("/api/projects")
            self.assertEqual(s, 200)
            self.assertGreaterEqual(j["corrupt_skipped"], 2)
            self.assertNotIn("Poison", [p["name"] for p in j["projects"]])
            s, j = req("/api/stats")
            self.assertEqual(s, 200)
            self.assertGreaterEqual(j["corrupt_skipped"], 2)
        finally:
            c = sqlite3.connect(server.DB)
            c.execute("DELETE FROM projects WHERE id IN ('corrupt1','corrupt2')")
            c.commit(); c.close()

    def test_csrf_text_plain_refused(self):
        s, _ = req("/api/projects", "POST", raw=b'{"name":"X","deadline":"2027-01-01 00:00 UTC"}',
                   headers={"Content-Type": "text/plain"})
        self.assertEqual(s, 415)

    def test_csrf_foreign_origin_refused(self):
        s, _ = req("/api/projects", "POST",
                   {"name": "X", "deadline": "2027-01-01 00:00 UTC"},
                   headers={"Origin": "https://evil.example"})
        self.assertEqual(s, 403)

    def test_foreign_host_refused(self):
        s, _ = req("/api/projects", headers={"Host": "evil.example"})
        self.assertEqual(s, 403)

    def test_same_origin_write_accepted(self):
        s, p = req("/api/projects", "POST",
                   {"name": "Same Origin", "deadline": "2027-01-01 00:00 UTC"},
                   headers={"Origin": f"http://127.0.0.1:{port}"})
        self.assertEqual(s, 201)
        s, _ = req("/api/projects/" + p["id"], "DELETE",
                   headers={"Origin": "https://evil.example"})
        self.assertEqual(s, 403)
        s, j = req("/api/projects/" + p["id"], "DELETE")
        self.assertEqual(j["deleted"], p["id"])

    def test_malformed_json_is_400(self):
        s, _ = req("/api/projects", "POST", raw=b"{oops")
        self.assertEqual(s, 400)

    def test_error_status_split(self):
        self.assertEqual(server.error_status(ValueError("bad input")), 400)
        self.assertEqual(server.error_status(RuntimeError("boom")), 500)
        self.assertEqual(server.error_status(server.HttpError(403, "no")), 403)


class NoFakeLogin(unittest.TestCase):
    def test_login_ui_removed(self):
        for x in ("loginBtn", "logoutBtn", "loginModal", "doLogin", "openLogin",
                  "paintUser", ">Login<", "Demo login"):
            self.assertNotIn(x, HTML)
        self.assertIn("No account, no password", HTML)

    def test_js_deadline_clamp_mirrored(self):
        self.assertIn("deadline year must be 2000-2100", HTML)
        self.assertIn("validStored", HTML)
        self.assertIn("cleanStored", HTML)


if __name__ == "__main__":
    unittest.main()
