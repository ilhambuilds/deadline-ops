import json, os, pathlib, sys, threading, unittest, urllib.request, urllib.error
sys.path.insert(0, '.')
os.environ.setdefault("DEADLINE_OPS_DB", "/tmp/deadline_ops_test.db")
from app_core import (precision_certificate, verify_certificate, sprint_line_count,
                      freestyle_prompt, endurance_readiness, validate_project,
                      sample_seed, palette_search)
ROOT = pathlib.Path(__file__).parent.parent
HTML = (ROOT / "index.html").read_text()

class PrecisionTool(unittest.TestCase):
    def test_certificate_accepts_strict_deadline(self):
        c = precision_certificate("Deadline Selasa 22 Desember 2026 pukul 01.00 WIB")
        self.assertEqual(c["deadline_utc"], "2026-12-21T18:00:00+00:00")
        self.assertEqual(c["zones"]["WIB"], "2026-12-22 01:00 WIB")
        self.assertEqual(len(c["digest"]), 64)
        self.assertTrue(verify_certificate(c))
    def test_certificate_refuses_ambiguous(self):
        with self.assertRaises(ValueError):
            precision_certificate("deadline 22/12/2026 01:00")
        with self.assertRaises(ValueError):
            precision_certificate("deadline 22 Desember 2026 pukul 01.00")
    def test_tampered_certificate_fails_even_with_new_digest(self):
        c = precision_certificate("Submissions close 21 Dec 2026 18:00 UTC")
        c["deadline_utc"] = "2026-12-21T19:00:00+00:00"
        self.assertFalse(verify_certificate(c))

class SprintTool(unittest.TestCase):
    def test_counts_every_physical_line(self):
        r = sprint_line_count("a = 1\n# comment\n\nb = 2\n")
        self.assertEqual((r["total_lines"], r["code_lines"], r["blank_lines"]), (4, 2, 1))
        self.assertTrue(r["within_limit"]); self.assertEqual(r["remaining"], 296)
    def test_over_cap_verdict(self):
        r = sprint_line_count("\n".join("x" for _ in range(301)))
        self.assertFalse(r["within_limit"]); self.assertIn("1 over", r["verdict"])
    def test_rejects_empty_and_bad_limit(self):
        with self.assertRaises(ValueError): sprint_line_count("  ")
        with self.assertRaises(ValueError): sprint_line_count("x", 0)

class FreestyleTool(unittest.TestCase):
    def test_same_seed_same_prompt(self):
        self.assertEqual(freestyle_prompt("ilham"), freestyle_prompt("ilham"))
        self.assertIn("constraint:", freestyle_prompt("ilham")["prompt"])
    def test_seed_changes_prompt_space(self):
        prompts = {freestyle_prompt(f"seed-{i}")["prompt"] for i in range(20)}
        self.assertGreater(len(prompts), 5)

class EnduranceTool(unittest.TestCase):
    def test_empty_system_scores_half(self):
        r = endurance_readiness([])
        self.assertEqual(r["score"], 50); self.assertEqual(r["total"], 0)
    def test_sample_system_checks(self):
        r = endurance_readiness([validate_project(s) for s in sample_seed()])
        self.assertEqual(r["total"], 4); self.assertGreaterEqual(r["avg_health"], 70)
        self.assertEqual(len(r["checks"]), 4)

class TrackToolsUi(unittest.TestCase):
    def test_panel_sidebar_palette_wired(self):
        for x in ['id="trackTools"', 'id="toolPrecision"', 'id="toolSprint"',
                  'id="toolFreestyle"', 'id="toolEndurance"', 'href="#/track-tools"',
                  "function precisionTool()", "function sprintTool()",
                  "function freestyleTool()", "function enduranceTool()",
                  "'tool:precision'", "'tool:sprint'", "'tool:freestyle'",
                  "'tool:endurance'", "ALWAYS ON TIME"]:
            self.assertIn(x, HTML)
        self.assertNotIn("DEADLINE " + "OS", HTML)
    def test_palette_search_finds_track_tools(self):
        ids = [a["id"] for a in palette_search([], "sprint lines")["actions"]]
        self.assertIn("tool:sprint", ids)

class TrackToolsApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import server
        from http.server import ThreadingHTTPServer
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), server.H)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
    def req(self, path, method="GET", data=None):
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}" + path, method=method,
            data=json.dumps(data).encode() if data is not None else None,
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(r) as resp:
                return resp.status, json.loads(resp.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")
    def test_precision_and_sprint_endpoints(self):
        s, j = self.req("/api/tools/precision", "POST",
                        {"text": "Deadline Selasa 22 Desember 2026 pukul 01.00 WIB"})
        self.assertEqual(s, 200); self.assertEqual(j["tool"], "precision")
        s, j = self.req("/api/tools/precision", "POST", {"text": "deadline 22/12/2026"})
        self.assertEqual(s, 400)
        s, j = self.req("/api/tools/sprint", "POST", {"code": "a\nb\n", "limit": 300})
        self.assertEqual((s, j["total_lines"]), (200, 2))
    def test_freestyle_and_endurance_endpoints(self):
        s, j = self.req("/api/tools/freestyle?seed=ilham")
        self.assertEqual((s, j["tool"]), (200, "freestyle"))
        s, j = self.req("/api/tools/endurance")
        self.assertEqual((s, j["tool"]), (200, "endurance")); self.assertIn("checks", j)

if __name__ == "__main__":
    unittest.main()

class DeepenedTrackTools(unittest.TestCase):
    def test_certificate_bilingual_summary(self):
        from app_core import verify_certificate_detail
        c = precision_certificate("Deadline Selasa 22 Desember 2026 pukul 01.00 WIB")
        self.assertIn("Batas akhirnya 2026-12-22 01:00 WIB", c["summary_id"])
        self.assertEqual(c["weekday"]["id"], "Selasa")
        c["zones"] = dict(c["zones"], WIB="tampered")
        d = verify_certificate_detail(c)
        self.assertFalse(d["valid"]); self.assertEqual(d["mismatched_fields"], ["zones"])
    def test_sprint_deep_stats(self):
        r = sprint_line_count("x" * 120 + "\n# c\n\nb = 2")
        self.assertEqual(r["comment_lines"], 1)
        self.assertEqual(r["longest_line"], {"number": 1, "length": 120})
        self.assertEqual(r["long_lines_over_100"], 1)
        self.assertEqual(r["cut_needed"], 0)
    def test_freestyle_variants_deterministic(self):
        a, b = freestyle_prompt("ilham", 3), freestyle_prompt("ilham", 3)
        self.assertEqual(a, b); self.assertEqual(len(a["variants"]), 3)
        self.assertEqual(a["prompt"], a["variants"][0]["prompt"])
        with self.assertRaises(ValueError):
            freestyle_prompt("ilham", 9)
    def test_endurance_actions_and_weakest(self):
        r = endurance_readiness([validate_project(s) for s in sample_seed()])
        self.assertTrue(r["actions"]); self.assertIn("Conflict", r["actions"][0])
        self.assertIsNotNone(r["weakest"]); self.assertIsNotNone(r["next_deadline"])
        self.assertIn("Add your first", endurance_readiness([])["actions"][0])
    def test_deepened_ui_wired(self):
        for x in ['id="precDownload"', 'id="precVerify"', 'id="freeCount"',
                  "function downloadCertificate()", "function verifyCertificateUI()",
                  "function pickFreestyle(", "budget_used_pct", "Next actions"]:
            self.assertIn(x, HTML)
