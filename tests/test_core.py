import sys, unittest
from datetime import datetime, timezone
sys.path.insert(0,'.')
from app_core import *

class T(unittest.TestCase):
 def test_wib(self): self.assertEqual(parse_deadline("2026-12-22 01:00 WIB").isoformat(),"2026-12-21T18:00:00+00:00")
 def test_wita(self): self.assertEqual(parse_deadline("2026-12-22 01:00 WITA").hour,17)
 def test_wit(self): self.assertEqual(parse_deadline("2026-12-22 01:00 WIT").hour,16)
 def test_utc(self): self.assertEqual(parse_deadline("2026-12-22 01:00 UTC").hour,1)
 def test_offset(self): self.assertEqual(parse_deadline("2026-12-22T01:00+07:00").hour,18)
 def test_z(self): self.assertEqual(parse_deadline("2026-12-22T01:00Z").hour,1)
 def test_no_zone_refused(self):
  with self.assertRaises(ValueError): parse_deadline("2026-12-22 01:00")
 def test_empty_refused(self):
  with self.assertRaises(ValueError): parse_deadline("")
 def test_garbage_refused(self):
  with self.assertRaises(Exception): parse_deadline("next friday-ish WIB")
 def test_double_zone_refused(self):
  with self.assertRaises(ValueError): parse_deadline("2026-12-22T01:00+07:00 WIB")
 def test_zones_table(self):
  z=fmt_zones(parse_deadline("2026-12-22 01:00 WIB"))
  self.assertEqual(z["WIB"],"2026-12-22 01:00 WIB"); self.assertEqual(z["WITA"],"2026-12-22 02:00 WITA")
  self.assertEqual(z["WIT"],"2026-12-22 03:00 WIT"); self.assertEqual(z["UTC"],"2026-12-21 18:00 UTC")
 def test_countdown(self):
  now=datetime(2026,12,19,tzinfo=timezone.utc); c=countdown(parse_deadline("2026-12-22 01:00 WIB"),now)
  self.assertEqual(c["urgency"],"soon"); self.assertTrue(c["label"].startswith("2d"))
 def test_overdue(self):
  now=datetime(2027,1,1,tzinfo=timezone.utc); self.assertEqual(countdown(parse_deadline("2026-12-22 01:00 WIB"),now)["urgency"],"overdue")
 def test_critical(self):
  now=datetime(2026,12,21,12,tzinfo=timezone.utc); self.assertEqual(countdown(parse_deadline("2026-12-22 01:00 WIB"),now)["urgency"],"critical")
 def test_validate_defaults(self):
  p=validate_project({"name":"X","deadline":"2026-12-22 01:00 WIB"})
  self.assertEqual(p["kind"],"hackathon"); self.assertEqual(p["status"],"idea")
 def test_bad_status(self):
  with self.assertRaises(ValueError): validate_project({"name":"X","deadline":"2026-12-22 01:00 WIB","status":"nope"})
 def test_bad_kind(self):
  with self.assertRaises(ValueError): validate_project({"name":"X","deadline":"2026-12-22 01:00 WIB","kind":"nope"})
 def test_bad_priority(self):
  with self.assertRaises(ValueError): validate_project({"name":"X","deadline":"2026-12-22 01:00 WIB","priority":"nope"})
 def test_long_name(self):
  with self.assertRaises(ValueError): validate_project({"name":"x"*121,"deadline":"2026-12-22 01:00 WIB"})
 def test_tags_string(self):
  p=validate_project({"name":"X","deadline":"2026-12-22 01:00 WIB","tags":"a,b"}); self.assertEqual(p["tags"],["a","b"])
 def test_partial(self): self.assertEqual(validate_project({"status":"building"},partial=True),{"status":"building"})
 def test_filter(self):
  items=[validate_project(s) for s in SEED]
  self.assertEqual(len(filter_projects(items,status="building")),2)
  self.assertEqual(len(filter_projects(items,q="sprint")),1)
  self.assertEqual(len(filter_projects(items,tag="playable-first")),1)
  self.assertEqual(len(filter_projects(items,kind="game-jam")),1)
 def test_sorted(self):
  items=[validate_project(s) for s in SEED]; out=filter_projects(items)
  self.assertEqual(out[0]["name"],"Sample hackathon sprint")
 def test_csv_roundtrip(self):
  items=[validate_project(s) for s in SEED]; back=from_csv(to_csv(items)); self.assertEqual(len(back),len(items))
  self.assertEqual(back[0]["name"],items[0]["name"])
 def test_csv_hostile(self):
  with self.assertRaises(Exception): from_csv("name,deadline\nX,not-a-date\n")
 def test_audit_hash_changes(self):
  self.assertNotEqual(audit_hash("A",{"x":1}),audit_hash("B",{"x":1}))
 def test_seed_valid(self):
  for s in SEED: validate_project(s)
 def test_enrich(self):
  e=enrich(validate_project(SEED[0])); self.assertIn("zones",e); self.assertIn("countdown",e)
 def test_xss_name_kept_as_data(self):
  p=validate_project({"name":"<script>alert(1)</script>","deadline":"2026-12-22 01:00 WIB"}); self.assertIn("<script>",p["name"])  # escaped in UI
 def test_javascript_url_refused(self):
  with self.assertRaises(ValueError): validate_project({"name":"X","deadline":"2026-12-22 01:00 WIB","url":"javascript:alert(1)"})
 def test_feb29_nonleap_refused(self):
  with self.assertRaises(Exception): parse_deadline("2027-02-29 01:00 WIB")
 def test_csv_formula_escaped(self):
  p=validate_project({"name":"=cmd","deadline":"2026-12-22 01:00 WIB","prize":"@prize","notes":"+note","tags":["-tag"]}); out=to_csv([p]); self.assertIn("'=cmd",out); self.assertIn("'@prize",out); self.assertIn("'+note",out); self.assertIn("'-tag",out)
 def test_huge_import_refused(self):
  with self.assertRaises(ValueError): from_csv("x"*1000001)
if __name__=="__main__": unittest.main()
