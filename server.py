#!/usr/bin/env python3
"""Deadline Ops — Endurance dashboard. Stdlib only: python3 server.py [--port 8765]"""
import argparse, json, os, sqlite3, uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
from app_core import validate_project, filter_projects, to_csv, from_csv, audit_hash, SEED, enrich, conflicts, to_ics, TEMPLATES, apply_template, focus_strip, palette_search

DB=os.environ.get("DEADLINE_OPS_DB","deadline_ops.db")
def db():
    c=sqlite3.connect(DB); c.row_factory=sqlite3.Row
    c.execute("CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY,data TEXT,created TEXT,updated TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT,ts TEXT,action TEXT,project_id TEXT,detail TEXT,prev TEXT,hash TEXT)")
    return c
def audit(c,action,pid,detail):
    prev=c.execute("SELECT hash FROM audit ORDER BY id DESC LIMIT 1").fetchone()
    prev=prev[0] if prev else "GENESIS"
    e={"ts":datetime.now(timezone.utc).isoformat(),"action":action,"project_id":pid,"detail":detail}
    h=audit_hash(prev,e)
    c.execute("INSERT INTO audit(ts,action,project_id,detail,prev,hash) VALUES(?,?,?,?,?,?)",(e["ts"],action,pid,json.dumps(detail),prev,h))
def all_projects(c):
    return [json.loads(r[0]) for r in c.execute("SELECT data FROM projects")]
def save(c,p):
    now=datetime.now(timezone.utc).isoformat()
    c.execute("INSERT INTO projects(id,data,created,updated) VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data,updated=excluded.updated",(p["id"],json.dumps(p),now,now))

