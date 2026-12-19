"""Core logic: validation, zones, countdown, filtering, CSV, audit hash chain."""
import csv, hashlib, io, json, re
from datetime import datetime, timezone, timedelta

ZONES={"UTC":0,"WIB":7,"WITA":8,"WIT":9}
STATUSES={"idea","registered","building","submitted","judging","won","lost","archived"}
KINDS={"hackathon","bounty","airdrop","game-jam","grant","other"}
PRIORITIES={"low","normal","high","critical"}
MIN_YEAR,MAX_YEAR=2000,2100

def _in_range(dt_utc):
    if not MIN_YEAR<=dt_utc.year<=MAX_YEAR:
        raise ValueError(f"deadline year must be {MIN_YEAR}-{MAX_YEAR}")
    return dt_utc

def parse_deadline(s):
    if not isinstance(s,str) or not s.strip(): raise ValueError("deadline required")
    s=s.strip()
    m=re.match(r"^(.+?)\s+(UTC|WIB|WITA|WIT)$",s,re.I)
    try:
        if m:
            base,zone=m.group(1),m.group(2).upper()
            dt=datetime.fromisoformat(base.replace(" ","T"))
            if dt.tzinfo: raise ValueError("zone given twice")
            return _in_range(dt.replace(tzinfo=timezone(timedelta(hours=ZONES[zone]))).astimezone(timezone.utc))
        dt=datetime.fromisoformat(s.replace("Z","+00:00"))
    except ValueError as e:
        if "deadline year" in str(e) or "zone given twice" in str(e): raise
        raise ValueError("invalid deadline") from None
    if dt.tzinfo is None: raise ValueError("deadline must include timezone (UTC/WIB/WITA/WIT or offset)")
    return _in_range(dt.astimezone(timezone.utc))

def fmt_zones(dt_utc):
    return {z:(dt_utc+timedelta(hours=o)).strftime("%Y-%m-%d %H:%M")+f" {z}" for z,o in ZONES.items()}

def countdown(deadline, now=None):
    now=now or datetime.now(timezone.utc)
    sec=int((deadline-now).total_seconds())
    sign="-" if sec<0 else ""
    a=abs(sec); d,a=divmod(a,86400); h,a=divmod(a,3600); mi,s=divmod(a,60)
    label=f"{sign}{d}d {h:02d}:{mi:02d}:{s:02d}"
    urgency="overdue" if sec<0 else "critical" if sec<86400 else "soon" if sec<3*86400 else "ok"
    return {"seconds":sec,"label":label,"urgency":urgency}

def validate_project(p, partial=False):
    if not isinstance(p,dict): raise ValueError("project must be object")
    out={}
    def req(k):
        if k not in p and not partial: raise ValueError(f"{k} required")
        return p.get(k)
    name=req("name")
    if name is not None:
        name=str(name).strip()
        if not 1<=len(name)<=120: raise ValueError("name 1-120 chars")
        out["name"]=name
    kind=p.get("kind") or ("hackathon" if not partial else None)
    if kind is not None:
        if kind not in KINDS: raise ValueError(f"kind must be one of {sorted(KINDS)}")
        out["kind"]=kind
    status=p.get("status") or ("idea" if not partial else None)
    if status is not None:
        if status not in STATUSES: raise ValueError(f"status must be one of {sorted(STATUSES)}")
        out["status"]=status
    pr=p.get("priority") or ("normal" if not partial else None)
    if pr is not None:
        if pr not in PRIORITIES: raise ValueError(f"priority must be one of {sorted(PRIORITIES)}")
        out["priority"]=pr
    dl=req("deadline")
    if dl is not None: out["deadline_utc"]=parse_deadline(dl).isoformat()
    for k in ("url","prize","notes","owner"):
        if k in p:
            v=str(p[k])[:2000]
            if k=="url" and v and not v.lower().startswith(("https://","http://")): raise ValueError("url must start http:// or https://")
            out[k]=v
        elif not partial: out[k]=""
    if "tags" in p:
        t=p["tags"]
        if isinstance(t,str): t=[x.strip() for x in t.split(",") if x.strip()]
        if not isinstance(t,list) or len(t)>20: raise ValueError("tags list max 20")
        out["tags"]=[str(x)[:40] for x in t]
    elif not partial: out["tags"]=[]
    return out

OPEN_STATUSES={"idea","registered","building","submitted","judging"}
def health_score(p, now=None):
    """Transparent 0-100 score: time pressure + readiness gaps. Not a prediction."""
    now=now or datetime.now(timezone.utc)
    if p.get("status")=="won": return 100
    if p.get("status") in ("lost","archived"): return 50
    dl=datetime.fromisoformat(p["deadline_utc"]); hrs=(dl-now).total_seconds()/3600
    score=100
    if hrs<0: score-=45
    elif hrs<24: score-=25
    elif hrs<72: score-=10
    if p.get("priority")=="critical" and p.get("status")!="submitted": score-=10
    if p.get("status")=="idea": score-=10
    if not p.get("url"): score-=5
    if not p.get("notes"): score-=5
    if not p.get("tags"): score-=5
    return max(0,min(100,score))

