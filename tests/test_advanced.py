import json, os, pathlib, subprocess, sys, threading, unittest, urllib.request
from datetime import datetime, timezone, timedelta
ROOT=pathlib.Path(__file__).parent.parent
sys.path.insert(0,str(ROOT))
from app_core import parse_announcement, calendar_month, reminders, to_ics, palette_search

NOW=datetime(2026,12,19,12,0,tzinfo=timezone.utc)
def proj(name,hours,status="building"):
    return {"id":name,"name":name,"kind":"hackathon","status":status,"priority":"high",
            "deadline_utc":(NOW+timedelta(hours=hours)).isoformat(),"url":"https://example.com",
            "prize":"","notes":"n","tags":["t"]}

class AnnouncementParser(unittest.TestCase):
    def test_english_utc_to_wib_next_day(self):
        r=parse_announcement("Submissions close 21 Dec 2026 18:00 UTC. Good luck!")
        self.assertEqual(r["zones"]["WIB"],"2026-12-22 01:00 WIB")
        self.assertEqual(r["deadline_utc"],"2026-12-21T18:00:00+00:00")
    def test_indonesian_weekday_verified(self):
        r=parse_announcement("Deadline Selasa 22 Desember 2026 pukul 01.00 WIB ya")
        self.assertEqual(r["zones"]["UTC"],"2026-12-21 18:00 UTC")
    def test_month_first_pm(self):
        r=parse_announcement("Game jam ends December 22, 2026 at 1:00 AM WIB")
        self.assertEqual(r["suggested_kind"],"game-jam")
        self.assertEqual(r["zones"]["UTC"],"2026-12-21 18:00 UTC")
    def test_iso_offset(self):
        r=parse_announcement("closes 2026-12-21T18:00:00+00:00 sharp")
        self.assertEqual(r["zones"]["WIT"],"2026-12-22 03:00 WIT")
    def test_refuses_no_timezone(self):
        with self.assertRaisesRegex(ValueError,"no timezone"):
            parse_announcement("deadline 22 Desember 2026 pukul 01.00")
    def test_refuses_ambiguous_slash(self):
        with self.assertRaisesRegex(ValueError,"ambiguous numeric"):
            parse_announcement("deadline 22/12/2026 01:00 WIB")
    def test_refuses_weekday_mismatch(self):
        with self.assertRaisesRegex(ValueError,"weekday mismatch"):
            parse_announcement("Deadline Senin 22 Desember 2026 pukul 01.00 WIB")
    def test_refuses_multiple_deadlines(self):
        with self.assertRaisesRegex(ValueError,"multiple"):
            parse_announcement("opens 20 Dec 2026 18:00 UTC closes 21 Dec 2026 18:00 UTC")
    def test_refuses_ambiguous_zone_and_impossible(self):
        with self.assertRaisesRegex(ValueError,"ambiguous timezone"):
            parse_announcement("closes 21 Dec 2026 18:00 CST")
        with self.assertRaisesRegex(ValueError,"impossible"):
            parse_announcement("closes 31 Feb 2026 18:00 UTC")
    def test_relative_needs_reference(self):
        with self.assertRaisesRegex(ValueError,"reference"):
            parse_announcement("submit in 3 days")
        r=parse_announcement("submit in 3 days",reference=NOW)
        self.assertEqual(r["deadline_utc"],(NOW+timedelta(days=3)).isoformat())

