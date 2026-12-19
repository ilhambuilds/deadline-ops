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
    if not isinstance(s,str): raise ValueError("deadline must be text with a timezone (UTC/WIB/WITA/WIT or offset)")
    if not s.strip(): raise ValueError("deadline required")
    s=s.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}(\s+(UTC|WIB|WITA|WIT)|Z|[+-]\d{2}:?\d{2})?",s,re.I):
        raise ValueError("deadline needs a time; refusing to guess midnight (add HH:MM + timezone)")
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
    if "name" in p:
        if not isinstance(p["name"],str) or not p["name"].strip():
            raise ValueError("name required (text, 1-120 chars)")
        name=p["name"].strip()
        if len(name)>120: raise ValueError("name 1-120 chars")
        out["name"]=name
    elif not partial: raise ValueError("name required")
    for k,allowed,default in (("kind",KINDS,"hackathon"),("status",STATUSES,"idea"),
                              ("priority",PRIORITIES,"normal")):
        if k in p:
            if not isinstance(p[k],str) or p[k] not in allowed:
                raise ValueError(f"{k} must be one of {sorted(allowed)}")
            out[k]=p[k]
        elif not partial: out[k]=default
    # Export JSON carries deadline_utc; accept it as an alias for deadline,
    # parsed with the same strict rules (never stored raw/unchecked).
    dl_values=[]
    for k in ("deadline","deadline_utc"):
        if k in p:
            if p[k] is None: raise ValueError("deadline required")
            dl_values.append(parse_deadline(p[k]))
    if len(dl_values)==2 and dl_values[0]!=dl_values[1]:
        raise ValueError("deadline and deadline_utc disagree; send only one")
    if dl_values: out["deadline_utc"]=dl_values[0].isoformat()
    elif not partial: raise ValueError("deadline required")
    for k in ("url","prize","notes","owner"):
        if k in p:
            if not isinstance(p[k],str): raise ValueError(f"{k} must be text")
            v=p[k][:2000]
            if k=="url":
                v=v.strip()
                if v and (any(c.isspace() or ord(c)<32 for c in v) or not v.lower().startswith(("https://","http://"))):
                    raise ValueError("url must start http:// or https:// with no spaces")
            out[k]=v
        elif not partial: out[k]=""
    if "tags" in p:
        t=p["tags"]
        if isinstance(t,str): t=[x.strip() for x in t.split(",") if x.strip()]
        if not isinstance(t,list) or len(t)>20: raise ValueError("tags must be a list of at most 20 text tags")
        if any(not isinstance(x,str) for x in t): raise ValueError("tags must be text")
        out["tags"]=[x[:40] for x in t]
    elif not partial: out["tags"]=[]
    return out

OPEN_STATUSES={"idea","registered","building","submitted","judging"}
# Actionable = work still owed before the deadline. submitted/judging are
# awaiting a result: never overdue, never in Focus/conflicts/reminders.
ACTIONABLE_STATUSES={"idea","registered","building"}
AWAITING_STATUSES={"submitted","judging"}
def health_score(p, now=None):
    """Transparent 0-100 score: time pressure + readiness gaps. Not a prediction."""
    now=now or datetime.now(timezone.utc)
    if p.get("status")=="won": return 100
    if p.get("status") in ("lost","archived"): return 50
    dl=datetime.fromisoformat(p["deadline_utc"]).astimezone(timezone.utc); hrs=(dl-now).total_seconds()/3600
    score=100
    if p.get("status") in ACTIONABLE_STATUSES:
        if hrs<0: score-=45
        elif hrs<24: score-=25
        elif hrs<72: score-=10
        if p.get("priority")=="critical": score-=10
    if p.get("status")=="idea": score-=10
    if not p.get("url"): score-=5
    if not p.get("notes"): score-=5
    if not p.get("tags"): score-=5
    return max(0,min(100,score))