def conflicts(items, window_hours=48, now=None):
    """Pairs of open projects whose deadlines land within window_hours."""
    now=now or datetime.now(timezone.utc)
    open_items=sorted([p for p in items if p.get("status") in OPEN_STATUSES],
                      key=lambda x:x["deadline_utc"])
    out=[]
    for i,a in enumerate(open_items):
        da=datetime.fromisoformat(a["deadline_utc"])
        for b in open_items[i+1:]:
            db=datetime.fromisoformat(b["deadline_utc"])
            gap=(db-da).total_seconds()/3600
            if gap>window_hours: break
            if db>=now:
                focus=a if da<db or health_score(a,now)<=health_score(b,now) else b
                out.append({"a":a["name"],"b":b["name"],"hours_apart":round(gap,1),
                            "a_deadline":a["deadline_utc"],"b_deadline":b["deadline_utc"],
                            "focus":focus["name"],
                            "focus_reason":"earlier deadline; lower health breaks ties"})
    return out

def _ics_escape(v):
    return str(v or "").replace("\\","\\\\").replace(";","\\;").replace(",","\\,").replace("\r\n","\\n").replace("\n","\\n")

def to_ics(items, now=None):
    now=now or datetime.now(timezone.utc)
    stamp=now.strftime("%Y%m%dT%H%M%SZ")
    lines=["BEGIN:VCALENDAR","VERSION:2.0","PRODID:-//Deadline Ops//Endurance//EN","CALSCALE:GREGORIAN"]
    for p in sorted(items,key=lambda x:x["deadline_utc"]):
        dl=datetime.fromisoformat(p["deadline_utc"])
        lines+=["BEGIN:VEVENT",f"UID:{_ics_escape(p.get('id') or p['name'])}@deadline-ops",
                f"DTSTAMP:{stamp}",f"DTSTART:{dl.strftime('%Y%m%dT%H%M%SZ')}",
                f"SUMMARY:{_ics_escape(p['name'])}",
                "DESCRIPTION:"+_ics_escape(f"{p.get('kind','')} · {p.get('status','')} · {p.get('prize','')} · {p.get('notes','')}")]
        if str(p.get("url","")).lower().startswith(("https://","http://")):
            lines.append(f"URL:{p['url']}")
        for label,hours in REMINDER_OFFSETS:
            lines+=["BEGIN:VALARM","ACTION:DISPLAY",f"TRIGGER:{_ics_alarm_trigger(hours)}",
                    "DESCRIPTION:"+_ics_escape(f"Deadline in {label}: {p['name']}"),"END:VALARM"]
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines)+"\r\n"

def enrich(p, now=None):
    q=dict(p); dl=datetime.fromisoformat(q["deadline_utc"])
    if dl.tzinfo is None: raise ValueError("stored deadline must include timezone")
    _in_range(dl.astimezone(timezone.utc))
    q["zones"]=fmt_zones(dl); q["countdown"]=countdown(dl,now); q["health"]=health_score(q,now); return q

def valid_stored_project(p):
    """True only if a stored row is safe to enrich/render/export."""
    try:
        if not isinstance(p,dict): return False
        if not str(p.get("id","")).strip() or not str(p.get("name","")).strip(): return False
        if p.get("kind") not in KINDS or p.get("status") not in STATUSES: return False
        if p.get("priority") not in PRIORITIES: return False
        if not isinstance(p.get("tags",[]),list): return False
        if any(not isinstance(p.get(k,""),str) for k in ("url","prize","notes","owner")): return False
        enrich(p); return True
    except Exception:
        return False

def partition_stored(items):
    """Split stored rows into (valid, corrupt_count); one bad row never kills the list."""
    valid=[p for p in items if valid_stored_project(p)]
    return valid,len(items)-len(valid)

def filter_projects(items,q="",status="",kind="",tag="",urgency="",now=None):
    out=[]
    for p in items:
        e=enrich(p,now)
        if status and e["status"]!=status: continue
        if kind and e["kind"]!=kind: continue
        if tag and tag not in e.get("tags",[]): continue
        if urgency and e["countdown"]["urgency"]!=urgency: continue
        if q and q.lower() not in json.dumps(e).lower(): continue
        out.append(e)
    return sorted(out,key=lambda x:x["deadline_utc"])

def _csv_safe(v):
    v=str(v or "")
    return "'"+v if v and v[:1] in "=+-@\t\r" else v

def to_csv(items):
    buf=io.StringIO(); w=csv.writer(buf)
    w.writerow(["name","kind","status","priority","deadline","url","prize","tags","notes"])
    for p in items: w.writerow([_csv_safe(x) for x in [p["name"],p["kind"],p["status"],p["priority"],p["deadline_utc"],p.get("url",""),p.get("prize",""),",".join(p.get("tags",[])),p.get("notes","")]])
    return buf.getvalue()

