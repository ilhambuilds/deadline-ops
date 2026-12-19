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