def conflicts(items, window_hours=48, now=None, limit=None):
    """Pairs of actionable projects whose deadlines land within window_hours.

    submitted/judging never conflict: the work is already in. limit caps how
    many pair dicts are built (stats endpoint); use conflict_count() for the
    exact total without materialising every pair.
    """
    now=now or datetime.now(timezone.utc)
    open_items=sorted([p for p in items if p.get("status") in ACTIONABLE_STATUSES],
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
                if limit is not None and len(out)>=limit: return out
    return out

def conflict_count(items, window_hours=48, now=None):
    """Exact conflict-pair count via sliding window: O(n log n), no pair dicts.

    Dense data (20k same-day deadlines) must not turn /api/stats into an
    O(n^2) CPU/memory sink; the pair list itself is capped by conflicts().
    """
    import bisect
    now=now or datetime.now(timezone.utc)
    stamps=sorted(datetime.fromisoformat(p["deadline_utc"]).timestamp()
                  for p in items if p.get("status") in ACTIONABLE_STATUSES)
    window=window_hours*3600; now_ts=now.timestamp(); total=0
    first_future=bisect.bisect_left(stamps,now_ts)
    for i,da in enumerate(stamps):
        hi=bisect.bisect_right(stamps,da+window)
        lo=max(i+1,first_future)
        if hi>lo: total+=hi-lo
    return total

def _ics_escape(v):
    return str(v or "").replace("\\","\\\\").replace(";","\\;").replace(",","\\,").replace("\r\n","\\n").replace("\r","\\n").replace("\n","\\n")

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
        url=str(p.get("url",""))
        if url.lower().startswith(("https://","http://")) and not any(c.isspace() or ord(c)<32 for c in url):
            lines.append(f"URL:{url}")
        for label,hours in [x for x in REMINDER_OFFSETS if x[0] in ("7d","48h","24h","1h")]:
            lines+=["BEGIN:VALARM","ACTION:DISPLAY",f"TRIGGER:{_ics_alarm_trigger(hours)}",
                    "DESCRIPTION:"+_ics_escape(f"Deadline in {label}: {p['name']}"),"END:VALARM"]
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines)+"\r\n"

def enrich(p, now=None):
    q=dict(p); dl=datetime.fromisoformat(q["deadline_utc"])
    if dl.tzinfo is None: raise ValueError("stored deadline must include timezone")
    dl=_in_range(dl.astimezone(timezone.utc)); q["deadline_utc"]=dl.isoformat()
    q["zones"]=fmt_zones(dl); q["countdown"]=countdown(dl,now)
    if q.get("status") not in ACTIONABLE_STATUSES:
        # submitted/judging/won/lost/archived past the deadline is done,
        # not overdue; before it, there is no time pressure left either.
        q["countdown"]["urgency"]="done" if q["countdown"]["seconds"]<0 else "ok"
    q["health"]=health_score(q,now); return q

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
        if q:
            hay=" ".join([str(e.get(k,"")) for k in
                          ("name","kind","status","priority","prize","notes","owner","url")]
                         + list(e.get("tags",[]))).lower()
            if q.lower() not in hay: continue
        out.append(e)
    return sorted(out,key=lambda x:x["deadline_utc"])

def _csv_safe(v):
    v=str(v or "")
    return "'"+v if v and v[:1] in "=+-@\t\r" else v

def to_csv(items):
    buf=io.StringIO(); w=csv.writer(buf)
    w.writerow(["name","kind","status","priority","deadline","url","prize","tags","notes","owner"])
    for p in items: w.writerow([_csv_safe(x) for x in [p["name"],p["kind"],p["status"],p["priority"],p["deadline_utc"],p.get("url",""),p.get("prize",""),",".join(p.get("tags",[])),p.get("notes",""),p.get("owner","")]])
    return buf.getvalue()

def _csv_unsafe(v):
    """Undo exactly the formula-escape prefix _csv_safe adds (one apostrophe
    before = + - @ tab CR), so our own export round-trips byte-identical."""
    if isinstance(v,str) and len(v)>1 and v[0]=="'" and v[1] in "=+-@\t\r":
        return v[1:]
    return v

def from_csv(text):
    if not isinstance(text,str): raise ValueError("csv must be text")
    if len(text)>1_000_000: raise ValueError("import too large")
    rows=list(csv.DictReader(io.StringIO(text)))
    if len(rows)>1000: raise ValueError("max 1000 rows")
    out=[]
    for r in rows:
        if None in r and r[None]: raise ValueError("csv row has too many columns")
        clean={k:_csv_unsafe(v) for k,v in r.items() if k and v is not None}
        clean.setdefault("tags","")
        out.append(validate_project(clean))
    return out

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
        if p.get("status") not in ACTIONABLE_STATUSES: continue
        dl=datetime.fromisoformat(p["deadline_utc"]).astimezone(timezone.utc); hrs=(dl-now).total_seconds()/3600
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
AMBIGUOUS_ZONES={"CST","IST","BST","EST","PST","CET"}
IANA_ZONES={"asia/jakarta":"WIB","asia/pontianak":"WIB","asia/makassar":"WITA","asia/jayapura":"WIT","etc/utc":"UTC","utc":"UTC"}