def from_csv(text):
    if len(text)>1_000_000: raise ValueError("import too large")
    rows=list(csv.DictReader(io.StringIO(text)))
    if len(rows)>1000: raise ValueError("max 1000 rows")
    return [validate_project({**r,"tags":r.get("tags","")}) for r in rows]

def audit_hash(prev,entry):
    return hashlib.sha256((prev+json.dumps(entry,sort_keys=True)).encode()).hexdigest()

# --- Templates (Grok-suggested, re-implemented on stdlib core) ---
TEMPLATES={
 "hackathon-72h":{"label":"Hackathon 72h","kind":"hackathon","status":"building","priority":"high",
  "offset_hours":72,"tags":["hackathon","72h","submit-early"],
  "notes":"72h sprint: hour 0-2 scope + repo, day 1 core loop, day 2 polish + demo video, final 6h submit buffer. Submit early, never at the buzzer."},
 "bounty":{"label":"Bounty","kind":"bounty","status":"registered","priority":"normal",
  "offset_hours":168,"tags":["bounty","proof","scope-check"],
  "notes":"Read scope twice, test only in-scope targets, save proof (screenshots, request/response), write the report before the deadline rush."},
 "game-jam":{"label":"Game Jam","kind":"game-jam","status":"building","priority":"high",
  "offset_hours":48,"tags":["game-jam","playable-first","theme"],
  "notes":"Playable loop first, theme twist second, juice last. Export a web build early and playtest on a real phone before final upload."},
}

def apply_template(key, now=None, name=""):
    """Build a validate-ready project dict from a template; deadline = now + offset (UTC, explicit)."""
    if key not in TEMPLATES: raise ValueError(f"template must be one of {sorted(TEMPLATES)}")
    t=TEMPLATES[key]; now=now or datetime.now(timezone.utc)
    dl=(now+timedelta(hours=t["offset_hours"])).astimezone(timezone.utc)
    return {"name":(name or t["label"]+" — new entry")[:120],"kind":t["kind"],"status":t["status"],
            "priority":t["priority"],"deadline":dl.isoformat(),"url":"","prize":"",
            "tags":list(t["tags"]),"notes":t["notes"],"template":key}

PRIORITY_WEIGHT={"critical":0,"high":1,"normal":2,"low":3}
def focus_strip(items, now=None, window_hours=48):
    """Open projects overdue or due within window_hours, most urgent first.

    Sort: overdue before upcoming, then hours-to-deadline ascending, then
    priority weight, then lowest health. Each entry is enriched + bucket/hours.
    """
    now=now or datetime.now(timezone.utc); out=[]
    for p in items:
        if p.get("status") not in OPEN_STATUSES: continue
        dl=datetime.fromisoformat(p["deadline_utc"]); hrs=(dl-now).total_seconds()/3600
        if hrs>window_hours: continue
        e=enrich(p,now); e["hours_left"]=round(hrs,1)
        e["bucket"]="overdue" if hrs<0 else "due-24h" if hrs<24 else "due-48h"
        out.append(e)
    return sorted(out,key=lambda e:(0 if e["hours_left"]<0 else 1, e["hours_left"],
                                    PRIORITY_WEIGHT.get(e.get("priority"),2), e["health"]))

PALETTE_ACTIONS=[
 {"id":"add","label":"Add project","hint":"new deadline entry","keywords":"add new create project tambah"},
 {"id":"seed","label":"Load sample demo (optional)","hint":"four neutral sample projects","keywords":"seed demo sample contoh optional"},
 {"id":"template:hackathon-72h","label":"Template: Hackathon 72h","hint":"deadline = now + 72h","keywords":"template hackathon 72 sprint"},
 {"id":"template:bounty","label":"Template: Bounty","hint":"deadline = now + 7d","keywords":"template bounty bug hunt"},
 {"id":"template:game-jam","label":"Template: Game Jam","hint":"deadline = now + 48h","keywords":"template game jam"},
 {"id":"view:cards","label":"View: Cards","hint":"card grid","keywords":"view cards kartu"},
 {"id":"view:table","label":"View: Table","hint":"dense table","keywords":"view table tabel"},
 {"id":"view:timeline","label":"View: Timeline","hint":"chronological","keywords":"view timeline linimasa"},
 {"id":"focus","label":"Go to Focus / Today","hint":"due under 48h","keywords":"focus today urgent fokus hari ini"},
 {"id":"export:json","label":"Export JSON","hint":"download","keywords":"export json download unduh"},
 {"id":"export:csv","label":"Export CSV","hint":"download","keywords":"export csv spreadsheet"},
 {"id":"export:ics","label":"Export ICS calendar","hint":"download","keywords":"export ics calendar kalender"},
 {"id":"notify","label":"Enable notifications","hint":"critical under 24h","keywords":"notification notify bell notifikasi"},
 {"id":"assistant","label":"Ask AI assistant","hint":"local rule-based","keywords":"ai assistant ask tanya"},
 {"id":"audit","label":"Go to audit log","hint":"hash chain","keywords":"audit log chain riwayat"},
 {"id":"parse","label":"Parse announcement","hint":"paste event text, strict zone","keywords":"parse announcement pengumuman paste extract"},
 {"id":"view:calendar","label":"View: Calendar","hint":"month grid WIB","keywords":"view calendar kalender month bulan"},
 {"id":"reminders","label":"Reminder center","hint":"7d 48h 24h 1h","keywords":"reminder pengingat bell notify"},
 {"id":"selfcheck","label":"System self-check","hint":"audit + integrity","keywords":"selfcheck health system soak integrity"}, {"id":"tools","label":"Track tools","hint":"precision sprint freestyle endurance","keywords":"track tools precision sprint freestyle endurance lane alat"},
 {"id":"tool:precision","label":"Precision certificate","hint":"strict deadline proof","keywords":"precision certificate proof exact sertifikat"},
 {"id":"tool:sprint","label":"Sprint line counter","hint":"300-line cap check","keywords":"sprint lines count cap baris"},
 {"id":"tool:freestyle","label":"Freestyle prompt","hint":"deterministic idea seed","keywords":"freestyle idea prompt seed ide"},
 {"id":"tool:endurance","label":"Endurance readiness","hint":"system holding together","keywords":"endurance readiness system scope"},
]

