import json, pathlib, sys, unittest, urllib.request, urllib.error, threading
from datetime import datetime, timezone, timedelta
sys.path.insert(0, '.')
from app_core import (TEMPLATES, apply_template, focus_strip, palette_search,
                      validate_project, health_score, SEED, sample_seed)
import server
from http.server import ThreadingHTTPServer

NOW = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)
HTML = pathlib.Path("index.html").read_text()

def proj(name, hours, **kw):
    dl = (NOW + timedelta(hours=hours)).isoformat()
    return validate_project({"name": name, "deadline": dl, **kw})

class Templates(unittest.TestCase):
    def test_three_templates(self):
        self.assertEqual(sorted(TEMPLATES), ["bounty", "game-jam", "hackathon-72h"])
    def test_offsets_and_kinds(self):
        for key, hours, kind in [("hackathon-72h", 72, "hackathon"),
                                  ("bounty", 168, "bounty"),
                                  ("game-jam", 48, "game-jam")]:
            p = apply_template(key, NOW)
            self.assertEqual(p["kind"], kind)
            self.assertEqual(datetime.fromisoformat(p["deadline"]), NOW + timedelta(hours=hours))
            validate_project(p)  # template output must pass normal validation
            self.assertTrue(p["tags"] and p["notes"])
    def test_custom_name_and_unknown(self):
        self.assertEqual(apply_template("bounty", NOW, "Shopify hunt")["name"], "Shopify hunt")
        with self.assertRaises(ValueError):
            apply_template("nope", NOW)

class FocusStrip(unittest.TestCase):
    def test_buckets_and_window(self):
        items = [proj("Over", -5), proj("Soon24", 10), proj("Soon48", 40), proj("Far", 100)]
        out = focus_strip(items, NOW)
        self.assertEqual([x["name"] for x in out], ["Over", "Soon24", "Soon48"])
        self.assertEqual([x["bucket"] for x in out], ["overdue", "due-24h", "due-48h"])
    def test_closed_excluded(self):
        items = [proj("Won", 5, status="won"), proj("Open", 6, status="building")]
        self.assertEqual([x["name"] for x in focus_strip(items, NOW)], ["Open"])
    def test_urgency_sort_priority_tiebreak(self):
        items = [proj("LowSame", 20, priority="low"), proj("CritSame", 20, priority="critical"),
                 proj("Earlier", 2, priority="low")]
        self.assertEqual([x["name"] for x in focus_strip(items, NOW)],
                         ["Earlier", "CritSame", "LowSame"])
    def test_carries_health_and_hours(self):
        out = focus_strip([proj("X", 12)], NOW)[0]
        self.assertEqual(out["hours_left"], 12.0); self.assertIn("health", out)

class Palette(unittest.TestCase):
    def setUp(self):
        self.items = [validate_project(s) for s in sample_seed(NOW)]
        for i, p in enumerate(self.items): p["id"] = f"id{i}"
    def test_action_search(self):
        r = palette_search(self.items, "template game")
        self.assertEqual([a["id"] for a in r["actions"]], ["template:game-jam"])
    def test_project_search_by_tag_and_name(self):
        r = palette_search(self.items, "playable-first")
        self.assertEqual([p["label"] for p in r["projects"]], ["Sample game jam entry"])
        self.assertTrue(palette_search(self.items, "sample")["projects"])
    def test_empty_query_lists_all_actions(self):
        r = palette_search(self.items, "")
        self.assertGreaterEqual(len(r["actions"]), 14)
        self.assertEqual(len(r["projects"]), len(SEED))
    def test_no_match(self):
        r = palette_search(self.items, "zzzznope")
        self.assertEqual(r, {"actions": [], "projects": []})

class SampleDemo(unittest.TestCase):
    def test_every_sample_has_notes_and_tags(self):
        for s in sample_seed(NOW):
            self.assertTrue(len(s["notes"]) > 40, s["name"])
            self.assertGreaterEqual(len(s["tags"]), 3, s["name"])
    def test_sample_is_neutral_and_optional(self):
        samples = sample_seed(NOW)
        self.assertEqual(len(samples), 4)
        self.assertTrue(all(s["name"].startswith("Sample ") for s in samples))
        joined = " ".join(s["name"] + s["notes"] for s in samples)
        for legacy in ("Code Olympics", "Codegeist", "Sentry", "RUN Winter", "HYPE CALL"):
            self.assertNotIn(legacy, joined)
    def test_sample_deadlines_are_relative_and_alive(self):
        samples = sample_seed(NOW)
        deadlines = [datetime.fromisoformat(s["deadline"]) for s in samples]
        self.assertTrue(all(d > NOW for d in deadlines))
        self.assertEqual(deadlines[0], NOW + timedelta(hours=30))
        self.assertEqual(deadlines[1], NOW + timedelta(hours=54))
    def test_health_realistic_spread(self):
        scores = [health_score(validate_project(s), NOW) for s in sample_seed(NOW)]
        self.assertTrue(all(0 <= x <= 100 for x in scores))
        self.assertLess(min(scores), max(scores))  # not all identical

class UiHooks(unittest.TestCase):
    def test_palette_focus_templates_in_ui(self):
        for x in ["openPalette", "palInput", "ArrowDown", "Escape", "focusStrip",
                  "renderFocus", "due <24h", "applyTemplate('hackathon-72h')",
                  "applyTemplate('bounty')", "applyTemplate('game-jam')",
                  "Command palette", "Focus / Today"]:
            self.assertIn(x, HTML)
    def test_static_host_skips_api_probe(self):
        self.assertIn("STATIC_HOST", HTML); self.assertIn("pages\\.dev", HTML)
    def test_no_google_font_still(self):
        self.assertNotIn("fonts.googleapis", HTML)

_srv = ThreadingHTTPServer(("127.0.0.1", 0), server.H)
threading.Thread(target=_srv.serve_forever, daemon=True).start()
PORT = _srv.server_address[1]
def req(path, method="GET", data=None):
    r = urllib.request.Request(f"http://127.0.0.1:{PORT}" + path, method=method,
        data=json.dumps(data).encode() if data is not None else None,
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")

class ApiNew(unittest.TestCase):
    def test_templates_list_and_create(self):
        s, j = req("/api/templates"); self.assertEqual(len(j["templates"]), 3)
        s, p = req("/api/templates/game-jam", "POST", {"name": "Jam Test"})
        self.assertEqual(s, 201); self.assertEqual(p["kind"], "game-jam")
        self.assertEqual(p["name"], "Jam Test")
        req("/api/projects/" + p["id"], "DELETE")
    def test_template_unknown_400(self):
        self.assertEqual(req("/api/templates/nope", "POST", {})[0], 400)
    def test_focus_and_palette_endpoints(self):
        req("/api/seed", "POST", {})
        s, j = req("/api/focus"); self.assertIn("focus", j); self.assertIn("due_24h", j)
        s, j = req("/api/palette?q=export%20ics")
        self.assertEqual([a["id"] for a in j["actions"]], ["export:ics"])
        s, j = req("/api/stats"); self.assertIn("focus", j)

if __name__ == "__main__":
    unittest.main()