class H(BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def send_json(self,obj,code=200):
        b=json.dumps(obj).encode(); self.send_response(code)
        self.send_header("Content-Type","application/json"); self.send_header("Content-Length",str(len(b))); self.end_headers(); self.wfile.write(b)
    def body(self):
        n=int(self.headers.get("Content-Length",0))
        if n>1_000_000: raise ValueError("body too large")
        raw=self.rfile.read(n) if n else b"{}"
        return raw
    def do_GET(self):
        u=urlparse(self.path); q={k:v[0] for k,v in parse_qs(u.query).items()}
        c=db()
        try:
            STATIC={"/":"index.html","/index.html":"index.html","/sw.js":"sw.js",
                    "/manifest.webmanifest":"manifest.webmanifest","/logo.webp":"logo.webp","/favicon.png":"favicon.png",
                    "/fonts/inter-latin-wght-normal.woff2":"fonts/inter-latin-wght-normal.woff2"}
            TYPES={"index.html":"text/html; charset=utf-8","sw.js":"text/javascript",
                   "manifest.webmanifest":"application/manifest+json","logo.webp":"image/webp","favicon.png":"image/png",
                   "fonts/inter-latin-wght-normal.woff2":"font/woff2"}
            if u.path in STATIC:
                fn=STATIC[u.path]; b=open(os.path.join(os.path.dirname(__file__),fn),"rb").read()
                self.send_response(200); self.send_header("Content-Type",TYPES[fn])
                if fn=="sw.js": self.send_header("Service-Worker-Allowed","/")
                self.send_header("Content-Length",str(len(b))); self.end_headers(); self.wfile.write(b); return
            if u.path=="/api/projects":
                items=filter_projects(all_projects(c),q.get("q",""),q.get("status",""),q.get("kind",""),q.get("tag",""),q.get("urgency",""))
                return self.send_json({"projects":items,"count":len(items)})
            if u.path=="/api/stats":
                items=[enrich(p) for p in all_projects(c)]
                by=lambda k:{x:sum(1 for i in items if i[k]==x) for x in sorted({i[k] for i in items})}
                return self.send_json({"total":len(items),"by_status":by("status"),"by_kind":by("kind"),
                    "urgency":{x:sum(1 for i in items if i["countdown"]["urgency"]==x) for x in ["overdue","critical","soon","ok"]},
                    "conflicts":conflicts(all_projects(c)),"focus":focus_strip(all_projects(c)),
                    "avg_health":round(sum(i["health"] for i in items)/len(items)) if items else None,
                    "next":min(items,key=lambda i:i["deadline_utc"],default=None)})
            if u.path=="/api/audit":
                rows=[dict(r) for r in c.execute("SELECT * FROM audit ORDER BY id DESC LIMIT 200")]
                # verify chain
                allrows=[dict(r) for r in c.execute("SELECT * FROM audit ORDER BY id")]
                prev="GENESIS"; ok=True
                for r in allrows:
                    e={"ts":r["ts"],"action":r["action"],"project_id":r["project_id"],"detail":json.loads(r["detail"])}
                    if r["prev"]!=prev or audit_hash(prev,e)!=r["hash"]: ok=False; break
                    prev=r["hash"]
                return self.send_json({"audit":rows,"chain_valid":ok})
            if u.path=="/api/export.json":
                return self.send_json({"projects":all_projects(c)})
            if u.path=="/api/export.csv":
                b=to_csv(all_projects(c)).encode(); self.send_response(200)
                self.send_header("Content-Type","text/csv"); self.send_header("Content-Disposition","attachment; filename=deadlines.csv")
                self.send_header("Content-Length",str(len(b))); self.end_headers(); self.wfile.write(b); return
            if u.path=="/api/export.ics":
                b=to_ics(all_projects(c)).encode(); self.send_response(200)
                self.send_header("Content-Type","text/calendar"); self.send_header("Content-Disposition","attachment; filename=deadlines.ics")
                self.send_header("Content-Length",str(len(b))); self.end_headers(); self.wfile.write(b); return
            if u.path=="/api/focus":
                items=focus_strip(all_projects(c))
                return self.send_json({"focus":items,"count":len(items),
                    "due_24h":sum(1 for i in items if i["bucket"] in ("overdue","due-24h"))})
            if u.path=="/api/templates":
                return self.send_json({"templates":[{"key":k,**{x:t[x] for x in ("label","kind","status","priority","offset_hours","tags")}} for k,t in TEMPLATES.items()]})
            if u.path=="/api/palette":
                return self.send_json(palette_search(all_projects(c),q.get("q","")))
            if u.path=="/api/health": return self.send_json({"ok":True,"service":"deadline-ops"})
            return self.send_json({"error":"not found"},404)
        except Exception as e: return self.send_json({"error":str(e)},400)
    def do_POST(self):
        u=urlparse(self.path); c=db()
        try:
            raw=self.body()
            if u.path=="/api/seed":
                n=0
                for s in SEED:
                    p=validate_project(s); p["id"]=uuid.uuid5(uuid.NAMESPACE_URL,s["name"]).hex[:12]; save(c,p); n+=1
                audit(c,"seed","", {"count":n}); c.commit(); return self.send_json({"seeded":n})
            if u.path=="/api/import":
                data=json.loads(raw or b"{}")
                items=from_csv(data["csv"]) if "csv" in data else [validate_project(x) for x in data.get("projects",[])]
                if len(items)>1000: raise ValueError("max 1000")
                for p in items: p["id"]=uuid.uuid4().hex[:12]; save(c,p)
                audit(c,"import","",{"count":len(items)}); c.commit(); return self.send_json({"imported":len(items)})
            if u.path.startswith("/api/templates/"):
                key=u.path.rsplit("/",1)[-1]; name=(json.loads(raw or b"{}") or {}).get("name","")
                p=validate_project(apply_template(key,name=str(name)[:120])); p["id"]=uuid.uuid4().hex[:12]; save(c,p)
                audit(c,"template",p["id"],{"template":key,"name":p["name"]}); c.commit(); return self.send_json(enrich(p),201)
            if u.path=="/api/projects":
                p=validate_project(json.loads(raw)); p["id"]=uuid.uuid4().hex[:12]; save(c,p)
                audit(c,"create",p["id"],{"name":p["name"]}); c.commit(); return self.send_json(enrich(p),201)
            return self.send_json({"error":"not found"},404)
        except Exception as e: return self.send_json({"error":str(e)},400)
    def do_PUT(self):
        u=urlparse(self.path); c=db()
        try:
            pid=u.path.rsplit("/",1)[-1]
            row=c.execute("SELECT data FROM projects WHERE id=?",(pid,)).fetchone()
            if not row: return self.send_json({"error":"not found"},404)
            p=json.loads(row[0]); p.update(validate_project(json.loads(self.body()),partial=True)); save(c,p)
            audit(c,"update",pid,{"name":p["name"]}); c.commit(); return self.send_json(enrich(p))
        except Exception as e: return self.send_json({"error":str(e)},400)
    def do_DELETE(self):
        u=urlparse(self.path); c=db(); pid=u.path.rsplit("/",1)[-1]
        cur=c.execute("DELETE FROM projects WHERE id=?",(pid,))
        if not cur.rowcount: return self.send_json({"error":"not found"},404)
        audit(c,"delete",pid,{}); c.commit(); return self.send_json({"deleted":pid})

if __name__=="__main__":
    ap=argparse.ArgumentParser(); ap.add_argument("--port",type=int,default=8765); a=ap.parse_args()
    print(f"Deadline Ops http://127.0.0.1:{a.port}")
    ThreadingHTTPServer(("127.0.0.1",a.port),H).serve_forever()