def palette_search(items, query=""):
    """Command-palette results: matching actions first, then matching projects."""
    q=(query or "").strip().lower(); tokens=q.split()
    def hit(text): return all(t in text.lower() for t in tokens)
    actions=[dict(a) for a in PALETTE_ACTIONS if not q or hit(a["label"]+" "+a["hint"]+" "+a["keywords"])]
    projects=[]
    for p in sorted(items,key=lambda x:x["deadline_utc"]):
        hay=" ".join([p.get("name",""),p.get("kind",""),p.get("status",""),p.get("priority",""),
                      " ".join(p.get("tags",[])),p.get("notes","")])
        if not q or hit(hay):
            e=enrich(p); projects.append({"id":"project:"+str(p.get("id","")),"label":p["name"],
                "hint":f"{p.get('status','')} · {e['countdown']['label']} · health {e['health']}",
                "project_id":p.get("id","")})
    return {"actions":actions,"projects":projects}


def sample_seed(now=None):
    """Neutral, optional demo data. The dashboard itself starts empty.

    Deadlines are relative to load time so the sample stays alive whenever a
    judge clicks it, instead of expiring on a fixed calendar date.
    """
    now = now or datetime.now(timezone.utc)
    def at(hours):
        return (now + timedelta(hours=hours)).astimezone(timezone.utc).isoformat()
    return [
        {"name":"Sample hackathon sprint","kind":"hackathon","status":"building","priority":"critical",
         "deadline":at(30),"url":"","prize":"sample prize","tags":["sample","hackathon","submit-early"],
         "notes":"Sample only: finish the core loop today, record the demo tomorrow, and submit with a buffer instead of at the buzzer."},
        {"name":"Sample game jam entry","kind":"game-jam","status":"building","priority":"high",
         "deadline":at(54),"url":"","prize":"","tags":["sample","game-jam","playable-first"],
         "notes":"Sample only: keep the playable loop first, then theme polish, then export a web build and playtest it on a phone."},
        {"name":"Sample bug bounty report","kind":"bounty","status":"registered","priority":"normal",
         "deadline":at(24*7),"url":"","prize":"","tags":["sample","bounty","proof"],
         "notes":"Sample only: read the scope twice, test only in-scope targets, save proof, and write the report before the rush."},
        {"name":"Sample submitted showcase","kind":"hackathon","status":"submitted","priority":"normal",
         "deadline":at(24*14),"url":"","prize":"","tags":["sample","submitted","demo"],
         "notes":"Sample only: submission is already in; keep the public links current and watch for the results announcement."},
    ]

# Backwards-compatible name for tests/imports. This is optional demo data only;
# a fresh dashboard (static or server) starts with zero projects.
SEED = sample_seed()

# --- Announcement parser: paste event text, get a strict deadline or a refusal ---
MONTHS={**{m:i+1 for i,m in enumerate(["january","february","march","april","may","june","july","august","september","october","november","december"])},
        **{m:i+1 for i,m in enumerate(["januari","februari","maret","april","mei","juni","juli","agustus","september","oktober","november","desember"])},
        **{m:i+1 for i,m in enumerate(["jan","feb","mar","apr","may","jun","jul","aug","sep","oct","nov","dec"])},
        "sept":9,"des":12,"agu":8,"okt":10}
WEEKDAYS={"monday":0,"tuesday":1,"wednesday":2,"thursday":3,"friday":4,"saturday":5,"sunday":6,
          "senin":0,"selasa":1,"rabu":2,"kamis":3,"jumat":4,"sabtu":5,"minggu":6}