class CalendarReminders(unittest.TestCase):
    def test_calendar_groups_by_wib_day(self):
        # 2026-12-21 18:00 UTC is 2026-12-22 in WIB
        p=proj("x",0); p["deadline_utc"]="2026-12-21T18:00:00+00:00"
        cal=calendar_month([p],2026,12,"WIB")
        self.assertEqual(cal["count"],1); self.assertIn("22",cal["by_day"])
        self.assertEqual(cal["by_day"]["22"][0]["local_time"],"01:00 WIB")
    def test_calendar_rejects_bad_month(self):
        with self.assertRaises(ValueError): calendar_month([],2026,13)
    def test_reminders_due_and_upcoming(self):
        items=[proj("soon",12),proj("later",24*10),proj("done",12,"won")]
        r=reminders(items,now=NOW)
        due=[x for x in r if x["state"]=="due"]
        self.assertTrue(any(x["name"]=="soon" and x["offset"]=="24h" for x in due))
        self.assertFalse(any(x["name"]=="done" for x in r))
        self.assertTrue(any(x["name"]=="later" and x["state"]=="upcoming" for x in r))
    def test_reminders_offset_filter(self):
        r=reminders([proj("soon",12)],now=NOW,offsets=["1h"])
        self.assertEqual({x["offset"] for x in r},{"1h"})
    def test_ics_valarms(self):
        ics=to_ics([proj("x",30)],now=NOW)
        self.assertEqual(ics.count("BEGIN:VALARM"),4)
        for trig in ("TRIGGER:-P7D","TRIGGER:-P2D","TRIGGER:-P1D","TRIGGER:-PT1H"):
            self.assertIn(trig,ics)
    def test_palette_advanced_actions(self):
        ids={a["id"] for a in palette_search([],"")["actions"]}
        self.assertTrue({"parse","view:calendar","reminders","selfcheck"}<=ids)

class SelfcheckSoak(unittest.TestCase):
    def test_selfcheck_cli_temp_db(self):
        env={**os.environ,"DEADLINE_OPS_DB":"/tmp/deadline-ops-selfcheck-test.db"}
        out=subprocess.run([sys.executable,"server.py","--selfcheck"],cwd=ROOT,env=env,
                           capture_output=True,text=True,timeout=30)
        self.assertEqual(out.returncode,0,out.stderr)
        self.assertTrue(json.loads(out.stdout)["ok"])
    def test_soak_quick_crash_recovery(self):
        out=subprocess.run([sys.executable,"scripts/soak.py","--quick","--cycles","2","--port","18779"],cwd=ROOT,
                           capture_output=True,text=True,timeout=60)
        self.assertEqual(out.returncode,0,out.stdout+out.stderr)
        r=json.loads(out.stdout)
        self.assertTrue(r["ok"]); self.assertGreater(r["created"],0)
        self.assertEqual(r["cycles"],2); self.assertEqual(r["kills"],2)
        # >= : a create can commit server-side while its response is lost
        # to the SIGKILL, so survivors may exceed client-counted successes.
        self.assertGreaterEqual(r["projects_after_restart"],r["created"])
        self.assertEqual(r["sqlite_integrity"],"ok"); self.assertTrue(r["audit_chain_valid"])

class AdvancedUi(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.html=(ROOT/"index.html").read_text()
    def test_panels_present(self):
        for x in ("parserPanel","reminderPanel","systemPanel","calendarView","annText",
                  "parseAnnouncementJS","renderCalendar","renderReminders","runSelfcheck"):
            self.assertIn(x,self.html)
    def test_js_ics_alarms_and_sw_v12(self):
        self.assertIn("BEGIN:VALARM",self.html)
        self.assertIn("deadline-ops-v13",(ROOT/"sw.js").read_text())
if __name__=="__main__": unittest.main()

class IcsImport(unittest.TestCase):
    def test_import_utc_and_wib(self):
        from app_core import from_ics
        text=("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nSUMMARY:Alpha\\, final\r\n"
              "DTSTART:20261221T180000Z\r\nEND:VEVENT\r\nBEGIN:VEVENT\r\nSUMMARY:Beta\r\n"
              "DTSTART;TZID=WIB:20261222T010000\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
        items=from_ics(text)
        self.assertEqual(len(items),2)
        self.assertEqual(items[0]["deadline_utc"],"2026-12-21T18:00:00+00:00")
        self.assertEqual(items[1]["deadline_utc"],"2026-12-21T18:00:00+00:00")
    def test_import_refuses_no_zone(self):
        from app_core import from_ics
        with self.assertRaisesRegex(ValueError,"refusing to guess"):
            from_ics("BEGIN:VEVENT\nSUMMARY:X\nDTSTART:20261222T010000\nEND:VEVENT")