def _ann_time(h,mi,ampm):
    h,mi=int(h),int(mi)
    if ampm:
        a=ampm.lower().replace(".","")
        if not 1<=h<=12: raise ValueError("invalid time in announcement")
        if a=="pm":
            if h<12: h+=12
        elif a in ("am","pagi"):
            if h==12: h=0
        elif a in ("siang","sore"):
            if h<12: h+=12
        elif a=="malam":
            # 12 malam = 00:00, 1-5 malam = 01:00-05:00 (after midnight),
            # 6-11 malam = 18:00-23:00 (evening).
            if h==12: h=0
            elif h>=6: h+=12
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
    t=" ".join(text.split())
    for iana,zone in IANA_ZONES.items():
        t=re.sub(r"\b"+re.escape(iana)+r"\b",zone,t,flags=re.I)
    t=re.sub(r"\b(?:UTC|GMT)\s*([+-])\s*(7|8|9)(?::?00)?\b",
             lambda m: {("+" ,"7"):"WIB",("+","8"):"WITA",("+","9"):"WIT"}.get((m.group(1),m.group(2)),m.group(0)),t,flags=re.I)
    low=t.lower()
    for z in AMBIGUOUS_ZONES:
        if re.search(r"\b"+re.escape(z.lower())+r"\b",low):
            raise ValueError(f"ambiguous timezone '{z}' in announcement; use UTC/WIB/WITA/WIT or an offset")
    # The word "local" alone (e.g. "Local hackathon ... 18:00 UTC") is not a
    # timezone claim. Only "local time" used AS the zone, with no explicit
    # zone anywhere, is ambiguous.
    if re.search(r"\blocal time\b",low) and not re.search(r"\b(utc|gmt|wib|wita|wit)\b",low):
        raise ValueError("ambiguous timezone 'local time' in announcement; use UTC/WIB/WITA/WIT or an offset")
    # Explicit end-of-day only; a bare date still refuses below.
    t=re.sub(r"\b(?:end of day|akhir hari|eod)\s+(\d{1,2}\s+\w+\.?\s+\d{4})\s+(UTC|WIB|WITA|WIT)\b",r"\1 23:59 \2",t,flags=re.I)
    t=re.sub(r"\b(\d{1,2}\s+\w+\.?\s+\d{4})\s+(?:end of day|akhir hari|eod)\s+(UTC|WIB|WITA|WIT)\b",r"\1 23:59 \2",t,flags=re.I)
    low=t.lower()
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
    rel=re.search(r"\b(?:in\s+(\d{1,3})\s+(business days?|days?|hours?)|(\d{1,3})\s+(hari kerja|hari|jam)\s+lagi)\b",low)
    if rel and not found:
        if reference is None: raise ValueError("relative deadline needs an explicit reference time")
        if reference.tzinfo is None: raise ValueError("reference time must include timezone")
        n=int(rel.group(1) or rel.group(3)); unit=rel.group(2) or rel.group(4)
        if unit.startswith(("business","hari kerja")):
            cur=reference; left=n
            while left:
                cur+=timedelta(days=1)
                if cur.weekday()<5: left-=1
            add(cur.astimezone(timezone.utc),rel.group(0),"relative business days + explicit reference (weekends skipped, holidays not known)")
        else:
            delta=timedelta(days=n) if unit.startswith(("day","hari")) else timedelta(hours=n)
            add((reference+delta).astimezone(timezone.utc),rel.group(0),"relative phrase + explicit reference")
    if not found:
        if re.search(r"\d{4}-\d{2}-\d{2}\s+(?:UTC|WIB|WITA|WIT)\b",t,re.I):
            raise ValueError("announcement date has no time; refusing to guess midnight (add HH:MM)")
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
    url_m=re.search(r"https?://[^\s<>\"]+",t)
    prize_m=re.search(r"(?:\$|USD|Rp)\s?[\d.,]+(?:\s?(?:k|m|juta|ribu))?",t,re.I)
    title=""
    no_url=re.sub(r"https?://[^\s<>\"]+","",t)
    for line in re.split(r"[.!?\n|]",no_url):
        clean=re.sub(r"\b(?:deadline|submissions? close|closes?|ditutup|batas akhir|tenggat|end of day|akhir hari)\b.*$","",line,flags=re.I)
        clean=re.sub(r"\b(?:prize|hadiah)\b.*$","",clean,flags=re.I); clean=re.sub(r"(?:\$|USD|Rp)\s?[\d.,]+(?:\s?(?:k|m|juta|ribu))?","",clean,flags=re.I).strip(" :-")
        if 3<=len(clean)<=90 and not re.search(r"\d{4}",clean): title=clean; break
    lang="id" if re.search(r"\b(?:desember|januari|februari|pukul|ditutup|batas akhir|hari kerja|selasa|senin|rabu|kamis|jumat|sabtu|minggu)\b",low) else "en"
    warnings=[]
    if dt<datetime.now(timezone.utc): warnings.append("deadline is already in the past")
    return {"deadline_utc":dt.isoformat(),"deadline_input":dt.strftime("%Y-%m-%d %H:%M UTC"),
            "zones":fmt_zones(dt),"matched":matched,"trace":trace,"suggested_kind":kind,
            "suggested_name":title,"suggested_url":url_m.group(0).rstrip(").,") if url_m else "",
            "suggested_prize":prize_m.group(0) if prize_m else "","language":lang,
            "confidence":"high","warnings":warnings,
            "repairs":[],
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
        local=datetime.fromisoformat(p["deadline_utc"]).astimezone(timezone.utc)+timedelta(hours=ZONES[zone])
        if local.year==year and local.month==month:
            e=enrich(p); e["local_time"]=local.strftime("%H:%M")+" "+zone
            by_day.setdefault(local.day,[]).append(e)
    flat=[e for v in by_day.values() for e in v]
    busiest=max(by_day.items(),key=lambda kv:len(kv[1]),default=(None,[]))
    return {"year":year,"month":month,"zone":zone,"days_in_month":days,
            "first_weekday":int(first_weekday),"by_day":{str(k):v for k,v in sorted(by_day.items())},
            "count":len(flat),
            "summary":{"open":sum(1 for e in flat if e["status"] in OPEN_STATUSES),
                       "completed":sum(1 for e in flat if e["status"] in ("submitted","won")),
                       "overdue":sum(1 for e in flat if e["countdown"]["urgency"]=="overdue" and e["status"] in ACTIONABLE_STATUSES),
                       "busiest_day":busiest[0],"busiest_count":len(busiest[1]),
                       "conflict_days":sorted(d for d,v in by_day.items()
                           if sum(1 for e in v if e["status"] in ACTIONABLE_STATUSES)>=2)}}

REMINDER_OFFSETS=[("14d",336),("7d",168),("3d",72),("48h",48),("24h",24),("12h",12),("1h",1),("30m",0.5)]
def reminders(items, now=None, offsets=None):
    """Due/upcoming reminder moments for open projects, most urgent first."""
    now=now or datetime.now(timezone.utc)
    if offsets is not None:
        if isinstance(offsets,(str,bytes)) or not isinstance(offsets,(list,tuple,set)):
            raise ValueError("offsets must be a list")
        unknown=[o for o in offsets if o not in dict(REMINDER_OFFSETS)]
        if unknown: raise ValueError(f"unknown reminder offset: {unknown[0]}")
    chosen=[(l,h) for l,h in REMINDER_OFFSETS if offsets is None or l in offsets]
    out=[]
    for p in items:
        if p.get("status") not in ACTIONABLE_STATUSES: continue
        dl=datetime.fromisoformat(p["deadline_utc"]).astimezone(timezone.utc)
        for label,hours in chosen:
            at=dl-timedelta(hours=hours)
            state="due" if at<=now<dl else "upcoming" if at>now else "passed"
            if state=="passed": continue
            out.append({"project_id":p.get("id",""),"name":p["name"],"offset":label,
                        "remind_at":at.isoformat(),"deadline_utc":p["deadline_utc"],
                        "state":state,"hours_left":round((dl-now).total_seconds()/3600,1),
                        "minutes_left":int((dl-now).total_seconds()//60),
                        "escalation":"final" if hours<=1 else "urgent" if hours<=24 else "prepare" if hours<=72 else "plan",
                        "action":"submit or extend now" if state=="due" and hours<=24 else "prepare proof and links" if state=="due" else "schedule the work block",
                        "health":health_score(p,now)})
    return sorted(out,key=lambda r:(0 if r["state"]=="due" else 1,r["remind_at"],r["health"]))

def _ics_alarm_trigger(hours):
    if hours<1: return f"-PT{int(hours*60)}M"
    return f"-P{int(hours//24)}D" if hours%24==0 else f"-PT{int(hours)}H"

def _ics_unescape(v):
    """Single-pass ICS unescape of backslash escapes (order-safe)."""
    return re.sub(r"\\(.)",lambda m:{"n":"\n","N":"\n"}.get(m.group(1),m.group(1)),str(v or ""))

def from_ics(text):
    """Import VEVENTs as projects. DTSTART must carry Z or a TZID we know."""
    if not isinstance(text,str): raise ValueError("ics must be text")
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
        summary=_ics_unescape(summary).strip()
        if not summary or not dtstart: raise ValueError("ICS event needs SUMMARY and DTSTART")
        m=re.match(r"(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})(Z)?$",dtstart)
        if not m: raise ValueError("ICS DTSTART must be a datetime with timezone")
        y,mo,d,h,mi,sec=(int(m.group(i)) for i in range(1,7))
        if m.group(7): zone="UTC"
        else:
            tz=re.search(r"TZID=([^;:]+)",params)
            raw_zone=tz.group(1).strip('"') if tz else ""
            zone=IANA_ZONES.get(raw_zone.lower(),raw_zone.upper())
            if zone not in ZONES:
                raise ValueError("ICS DTSTART timezone missing or unknown; refusing to guess")
        try: local=datetime(y,mo,d,h,mi,sec)
        except ValueError: raise ValueError("impossible ICS date") from None
        dl=local.replace(tzinfo=timezone(timedelta(hours=ZONES[zone]))).astimezone(timezone.utc)
        out.append(validate_project({"name":summary[:120],"kind":"other","status":"registered",
            "priority":"normal","deadline":dl.isoformat(),
            "url":url if url.lower().startswith(("https://","http://")) else "",
            "notes":_ics_unescape(desc)[:2000],"tags":["ics-import"]}))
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
    weekday = {"en": wib.strftime("%A"),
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
    if isinstance(limit,bool) or (isinstance(limit,float) and not limit.is_integer()):
        raise ValueError("limit must be a whole number")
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
            "duplicate_lines": total-len({l.strip() for l in lines if l.strip()}),
            "todo_markers": sum(1 for l in lines if re.search(r"\b(TODO|FIXME|XXX)\b",l)),
            "dense_lines": sum(1 for l in lines if l.count(";")>=3),
            "language_guess": ("python" if re.search(r"^\s*(def |import |from \w+ import|print\()",code,re.M)
                               else "javascript" if re.search(r"\b(const|let|function|=>|console\.log)\b",code)
                               else "unknown"),
            "suggestions": ([f"cut {max(0,total-limit)} lines"] if total>limit else [])
                           + (["resolve TODO/FIXME markers"] if re.search(r"\b(TODO|FIXME)\b",code) else [])
                           + (["split lines over 100 chars"] if any(len(l)>100 for l in lines) else []),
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
    scores={"novelty": 55+digest[3]%46, "feasibility": 55+digest[4]%46,
            "booth_readability": 55+digest[5]%46}
    return {**pick, "scores":scores,
            "build_plan":["hour 0-1: one-screen prototype of the core loop",
                          "hour 1-3: win/lose state + restart in under 5 seconds",
                          "hour 3-5: polish readability from 3 metres + sound",
                          "final hour: submit early with proof, never at the buzzer"],
            "prompt": f"Build {pick['mechanic']}, but {pick['twist']}; "
                      f"constraint: {pick['constraint']}."}

def freestyle_prompt(seed="", count=1):
    """Deterministic original-idea prompts: same seed, same prompts, every time.

    count>1 returns variants seeded seed#2, seed#3, ... so a builder can
    compare a small set without losing reproducibility.
    """
    seed = str(seed or "deadline-ops").strip()[:120] or "deadline-ops"
    if isinstance(count,bool) or (isinstance(count,float) and not count.is_integer()):
        raise ValueError("count must be a whole number")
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
                  and e["status"] in ACTIONABLE_STATUSES)
    conf_total = conflict_count(items, now=now)
    conf = conflicts(items, now=now, limit=3)
    checks = [
        {"name": "projects tracked", "ok": len(items) > 0,
         "detail": f"{len(items)} project(s), {len(open_items)} open"},
        {"name": "nothing overdue", "ok": overdue == 0,
         "detail": f"{overdue} overdue open project(s)"},
        {"name": "no 48h conflicts", "ok": conf_total == 0,
         "detail": f"{conf_total} conflict pair(s) within 48 hours"},
        {"name": "average health at least 70", "ok": avg is not None and avg >= 70,
         "detail": f"avg health {avg if avg is not None else '—'}/100"},
    ]
    score = round(100 * sum(1 for c in checks if c["ok"]) / len(checks))
    weakest = min(enriched, key=lambda e: e["health"], default=None)
    upcoming = [e for e in enriched if e["status"] in ACTIONABLE_STATUSES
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
    weighted=round((30*(1 if items else 0)+30*(1 if overdue==0 else 0)
                    +20*(1 if conf_total==0 else 0)+20*((avg or 0)/100)))
    risks=[]
    if overdue: risks.append({"level":"critical","risk":f"{overdue} overdue open project(s)"})
    if conf_total: risks.append({"level":"high","risk":f"{conf_total} deadline conflict pair(s) within 48h"})
    if weakest and weakest["health"]<50: risks.append({"level":"high","risk":f"{weakest['name']} health {weakest['health']}/100"})
    next7=[{"name":e["name"],"deadline_utc":e["deadline_utc"],"health":e["health"]}
           for e in sorted(upcoming,key=lambda e:e["deadline_utc"])
           if (datetime.fromisoformat(e["deadline_utc"])-now).days<7]
    return {"tool": "endurance", "score": score, "weighted_score": weighted,
            "checks": checks, "actions": actions, "risks": risks, "next_7_days": next7,
            "weakest": ({"name": weakest["name"], "health": weakest["health"],
                         "deadline_utc": weakest["deadline_utc"]} if weakest else None),
            "next_deadline": ({"name": nxt["name"], "deadline_utc": nxt["deadline_utc"],
                               "countdown": nxt["countdown"]["label"]} if nxt else None),
            "total": len(items), "open": len(open_items), "avg_health": avg,
            "conflicts": conf_total, "overdue": overdue,
            "verdict": "system holding together" if score == 100
                       else "gaps to close before the deadline"}


def calendar_week(items, anchor=None, zone="WIB"):
    """Seven-day view starting Monday of anchor week, in one display zone."""
    if zone not in ZONES: raise ValueError(f"zone must be one of {sorted(ZONES)}")
    anchor=anchor or datetime.now(timezone.utc)
    if anchor.tzinfo is None: raise ValueError("anchor must include timezone")
    local=anchor.astimezone(timezone.utc)+timedelta(hours=ZONES[zone])
    monday=(local-timedelta(days=local.weekday())).date()
    days=[]
    for i in range(7):
        day=monday+timedelta(days=i); entries=[]
        for p in sorted(items,key=lambda x:x["deadline_utc"]):
            lp=datetime.fromisoformat(p["deadline_utc"]).astimezone(timezone.utc)+timedelta(hours=ZONES[zone])
            if lp.date()==day:
                e=enrich(p); e["local_time"]=lp.strftime("%H:%M")+" "+zone; entries.append(e)
        days.append({"date":day.isoformat(),"weekday":day.strftime("%A"),"entries":entries,"count":len(entries)})
    return {"zone":zone,"week_start":monday.isoformat(),"days":days,
            "count":sum(d["count"] for d in days),
            "conflict_days":[d["date"] for d in days if sum(1 for e in d["entries"] if e["status"] in ACTIONABLE_STATUSES)>=2]}


def precision_refusal(text):
    """Refusal certificate: why strict parsing refused + how to repair, EN/ID."""
    try:
        cert=precision_certificate(text)
        return {"tool":"precision","verdict":"accepted","certificate":cert}
    except ValueError as e:
        reason=str(e)
        repairs=[]
        if "timezone" in reason or "ambiguous" in reason:
            repairs.append("add an explicit zone: UTC, WIB, WITA, WIT, Asia/Jakarta, or UTC+7")
        if "weekday" in reason: repairs.append("fix the weekday name or remove it")
        if "multiple" in reason: repairs.append("submit one deadline at a time")
        if "no time" in reason: repairs.append("add a time, or write 'end of day' explicitly")
        if "relative" in reason: repairs.append("give an explicit reference time with timezone")
        if not repairs: repairs.append("rewrite as: 22 Dec 2026 01:00 WIB")
        return {"tool":"precision","verdict":"refused","input":" ".join(str(text).split())[:2000],
                "reason":reason,"repairs":repairs,
                "summary_en":f"Refused: {reason}. Repair: {repairs[0]}.",
                "summary_id":f"Ditolak: {reason}. Perbaikan: {repairs[0]}."}

def audit_report(rows, action="", q=""):
    """Verify hash chain in detail + filter/count audit rows (dicts from DB)."""
    prev, broken = "GENESIS", None
    for i,r in enumerate(rows):
        if not isinstance(r,dict):
            broken={"index":i,"id":None,"reason":"audit entry is not an object"}; break
        try:
            detail=json.loads(r["detail"]) if isinstance(r["detail"],str) else r["detail"]
            e={"ts":r["ts"],"action":r["action"],"project_id":r["project_id"],"detail":detail}
            if not all(k in r for k in ("ts","action","project_id","detail","prev","hash")):
                broken={"index":i,"id":r.get("id"),"reason":"audit entry missing required fields"}; break
        except Exception:
            broken={"index":i,"id":r.get("id"),"reason":"detail is not valid JSON"}; break
        if r.get("prev")!=prev:
            broken={"index":i,"id":r.get("id"),"reason":"prev hash does not match previous entry"}; break
        if audit_hash(prev,e)!=r.get("hash"):
            broken={"index":i,"id":r.get("id"),"reason":"hash mismatch: entry was edited after writing"}; break
        prev=r["hash"]
    by_action={}
    for r in rows:
        if isinstance(r,dict): by_action[str(r.get("action",""))]=by_action.get(str(r.get("action","")),0)+1
    filtered=[r for r in rows if isinstance(r,dict) and (not action or r.get("action")==action)
              and (not q or q.lower() in json.dumps(r,default=str).lower())]
    return {"chain_valid":broken is None,"broken_at":broken,"entries":len(rows),
            "anchor":{"entries":len(rows),"head":(rows[-1].get("hash") if rows and isinstance(rows[-1],dict) else "GENESIS")},
            "by_action":by_action,"filtered_count":len(filtered),
            "audit":list(reversed(filtered[-200:]))}

def assistant_answer(items, question, now=None):
    """Local rule-based assistant, deeper intents. Honestly not an LLM."""
    now=now or datetime.now(timezone.utc)
    q=str(question or "").lower().strip()
    if len(q)>500: raise ValueError("question too long (max 500 chars)")
    enriched=[enrich(p,now) for p in items]
    open_items=[e for e in enriched if e["status"] in OPEN_STATUSES]
    actionable=[e for e in enriched if e["status"] in ACTIONABLE_STATUSES]
    upcoming=sorted([e for e in actionable if e["countdown"]["seconds"]>=0],key=lambda e:e["deadline_utc"])
    overdue=[e for e in actionable if e["countdown"]["seconds"]<0]
    crit=[e for e in upcoming if e["countdown"]["seconds"]<86400]
    conf_total=conflict_count(items,now=now)
    conf=conflicts(items,now=now,limit=10)
    avg=round(sum(e["health"] for e in enriched)/len(enriched)) if enriched else None
    def out(intent,answer,actions=None,evidence=None):
        return {"intent":intent,"answer":answer,"actions":actions or [],
                "evidence":evidence or {},"assistant":"local rule-based, not an LLM"}
    if not q or q in ("help","bantuan","menu") or "bisa apa" in q:
        return out("help","Ask me: plan today, next deadline, critical, overdue, conflicts, health, "
                   "calendar this week, reminders due, audit status, track tools, or summary. "
                   "Bahasa Indonesia juga bisa: rencana hari ini, terdekat, bentrok, sehat, ringkas.",
                   ["try: plan today","try: rencana hari ini"])
    if re.search(r"\bplan\b|today|rencana|hari ini|fokus|focus|prioritas|dulu",q):
        steps=[]
        if overdue: steps.append(f"1. Rescue overdue first: {', '.join(e['name'] for e in overdue[:3])} — submit, extend, or archive.")
        if crit: steps.append(f"{len(steps)+1}. Critical under 24h: {', '.join(e['name'] for e in crit)} — proof and links before polish.")
        if conf: steps.append(f"{len(steps)+1}. Conflict: focus {conf[0]['focus']} first ({conf[0]['a']} vs {conf[0]['b']}).")
        if upcoming: steps.append(f"{len(steps)+1}. Next deadline: {upcoming[0]['name']} in {upcoming[0]['countdown']['label']} (health {upcoming[0]['health']}/100).")
        if not steps: steps.append("No open deadlines. Add your first deadline or load the optional sample demo.")
        return out("plan"," ".join(steps),["open Focus / Today","submit early, never at the buzzer"],
                   {"overdue":len(overdue),"critical":len(crit),"conflicts":conf_total})
    if re.search(r"conflict|bentrok|tabrak",q):
        return out("conflicts", ("Conflicts within 48h: "+"; ".join(
            f"{c['a']} vs {c['b']} ({c['hours_apart']}h apart, focus {c['focus']} first)" for c in conf)
            +(f" … and {conf_total-len(conf)} more pair(s)." if conf_total>len(conf) else "")+".")
            if conf else "No deadline conflicts within 48 hours.",[],
            {"conflicts":conf,"conflicts_total":conf_total})
    if re.search(r"health|sehat|skor|lemah|weak",q):
        if not enriched: return out("health","No projects yet, so no health score.")
        low=sorted(enriched,key=lambda e:e["health"])[:3]
        return out("health",f"Average health {avg}/100. Lowest: "+
                   ", ".join(f"{e['name']} {e['health']}/100" for e in low)+
                   ". Health drops with time pressure and missing URL/notes/tags.",
                   [f"complete {low[0]['name']}: URL, notes, tags"],{"avg_health":avg})
    if re.search(r"calendar|kalender|minggu|week",q):
        wk=calendar_week(items,now)
        busy=[d for d in wk["days"] if d["count"]]
        return out("calendar", ("This week (WIB): "+"; ".join(
            f"{d['weekday']} {d['date']}: {d['count']} deadline(s)" for d in busy)+".")
            if busy else "No deadlines this week (WIB).",
            ["open Calendar page"],{"week":wk})
    if re.search(r"reminder|pengingat|alarm",q):
        due=[r for r in reminders(items,now=now) if r["state"]=="due"]
        return out("reminders", ("Due reminders: "+"; ".join(
            f"{r['name']} ({r['offset']} before, {r['action']})" for r in due[:5])+".")
            if due else "No reminder is due right now. Offsets: 14d, 7d, 3d, 48h, 24h, 12h, 1h, 30m.",
            ["open Reminder center"],{"due":len(due)})
    if re.search(r"audit|hash|chain|riwayat",q):
        return out("audit","Every create/update/delete/import is hash-chained. Open Audit log to "
                   "verify the chain, filter by action, or export the anchor (entries + head hash). "
                   "Tamper-evidence, not a signature.",["open Audit log page"])
    if re.search(r"parser|announcement|pengumuman|parse",q):
        return out("parser","Paste event text on Parse announcement: EN/ID dates, Asia/Jakarta, "
                   "UTC+7, explicit end-of-day and business days are understood; no timezone, "
                   "ambiguous slash dates and wrong weekdays are refused with a repair hint.",
                   ["open Parse announcement"])
    if re.search(r"precision|sprint|freestyle|endurance|track|lane|alat|certificate|sertifikat",q):
        r=endurance_readiness(items,now)
        return out("track-tools",f"Track tools: Precision certificate + refusal repair, Sprint line-cap "
                   f"with language/TODO/duplicate analysis, Freestyle scored variants + build plan, "
                   f"Endurance readiness {r['weighted_score']}/100 weighted ({r['verdict']}).",
                   r["actions"][:3],{"readiness":r["weighted_score"]})
    if re.search(r"export|backup|ics|csv|json|impor|import",q):
        return out("export","Export JSON/CSV/ICS from Quick Actions; ICS carries reminder alarms "
                   "(7d, 48h, 24h, 1h). Import refuses ICS events without a known timezone.",
                   ["export ICS with alarms"])
    if re.search(r"next|terdekat|berikut",q):
        return out("next", f"Next deadline is {upcoming[0]['name']} in {upcoming[0]['countdown']['label']} "
                   f"({upcoming[0]['zones']['WIB']})." if upcoming else "No upcoming deadline.")
    if re.search(r"critical|urgent|mendesak",q):
        return out("critical", ("Critical under 24h: "+", ".join(e["name"] for e in crit)+".")
                   if crit else "Nothing critical under 24h.")
    if re.search(r"overdue|lewat|telat",q):
        return out("overdue", ("Overdue and still open: "+", ".join(e["name"] for e in overdue)+".")
                   if overdue else "Nothing overdue.")
    if re.search(r"submitted|submit",q):
        sub=[e["name"] for e in enriched if e["status"]=="submitted"]
        jud=[e["name"] for e in enriched if e["status"]=="judging"]
        return out("submitted",f"{len(sub)} submitted: {', '.join(sub) or 'none'}."
                   +(f" {len(jud)} in judging: {', '.join(jud)}." if jud else "")
                   +" Submitted/judging projects are awaiting results, never counted overdue.")
    if re.search(r"summary|ringkas|status|semua",q):
        return out("summary",f"{len(enriched)} projects, {len(open_items)} open, {len(overdue)} overdue, "
                   f"{len(crit)} critical, {conf_total} conflict pair(s), average health "
                   f"{avg if avg is not None else '—'}/100. Next: "
                   f"{upcoming[0]['name']+' in '+upcoming[0]['countdown']['label'] if upcoming else 'none'}.",
                   [],{"avg_health":avg})
    return out("unknown","I am a local rule-based assistant, not an LLM, so I only answer from your "
               "deadline data. Try: plan today, conflicts, health, calendar, reminders, audit, summary.")