AMBIGUOUS_ZONES={"CST","IST","BST","EST","PST","CET","GMT+7","LOCAL","LOCAL TIME"}

def _ann_time(h,mi,ampm):
    h,mi=int(h),int(mi)
    if ampm:
        a=ampm.lower().replace(".","")
        if a in ("pm","pagi","siang","sore","malam") and h<12 and a!="pagi": h+=12
        if a in ("am","pagi") and h==12: h=0
    if not (0<=h<=23 and 0<=mi<=59): raise ValueError("invalid time in announcement")
    return h,mi

def parse_announcement(text, reference=None):
    """Extract ONE deadline from announcement text (EN/ID) or refuse with a reason.

    Never guesses: no timezone -> refusal, ambiguous slash date -> refusal,
    weekday that disagrees with the calendar -> refusal, two different
    deadlines -> refusal. Relative phrases need an explicit reference.
    """
    if not isinstance(text,str) or not text.strip(): raise ValueError("announcement text required")
    if len(text)>20000: raise ValueError("announcement too large (max 20000 chars)")
    t=" ".join(text.split()); low=t.lower()
    for z in AMBIGUOUS_ZONES:
        if re.search(r"\b"+re.escape(z.lower())+r"\b",low):
            raise ValueError(f"ambiguous timezone '{z}' in announcement; use UTC/WIB/WITA/WIT or an offset")
    found=[]  # (utc_dt, matched_text, trace)
    def add(dt_utc,matched,trace):
        _in_range(dt_utc)
        if all(abs((dt_utc-f[0]).total_seconds())>0 for f in found): found.append((dt_utc,matched,trace))
    # ISO / offset forms anywhere in text
    for m in re.finditer(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2}|\s+(?:UTC|WIB|WITA|WIT))",t,re.I):
        add(parse_deadline(m.group(0).replace("T"," ")),m.group(0),"ISO datetime with explicit zone")
    # 22 Desember 2026 pukul 01.00 WIB / 21 Dec 2026 18:00 UTC / Dec 21, 2026 at 6:00 PM UTC
    mon="|".join(sorted(MONTHS,key=len,reverse=True))
    pat1=re.compile(r"(?:(\w+)[,]?\s+)?(\d{1,2})\s+("+mon+r")\.?\s+(\d{4})(?:\s*(?:pukul|jam|at|,)?\s*(\d{1,2})[:.](\d{2})\s*(am|pm|pagi|siang|sore|malam)?)?\s*(UTC|WIB|WITA|WIT)\b",re.I)
    pat2=re.compile(r"(?:(\w+)[,]?\s+)?("+mon+r")\.?\s+(\d{1,2}),?\s+(\d{4})(?:\s*(?:at|,)?\s*(\d{1,2})[:.](\d{2})\s*(am|pm)?)?\s*(UTC|WIB|WITA|WIT)\b",re.I)
    for pat,order in ((pat1,"dmy"),(pat2,"mdy")):
        for m in pat.finditer(t):
            wd=m.group(1).lower() if m.group(1) and m.group(1).lower() in WEEKDAYS else None
            if order=="dmy": day,mon_s,year=int(m.group(2)),m.group(3).lower(),int(m.group(4))
            else: mon_s,day,year=m.group(2).lower(),int(m.group(3)),int(m.group(4))
            if m.group(5) is None: raise ValueError("announcement date has no time; refusing to guess end-of-day")
            h,mi=_ann_time(m.group(5),m.group(6),m.group(7)); zone=m.group(8).upper()
            try: local=datetime(year,MONTHS[mon_s],day,h,mi)
            except ValueError: raise ValueError("impossible calendar date in announcement") from None
            if wd is not None and local.weekday()!=WEEKDAYS[wd]:
                raise ValueError(f"weekday mismatch: {local.date()} is not {wd}")
            add(local.replace(tzinfo=timezone(timedelta(hours=ZONES[zone]))).astimezone(timezone.utc),
                m.group(0),f"named date + explicit {zone}"+(" + weekday verified" if wd else ""))
    # relative: in 3 days / 3 hari lagi (needs reference + zone word)
    rel=re.search(r"\b(?:in\s+(\d{1,3})\s+(days?|hours?)|(\d{1,3})\s+(hari|jam)\s+lagi)\b",low)
    if rel and not found:
        if reference is None: raise ValueError("relative deadline needs an explicit reference time")
        n=int(rel.group(1) or rel.group(3)); unit=rel.group(2) or rel.group(4)
        delta=timedelta(days=n) if unit.startswith(("day","hari")) else timedelta(hours=n)
        add((reference+delta).astimezone(timezone.utc),rel.group(0),"relative phrase + explicit reference")
    if not found:
        if re.search(r"\d{1,2}[/-]\d{1,2}[/-]\d{2,4}",t):
            raise ValueError("ambiguous numeric date in announcement (day/month order unknown); refusing to guess")
        if re.search(r"\d{4}-\d{2}-\d{2}|\d{1,2}\s+(?:"+mon+r")|(?:"+mon+r")\.?\s+\d{1,2}",low):
            raise ValueError("announcement date has no timezone; refusing to guess (add UTC/WIB/WITA/WIT)")
        raise ValueError("no deadline found in announcement")
    if len(found)>1:
        raise ValueError("announcement contains multiple different deadlines; pick one explicitly")
    dt,matched,trace=found[0]
    kind="hackathon"
    for k,words in (("game-jam",("game jam","gamejam")),("bounty",("bounty","bug bounty")),
                    ("airdrop",("airdrop",)),("grant",("grant",))):
        if any(w in low for w in words): kind=k; break
    return {"deadline_utc":dt.isoformat(),"deadline_input":dt.strftime("%Y-%m-%d %H:%M UTC"),
            "zones":fmt_zones(dt),"matched":matched,"trace":trace,"suggested_kind":kind,
            "assumptions":["timezone taken only from the announcement text","one deadline per announcement"]}

