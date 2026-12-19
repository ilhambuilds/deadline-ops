import json, unittest
from datetime import datetime, timezone, timedelta
import app_core as c

NOW=datetime(2026,12,19,12,0,tzinfo=timezone.utc)
def proj(name,hours,status="building",**kw):
    p={"id":name,"name":name,"kind":"hackathon","status":status,"priority":"high",
       "deadline_utc":(NOW+timedelta(hours=hours)).isoformat(),"url":"https://example.com",
       "prize":"","notes":"next action","tags":["x"]}
    p.update(kw); return p

class ParserDeep(unittest.TestCase):
    def test_iana_eod_extract(self):
        r=c.parse_announcement("Hackathon X prize $5000 deadline end of day 22 Dec 2026 Asia/Jakarta https://example.com")
        self.assertEqual(r["zones"]["WIB"],"2026-12-22 23:59 WIB")
        self.assertEqual(r["suggested_name"],"Hackathon X")
        self.assertEqual(r["suggested_prize"],"$5000")
        self.assertEqual(r["suggested_url"],"https://example.com")
    def test_utc_offset_named(self):
        r=c.parse_announcement("Deadline 22 Dec 2026 01:00 UTC+7")
        self.assertEqual(r["deadline_utc"],"2026-12-21T18:00:00+00:00")
    def test_business_days(self):
        ref=datetime(2026,12,18,8,0,tzinfo=timezone.utc)  # Friday
        r=c.parse_announcement("in 3 business days",reference=ref)
        self.assertEqual(r["deadline_utc"],"2026-12-23T08:00:00+00:00")
    def test_business_days_id(self):
        ref=datetime(2026,12,18,8,0,tzinfo=timezone.utc)
        r=c.parse_announcement("3 hari kerja lagi",reference=ref)
        self.assertEqual(r["deadline_utc"],"2026-12-23T08:00:00+00:00")
    def test_refusal_certificate_repairs(self):
        r=c.precision_refusal("deadline 22/12/2026 01:00")
        self.assertEqual(r["verdict"],"refused"); self.assertTrue(r["repairs"])
        self.assertIn("Ditolak",r["summary_id"])
    def test_hostile_parser(self):
        for bad in ["", "x"*20001, "deadline 31 Feb 2026 10:00 WIB",
                    "deadline 22 Dec 2026 25:00 WIB", "deadline 22 Dec 2026 01:00 CST",
                    "deadline 22 Dec 2026 01:00 WIB and 23 Dec 2026 01:00 WIB"]:
            with self.assertRaises(ValueError): c.parse_announcement(bad)
    def test_past_warning(self):
        r=c.parse_announcement("Deadline 1 Jan 2020 00:00 UTC")
        self.assertTrue(r["warnings"])

class CalendarReminderDeep(unittest.TestCase):
    def test_month_summary_conflict_day(self):
        items=[proj("A",30),proj("B",36)]
        # move both into Dec 2026 WIB same-ish window from NOW
        r=c.calendar_month(items,2026,12,"WIB")
        self.assertEqual(r["count"],2); self.assertIn("summary",r)
        self.assertGreaterEqual(r["summary"]["busiest_count"],1)
    def test_week_view(self):
        r=c.calendar_week([proj("A",5)],NOW,"WIB")
        self.assertEqual(len(r["days"]),7); self.assertEqual(r["count"],1)
    def test_week_naive_anchor_refused(self):
        with self.assertRaises(ValueError): c.calendar_week([],datetime(2026,12,19))
    def test_reminder_offsets_escalation(self):
        r=c.reminders([proj("A",20)],now=NOW,offsets=["30m","24h"])
        self.assertTrue(any(x["escalation"]=="urgent" for x in r))
        self.assertTrue(all("action" in x for x in r))
    def test_reminder_unknown_offset_refused(self):
        with self.assertRaises(ValueError): c.reminders([],now=NOW,offsets=["bogus"])
        with self.assertRaises(ValueError): c.reminders([],now=NOW,offsets="7d")
    def test_ics_iana_import(self):
        ics="BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nSUMMARY:X\r\nDTSTART;TZID=Asia/Jakarta:20261222T010000\r\nEND:VEVENT\r\nEND:VCALENDAR"
        out=c.from_ics(ics); self.assertEqual(out[0]["deadline_utc"],"2026-12-21T18:00:00+00:00")

class AssistantAuditDeep(unittest.TestCase):
    def test_assistant_plan_id(self):
        r=c.assistant_answer([proj("A",5),proj("B",10)],"rencana hari ini",now=NOW)
        self.assertEqual(r["intent"],"plan"); self.assertIn("A",r["answer"])
    def test_assistant_calendar_audit_parser(self):
        for q,intent in [("calendar this week","calendar"),("audit status","audit"),
                         ("parser help","parser"),("summary","summary")]:
            self.assertEqual(c.assistant_answer([proj("A",5)],q,now=NOW)["intent"],intent)
    def test_assistant_hostile_long(self):
        with self.assertRaises(ValueError): c.assistant_answer([],"x"*501,now=NOW)
    def test_audit_report_tamper_detail(self):
        rows=[]; prev="GENESIS"
        for i,action in enumerate(["create","update"]):
            e={"ts":NOW.isoformat(),"action":action,"project_id":"a","detail":{"name":"A"}}
            h=c.audit_hash(prev,e)
            rows.append({"id":i+1,**e,"detail":json.dumps(e["detail"]),"prev":prev,"hash":h}); prev=h
        self.assertTrue(c.audit_report(rows)["chain_valid"])
        rows[1]["detail"]=json.dumps({"name":"EVIL"})
        r=c.audit_report(rows)
        self.assertFalse(r["chain_valid"]); self.assertEqual(r["broken_at"]["index"],1)
        self.assertEqual(c.audit_report(rows,action="create")["filtered_count"],1)

class TrackDeep(unittest.TestCase):
    def test_sprint_analysis(self):
        r=c.sprint_line_count("def a():\n    pass  # TODO\ndef a():\n    pass\n")
        self.assertEqual(r["language_guess"],"python"); self.assertEqual(r["todo_markers"],1)
        self.assertGreaterEqual(r["duplicate_lines"],1); self.assertTrue(r["suggestions"])
    def test_freestyle_scores_plan(self):
        r=c.freestyle_prompt("ilham",3)
        self.assertIn("scores",r["variants"][0]); self.assertEqual(len(r["variants"][0]["build_plan"]),4)
    def test_endurance_weighted_risks(self):
        r=c.endurance_readiness([proj("A",-1),proj("B",10)],now=NOW)
        self.assertIn("weighted_score",r); self.assertTrue(r["risks"]); self.assertTrue(r["next_7_days"])
    def test_ui_deep_guards(self):
        html=open("index.html",encoding="utf-8").read()  # noqa
        for needle in ["Plan today","Rencana hari ini","Snooze 1h","Export audit JSON",
                       "calZone","suggested_name","askChip","renderAudit","14d"]:
            self.assertIn(needle,html)
if __name__=="__main__": unittest.main()
