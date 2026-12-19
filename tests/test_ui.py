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
 def test_dashboard_starts_empty_sample_is_optional(self):
  self.assertIn("return raw==null?[]:cleanStored(raw)",HTML)
  self.assertIn("You don't have any deadlines",HTML)
  self.assertIn("Create your first deadline",HTML)
  self.assertIn("No deadlines",HTML)
  self.assertIn("Load sample demo (optional)",HTML)
  self.assertIn("function sampleSeed()",HTML)
  self.assertIn("Sample hackathon sprint",HTML)
  self.assertIn("btn-red\" onclick=\"addProject()\">${icon('plus')} Create your first deadline",HTML)
 def test_legacy_seed_projects_are_not_shown(self):
  self.assertIn("/^seed[0-4]$/",HTML)
  for legacy in ("Code Olympics Winter 2026","Codegeist Context Brief","Sentry Agent Tracing","RUN Winter Jam","HYPE CALL Cloud9"):
   self.assertNotIn(legacy,HTML)
 def test_professional_svg_icons_no_emoji(self):
  self.assertIn('class="icon-sprite"',HTML)
  self.assertIn('<symbol id="i-bell"',HTML)
  self.assertIn('<symbol id="i-target"',HTML)
  self.assertIn("icon=(n,cls='icon')",HTML)
  self.assertGreaterEqual(HTML.count('<use href="#i-'),20)
  pictographs=[c for c in HTML if ord(c)>=0x2600]
  self.assertEqual(pictographs,[])
 def test_empty_skeleton_semantic_sidebar(self):
  for x in ["Clear filters","skel","b-critical","b-submitted","paintNav","No account, no password","Strict timezones. Zero guessing."]:
   self.assertIn(x,HTML)

 def test_mockup_typography_inter_no_mono_ui(self):
  for x in ["Mockup typography",".hero h1{font-weight:700",".sidebar a{font-weight:500",".badge,.tagline,th,.tl .when,kbd{font-family:var(--font)}",".count{font-family:var(--font);font-weight:700","-webkit-font-smoothing:antialiased"]:
   self.assertIn(x,HTML)
  self.assertIn("deadline-ops-v14",(pathlib.Path(__file__).parent.parent/"sw.js").read_text())

 def test_mockup_background_and_font_scale(self):
  for x in ["Mockup background and font","background:radial-gradient(720px 340px at 31% 7%","rgba(145,6,28,.72)","linear-gradient(180deg,#00030f","body{font-size:14px",".hero h1{font-size:clamp(38px,3.4vw,46px);font-weight:680",".sidebar a{display:flex;width:100%;font-size:14px;font-weight:450"]:
   self.assertIn(x,HTML)

class CleanDashboardUi(unittest.TestCase):
 def test_mockup_layout_without_copied_brand(self):
  for x in ["New Deadline","My Deadlines","Deadlines","Total Deadlines","Due Soon","Overdue","Completed","Quick Actions","Nothing upcoming","Pro tip","data-tab=\"upcoming\"","function setTab","function syncSearch","emptyArt","topsearch"]:
   self.assertIn(x,HTML)
  for bad in ["Duewise","Free Plan","Upgrade to Pro","Alex Morgan","Assign to team","Delegate tasks"]:
   self.assertNotIn(bad,HTML)
  self.assertIn("onclick=\"navigate('parser')\"><span class=\"qa-ic qa-purple\">",HTML)
  self.assertIn("<b>Parse announcement</b><small>Extract a strict deadline</small>",HTML)

 def test_minimal_icon_thin_wordmark(self):
  root=pathlib.Path(__file__).parent.parent
  self.assertTrue((root/"logo.webp").exists());self.assertTrue((root/"favicon.png").exists())
  # Stdlib-only alpha proof (CI has no Pillow): PNG corner pixel alpha via
  # zlib (first pixel of row 0 is filter-independent), WebP VP8X alpha flag
  # + ALPH chunk presence.
  import struct,zlib
  png=(root/"favicon.png").read_bytes()
  self.assertEqual(png[:8],b"\x89PNG\r\n\x1a\n")
  ihdr=struct.unpack(">IIBBBBB",png[16:29]);self.assertEqual(ihdr[2:4],(8,6))  # 8-bit RGBA
  idat=b"";pos=8
  while pos<len(png):
   ln=struct.unpack(">I",png[pos:pos+4])[0];typ=png[pos+4:pos+8]
   if typ==b"IDAT":idat+=png[pos+8:pos+8+ln]
   pos+=12+ln
  raw=zlib.decompress(idat);self.assertEqual(raw[4],0)  # corner alpha fully transparent
  webp=(root/"logo.webp").read_bytes()
  self.assertEqual(webp[:4],b"RIFF");self.assertEqual(webp[8:12],b"WEBP")
  self.assertEqual(webp[12:16],b"VP8X");self.assertTrue(webp[20]&0x10)  # alpha flag
  self.assertIn(b"ALPH",webp)
  for x in ["Thin wordmark",".sidebar .brand{font-weight:300",".brandtext{font-weight:300}","body,button,input,select,textarea{font-weight:350}","Deadline Ops minimal icon logo","Transparent logo + gradient thin wordmark","background-clip:text","linear-gradient(92deg,#7dd3fc"]:
   self.assertIn(x,HTML)
  self.assertIn("<small>ALWAYS ON TIME</small>",HTML);self.assertNotIn("DEADLINE "+"OS",HTML)
  self.assertIn("deadline-ops-v14",(root/"sw.js").read_text())

class SeparateSidebarPages(unittest.TestCase):
 def test_every_sidebar_menu_is_its_own_page(self):
  pages=["dashboard","deadlines","focus","projects","audit","ai","calendar","reminders","parser","track-tools","templates","timeline","table"]
  for page in pages:
   self.assertIn(f'href="#/{page}" data-page="{page}"',HTML)
   self.assertIn(f'class="app-page" data-page="{page}"',HTML)
  self.assertEqual(HTML.count('class="app-page"'),len(pages))
  self.assertIn('.app-page[hidden]{display:none!important}',HTML)
 def test_router_shows_one_page_and_moves_shared_panels(self):
  for x in ["const PAGES={","function routeFromHash()","function moveSharedPanels(page)","function showPage(page)","function navigate(page)",
            "el.hidden=el.dataset.page!==page","aria-current","document.body.dataset.page=page",
            "data-slot=\"deadlines\"","data-slot=\"project-form\""]:
   self.assertIn(x,HTML)
 def test_legacy_hashes_and_actions_route_to_pages(self):
  for x in ["'#focusPanel':'focus'","'#auditPanel':'audit'","'#assistant':'ai'","'#trackTools':'track-tools'",
            "navigate('projects')","navigate('deadlines')","navigate('track-tools')","navigate('audit')"]:
   self.assertIn(x,HTML)
  self.assertNotIn("scrollIntoView({behavior:'smooth'});$('form').name.focus()",HTML)

if __name__=="__main__":unittest.main()