# --- Calendar + reminders ---
def calendar_month(items, year, month, zone="WIB"):
    """Group open+closed projects by calendar day in one display zone."""
    if zone not in ZONES: raise ValueError(f"zone must be one of {sorted(ZONES)}")
    if not (MIN_YEAR<=year<=MAX_YEAR and 1<=month<=12): raise ValueError("invalid calendar month")
    import calendar as _cal
    first_weekday,days=_cal.monthrange(year,month)  # Monday=0
    by_day={}
    for p in sorted(items,key=lambda x:x["deadline_utc"]):
        local=datetime.fromisoformat(p["deadline_utc"])+timedelta(hours=ZONES[zone])
        if local.year==year and local.month==month:
            e=enrich(p); e["local_time"]=local.strftime("%H:%M")+" "+zone
            by_day.setdefault(local.day,[]).append(e)
    return {"year":year,"month":month,"zone":zone,"days_in_month":days,
            "first_weekday":int(first_weekday),"by_day":{str(k):v for k,v in sorted(by_day.items())},
            "count":sum(len(v) for v in by_day.values())}

REMINDER_OFFSETS=[("7d",168),("48h",48),("24h",24),("1h",1)]
def reminders(items, now=None, offsets=None):
    """Due/upcoming reminder moments for open projects, most urgent first."""
    now=now or datetime.now(timezone.utc)
    chosen=[(l,h) for l,h in REMINDER_OFFSETS if offsets is None or l in offsets]
    out=[]
    for p in items:
        if p.get("status") not in OPEN_STATUSES: continue
        dl=datetime.fromisoformat(p["deadline_utc"])
        for label,hours in chosen:
            at=dl-timedelta(hours=hours)
            state="due" if at<=now<dl else "upcoming" if at>now else "passed"
            if state=="passed": continue
            out.append({"project_id":p.get("id",""),"name":p["name"],"offset":label,
                        "remind_at":at.isoformat(),"deadline_utc":p["deadline_utc"],
                        "state":state,"hours_left":round((dl-now).total_seconds()/3600,1),
                        "health":health_score(p,now)})
    return sorted(out,key=lambda r:(0 if r["state"]=="due" else 1,r["remind_at"],r["health"]))

def _ics_alarm_trigger(hours):
    return f"-P{hours//24}D" if hours%24==0 else f"-PT{hours}H"

def from_ics(text):
    """Import VEVENTs as projects. DTSTART must carry Z or a TZID we know."""
    if len(text)>1_000_000: raise ValueError("import too large")
    unfolded=re.sub(r"\r?\n[ \t]","",text)
    events=re.findall(r"BEGIN:VEVENT(.*?)END:VEVENT",unfolded,re.S)
    if len(events)>1000: raise ValueError("max 1000 events")
    out=[]
    for ev in events:
        def field(name):
            m=re.search(r"^"+name+r"(?:;([^:\r\n]*))?:([^\r\n]*)",ev,re.M)
            return (m.group(1) or "",m.group(2).strip()) if m else ("","")
        _,summary=field("SUMMARY"); params,dtstart=field("DTSTART")
        _,desc=field("DESCRIPTION"); _,url=field("URL")
        summary=summary.replace("\\,"," ,").replace("\\;",";").replace("\\n"," ").strip()
        if not summary or not dtstart: raise ValueError("ICS event needs SUMMARY and DTSTART")
        m=re.match(r"(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})(Z)?$",dtstart)
        if not m: raise ValueError("ICS DTSTART must be a datetime with timezone")
        y,mo,d,h,mi,sec=(int(m.group(i)) for i in range(1,7))
        if m.group(7): zone="UTC"
        else:
            tz=re.search(r"TZID=([^;:]+)",params)
            zone=tz.group(1).upper() if tz else ""
            if zone not in ZONES:
                raise ValueError("ICS DTSTART timezone missing or unknown; refusing to guess")
        try: local=datetime(y,mo,d,h,mi,sec)
        except ValueError: raise ValueError("impossible ICS date") from None
        dl=local.replace(tzinfo=timezone(timedelta(hours=ZONES[zone]))).astimezone(timezone.utc)
        out.append(validate_project({"name":summary[:120],"kind":"other","status":"registered",
            "priority":"normal","deadline":dl.isoformat(),
            "url":url if url.lower().startswith(("https://","http://")) else "",
            "notes":desc.replace("\\n"," ")[:2000],"tags":["ics-import"]}))
    if not out: raise ValueError("no VEVENT found in ICS")
    return out

