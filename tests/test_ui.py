import pathlib, unittest
HTML=(pathlib.Path(__file__).parent.parent/"index.html").read_text()
class UiPolish(unittest.TestCase):
 def test_inter_self_hosted_no_google_font(self):
  self.assertNotIn("fonts.googleapis",HTML);self.assertNotIn("fonts.gstatic",HTML)
  self.assertIn("@font-face",HTML);self.assertIn("fonts/inter-latin-wght-normal.woff2",HTML)
  self.assertIn("font-weight:100 900",HTML);self.assertIn("font-display:swap",HTML)
  root=pathlib.Path(__file__).parent.parent
  self.assertTrue((root/"fonts/inter-latin-wght-normal.woff2").exists())
  self.assertTrue((root/"fonts/LICENSE-Inter.txt").exists())
  self.assertIn("/fonts/inter-latin-wght-normal.woff2",(root/"server.py").read_text())
  self.assertIn("/fonts/inter-latin-wght-normal.woff2",(root/"sw.js").read_text())
 def test_conflict_focus_and_avg_health(self):
  for x in ["conflictFocus","focus","earlier deadline","Avg health","average health"]:
   self.assertIn(x,HTML)
 def test_mobile_blur_off_and_focus(self):
  self.assertIn("backdrop-filter:none!important",HTML);self.assertIn(":focus-visible",HTML)
 def test_empty_skeleton_semantic_sidebar(self):
  for x in ["Clear filters","skel","b-critical","b-submitted","paintNav","No account, no password","Strict timezones. Zero guessing."]:
   self.assertIn(x,HTML)
if __name__=="__main__":unittest.main()
