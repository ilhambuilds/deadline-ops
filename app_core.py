"""Core logic: validation, zones, countdown, filtering, CSV, audit hash chain."""
import csv, hashlib, io, json, re
from datetime import datetime, timezone, timedelta

ZONES={"UTC":0,"WIB":7,"WITA":8,"WIT":9}
STATUSES={"idea","registered","building","submitted","judging","won","lost","archived"}
KINDS={"hackathon","bounty","airdrop","game-jam","grant","other"}
PRIORITIES={"low","normal","high","critical"}

def parse_deadline(s):
    if not isinstance(s,str) or not s.strip(): raise ValueError("deadline required")
    s=s.strip()
    m=re.match(r"^(.+?)\s+(UTC|WIB|WITA|WIT)$",s,re.I)
    if m:
        base,zone=m.group(1),m.group(2).upper()
        dt=datetime.fromisoformat(base.replace(" ","T"))
        if dt.tzinfo: raise ValueError("zone given twice")
        return dt.replace(tzinfo=timezone(timedelta(hours=ZONES[zone]))).astimezone(timezone.utc)
    dt=datetime.fromisoformat(s.replace("Z","+00:00"))
    if dt.tzinfo is None: raise ValueError("deadline must include timezone (UTC/WIB/WITA/WIT or offset)")
    return dt.astimezone(timezone.utc)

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

def enrich(p, now=None):
    q=dict(p); dl=datetime.fromisoformat(q["deadline_utc"])
    q["zones"]=fmt_zones(dl); q["countdown"]=countdown(dl,now); return q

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

def to_csv(items):
    buf=io.StringIO(); w=csv.writer(buf)
    w.writerow(["name","kind","status","priority","deadline","url","prize","tags","notes"])
    for p in items: w.writerow([("'"+p["name"] if p["name"][:1] in "=+-@" else p["name"]),p["kind"],p["status"],p["priority"],p["deadline_utc"],p.get("url",""),p.get("prize",""),",".join(p.get("tags",[])),p.get("notes","")])
    return buf.getvalue()

def from_csv(text):
    if len(text)>1_000_000: raise ValueError("import too large")
    rows=list(csv.DictReader(io.StringIO(text)))
    if len(rows)>1000: raise ValueError("max 1000 rows")
    return [validate_project({**r,"tags":r.get("tags","")}) for r in rows]

def audit_hash(prev,entry):
    return hashlib.sha256((prev+json.dumps(entry,sort_keys=True)).encode()).hexdigest()

SEED=[
 {"name":"Code Olympics Winter 2026","kind":"hackathon","status":"building","priority":"critical","deadline":"2026-12-22 01:00 WIB","url":"https://codeolympics.com/winter-2026/brief/","prize":"$300 lane gold","tags":["precision","endurance"],"notes":"lane chosen at submit"},
 {"name":"HYPE CALL Cloud9 x JetBrains","kind":"hackathon","status":"submitted","priority":"high","deadline":"2027-01-13 02:00 WIB","url":"https://devpost.com/software/hype-call","prize":"$6000 best","tags":["booth","game"],"notes":"rev190 live"},
 {"name":"Codegeist Context Brief","kind":"hackathon","status":"building","priority":"high","deadline":"2026-12-23 03:00 WIB","url":"","prize":"","tags":["jira"],"notes":"submit pending"},
 {"name":"Sentry Agent Tracing","kind":"hackathon","status":"building","priority":"normal","deadline":"2026-12-28 15:59 WIB","url":"","prize":"$1000","tags":["agent"],"notes":"dashboard screenshot pending"},
 {"name":"RUN Winter Jam","kind":"game-jam","status":"idea","priority":"normal","deadline":"2027-01-12 03:00 WIB","url":"","prize":"$20000 pool","tags":["snow"],"notes":"concept decision pending"},
]