# --- Track tools: Precision / Sprint / Freestyle / Endurance, one system ---
def precision_certificate(text):
    """Deadline proof certificate: strict parse + canonical zones + SHA-256 digest.

    The digest is tamper-evidence, not a signature: verify_certificate()
    re-parses the original text and compares every field, so an edited
    certificate fails even if its digest was recomputed.
    """
    r = parse_announcement(text)
    dt = datetime.fromisoformat(r["deadline_utc"])
    wib = dt + timedelta(hours=ZONES["WIB"])
    weekday = {"en": dt.strftime("%A"),
               "id": ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"][wib.weekday()]}
    cert = {"tool": "precision", "input": " ".join(str(text).split()),
            "verdict": "accepted", "deadline_utc": r["deadline_utc"],
            "deadline_input": r["deadline_input"], "zones": r["zones"],
            "matched": r["matched"], "trace": r["trace"],
            "assumptions": r["assumptions"], "weekday": weekday,
            "summary_en": f"Deadline is {r['zones']['UTC']} "
                          f"({r['zones']['WIB']} / {r['zones']['WITA']} / {r['zones']['WIT']}).",
            "summary_id": f"Batas akhirnya {r['zones']['WIB']} "
                          f"({r['zones']['WITA']} / {r['zones']['WIT']} / {r['zones']['UTC']})."}
    cert["digest"] = hashlib.sha256(
        json.dumps(cert, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return cert

def verify_certificate(cert):
    """True only if cert matches a fresh parse of its own input, field by field."""
    if not isinstance(cert, dict) or not cert.get("input"):
        return False
    try:
        fresh = precision_certificate(cert["input"])
    except ValueError:
        return False
    return all(cert.get(k) == fresh[k] for k in fresh)

def verify_certificate_detail(cert):
    """Verify plus name every mismatched field, so tampering is explainable."""
    if not isinstance(cert, dict) or not cert.get("input"):
        return {"tool": "precision", "valid": False,
                "mismatched_fields": ["input"], "reason": "certificate has no input text"}
    try:
        fresh = precision_certificate(cert["input"])
    except ValueError as e:
        return {"tool": "precision", "valid": False,
                "mismatched_fields": ["input"], "reason": f"input no longer parses: {e}"}
    bad = sorted(k for k in fresh if cert.get(k) != fresh[k])
    return {"tool": "precision", "valid": not bad, "mismatched_fields": bad,
            "reason": "certificate matches a fresh strict parse" if not bad
                      else "fields differ from a fresh strict parse: " + ", ".join(bad),
            "deadline_utc": fresh["deadline_utc"]}

def sprint_line_count(code, limit=300):
    """Sprint lane budget check: count lines against the 300-line cap.

    Counts every physical line (the strict reading), and also reports
    non-blank, non-comment code lines so the margin is transparent.
    """
    if not isinstance(code, str) or not code.strip():
        raise ValueError("code text required")
    if len(code) > 200_000:
        raise ValueError("code too large (max 200000 chars)")
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        raise ValueError("limit must be a number") from None
    if not 1 <= limit <= 100_000:
        raise ValueError("limit must be 1-100000")
    lines = code.splitlines()
    code_lines = [l for l in lines if l.strip()
                  and not l.strip().startswith(("#", "//", "/*", "*", "--"))]
    total = len(lines)
    longest = max(enumerate(lines, 1), key=lambda x: len(x[1]), default=(0, ""))
    return {"tool": "sprint", "total_lines": total, "code_lines": len(code_lines),
            "blank_lines": sum(1 for l in lines if not l.strip()),
            "comment_lines": total - len(code_lines) - sum(1 for l in lines if not l.strip()),
            "chars": len(code), "limit": limit, "remaining": limit - total,
            "cut_needed": max(0, total - limit),
            "budget_used_pct": round(100 * total / limit, 1),
            "longest_line": {"number": longest[0], "length": len(longest[1])},
            "long_lines_over_100": sum(1 for l in lines if len(l) > 100),
            "avg_chars_per_code_line": round(
                sum(len(l) for l in code_lines) / len(code_lines), 1) if code_lines else 0,
            "within_limit": total <= limit,
            "verdict": f"{total}/{limit} lines — "
                       + ("inside the Sprint cap" if total <= limit
                          else f"{total - limit} over the Sprint cap")}

FREESTYLE_PARTS = {
    "mechanic": ["one-button timing", "route planning on a shrinking map",
                 "trading identical-looking cards", "rhythm call-and-response",
                 "gravity flipping", "echo recording and replay",
                 "sorting by sound alone", "balancing a shared tower"],
    "twist": ["the controls swap every 20 seconds", "you play as the obstacle",
              "every mistake helps your rival", "the timer runs backwards",
              "the crowd votes on the next rule", "darkness hides one lane",
              "your last run becomes the boss", "winning early makes it harder"],
    "constraint": ["playable in 60 seconds", "one screen, no scrolling",
                   "works fully offline", "readable from 3 metres away",
                   "no text needed to learn it", "two players, one keyboard",
                   "ends with a shareable result card", "under 300 lines of code"],
}
def _freestyle_one(seed):
    digest = hashlib.sha256(seed.encode()).digest()
    pick = {k: v[digest[i] % len(v)] for i, (k, v) in enumerate(FREESTYLE_PARTS.items())}
    return {**pick, "prompt": f"Build {pick['mechanic']}, but {pick['twist']}; "
                              f"constraint: {pick['constraint']}."}

def freestyle_prompt(seed="", count=1):
    """Deterministic original-idea prompts: same seed, same prompts, every time.

    count>1 returns variants seeded seed#2, seed#3, ... so a builder can
    compare a small set without losing reproducibility.
    """
    seed = str(seed or "deadline-ops").strip()[:120] or "deadline-ops"
    try:
        count = int(count)
    except (TypeError, ValueError):
        raise ValueError("count must be a number") from None
    if not 1 <= count <= 5:
        raise ValueError("count must be 1-5")
    variants = [_freestyle_one(seed if i == 0 else f"{seed}#{i + 1}")
                for i in range(count)]
    return {"tool": "freestyle", "seed": seed, **variants[0],
            "count": count, "variants": variants}

def endurance_readiness(items, now=None):
    """Endurance lane check: is the whole system holding together right now?"""
    now = now or datetime.now(timezone.utc)
    enriched = [enrich(p, now) for p in items]
    open_items = [p for p in items if p.get("status") in OPEN_STATUSES]
    avg = round(sum(e["health"] for e in enriched) / len(enriched)) if enriched else None
    overdue = sum(1 for e in enriched if e["countdown"]["urgency"] == "overdue"
                  and e["status"] in OPEN_STATUSES)
    conf = conflicts(items, now=now)
    checks = [
        {"name": "projects tracked", "ok": len(items) > 0,
         "detail": f"{len(items)} project(s), {len(open_items)} open"},
        {"name": "nothing overdue", "ok": overdue == 0,
         "detail": f"{overdue} overdue open project(s)"},
        {"name": "no 48h conflicts", "ok": not conf,
         "detail": f"{len(conf)} conflict pair(s) within 48 hours"},
        {"name": "average health at least 70", "ok": avg is not None and avg >= 70,
         "detail": f"avg health {avg if avg is not None else '—'}/100"},
    ]
    score = round(100 * sum(1 for c in checks if c["ok"]) / len(checks))
    weakest = min(enriched, key=lambda e: e["health"], default=None)
    upcoming = [e for e in enriched if e["status"] in OPEN_STATUSES
                and e["countdown"]["seconds"] >= 0]
    nxt = min(upcoming, key=lambda e: e["deadline_utc"], default=None)
    actions = []
    if not items:
        actions.append("Add your first deadline or load the optional sample demo.")
    if overdue:
        actions.append(f"Rescue {overdue} overdue project(s): submit, extend, or archive.")
    for c in conf[:3]:
        actions.append(f"Conflict: focus {c['focus']} first "
                       f"({c['a']} vs {c['b']}, {c['hours_apart']}h apart).")
    if weakest and weakest["health"] < 70:
        missing = [k for k in ("url", "notes") if not weakest.get(k)]
        if not weakest.get("tags"):
            missing.append("tags")
        actions.append(f"Weakest project {weakest['name']} (health {weakest['health']})"
                       + (f": add {', '.join(missing)}." if missing else ": review its plan."))
    if not actions:
        actions.append("No gaps: keep the next deadline in focus and submit early.")
    return {"tool": "endurance", "score": score, "checks": checks, "actions": actions,
            "weakest": ({"name": weakest["name"], "health": weakest["health"],
                         "deadline_utc": weakest["deadline_utc"]} if weakest else None),
            "next_deadline": ({"name": nxt["name"], "deadline_utc": nxt["deadline_utc"],
                               "countdown": nxt["countdown"]["label"]} if nxt else None),
            "total": len(items), "open": len(open_items), "avg_health": avg,
            "conflicts": len(conf), "overdue": overdue,
            "verdict": "system holding together" if score == 100
                       else "gaps to close before the deadline"}
