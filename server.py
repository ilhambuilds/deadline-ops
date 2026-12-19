#!/usr/bin/env python3
"""Deadline Ops — Endurance dashboard. Stdlib only: python3 server.py [--port 8765]"""
import argparse, json, os, re, sqlite3, sys, uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
from app_core import (validate_project, filter_projects, to_csv, from_csv, audit_hash,
                      sample_seed, enrich, conflicts, to_ics, TEMPLATES, apply_template,
                      focus_strip, palette_search, partition_stored, parse_announcement,
                      calendar_month, reminders, from_ics, precision_certificate,
                      sprint_line_count, freestyle_prompt, endurance_readiness,
                      verify_certificate_detail, calendar_week, assistant_answer,
                      audit_report, precision_refusal, parse_deadline,
                      conflict_count, ACTIONABLE_STATUSES)

DB = os.environ.get("DEADLINE_OPS_DB", "deadline_ops.db")
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


class HttpError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def error_status(exc):
    """Client input problems are 400; anything unexpected is a generic 500."""
    if isinstance(exc, HttpError):
        return exc.code
    if isinstance(exc, (ValueError, KeyError, TypeError)):
        return 400
    return 500


def db():
    c = sqlite3.connect(DB, timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA busy_timeout=10000")
    c.execute("PRAGMA synchronous=NORMAL")
    c.execute("PRAGMA user_version=1")
    c.execute("CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY,data TEXT,created TEXT,updated TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT,ts TEXT,action TEXT,project_id TEXT,detail TEXT,prev TEXT,hash TEXT)")
    return c


def audit(c, action, pid, detail):
    prev = c.execute("SELECT hash FROM audit ORDER BY id DESC LIMIT 1").fetchone()
    prev = prev[0] if prev else "GENESIS"
    e = {"ts": datetime.now(timezone.utc).isoformat(), "action": action,
         "project_id": pid, "detail": detail}
    h = audit_hash(prev, e)
    c.execute("INSERT INTO audit(ts,action,project_id,detail,prev,hash) VALUES(?,?,?,?,?,?)",
              (e["ts"], action, pid, json.dumps(detail), prev, h))


def load_projects(c):
    """Return (valid_projects, corrupt_count). Corrupt rows are skipped, never fatal."""
    raw = []
    corrupt = 0
    for (data,) in c.execute("SELECT data FROM projects"):
        try:
            raw.append(json.loads(data))
        except Exception:
            corrupt += 1
    valid, bad = partition_stored(raw)
    return valid, corrupt + bad


def all_projects(c):
    return load_projects(c)[0]


def save(c, p):
    now = datetime.now(timezone.utc).isoformat()
    c.execute(
        "INSERT INTO projects(id,data,created,updated) VALUES(?,?,?,?) "
        "ON CONFLICT(id) DO UPDATE SET data=excluded.data,updated=excluded.updated",
        (p["id"], json.dumps(p), now, now))


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send_json(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def fail(self, exc):
        code = error_status(exc)
        if code >= 500:
            print(f"internal error: {exc!r}", file=sys.stderr)
            return self.send_json({"error": "internal error"}, 500)
        return self.send_json({"error": str(exc)}, code)

    # --- CSRF / DNS-rebinding guards (local-only server) ---
    def guard_host(self):
        host = (self.headers.get("Host") or "").strip()
        name = host[1:host.index("]")] if host.startswith("[") and "]" in host else host.split(":")[0]
        if name.lower() not in LOCAL_HOSTS:
            raise HttpError(403, "forbidden host")
        return host

    def guard_write(self, require_json=True):
        host = self.guard_host()
        for header in ("Origin", "Referer"):
            value = self.headers.get(header)
            if value:
                origin = urlparse(value)
                if origin.scheme not in ("http", "https") or origin.netloc.lower() != host.lower():
                    raise HttpError(403, "forbidden origin")
        if require_json:
            ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if ctype != "application/json":
                raise HttpError(415, "Content-Type must be application/json")

    def body(self):
        try:
            n = int(self.headers.get("Content-Length", 0))
        except ValueError:
            raise ValueError("invalid Content-Length") from None
        if n < 0:
            raise ValueError("invalid Content-Length")
        if n > 1_000_000:
            raise HttpError(413, "body too large")
        return self.rfile.read(n) if n else b"{}"

    def json_body(self):
        try:
            return json.loads(self.body() or b"{}")
        except json.JSONDecodeError:
            raise ValueError("invalid JSON") from None

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        c = db()
        try:
            self.guard_host()
            STATIC = {"/": "index.html", "/index.html": "index.html", "/sw.js": "sw.js",
                      "/manifest.webmanifest": "manifest.webmanifest", "/logo.webp": "logo.webp",
                      "/favicon.png": "favicon.png",
                      "/fonts/inter-latin-wght-normal.woff2": "fonts/inter-latin-wght-normal.woff2"}
            TYPES = {"index.html": "text/html; charset=utf-8", "sw.js": "text/javascript",
                     "manifest.webmanifest": "application/manifest+json", "logo.webp": "image/webp",
                     "favicon.png": "image/png",
                     "fonts/inter-latin-wght-normal.woff2": "font/woff2"}
            if u.path in STATIC:
                fn = STATIC[u.path]
                with open(os.path.join(os.path.dirname(__file__), fn), "rb") as fh:
                    b = fh.read()
                self.send_response(200)
                self.send_header("Content-Type", TYPES[fn])
                if fn == "sw.js":
                    self.send_header("Service-Worker-Allowed", "/")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)
                return
            projects, corrupt = load_projects(c)
            if u.path == "/api/projects":
                items = filter_projects(projects, q.get("q", ""), q.get("status", ""),
                                        q.get("kind", ""), q.get("tag", ""), q.get("urgency", ""))
                return self.send_json({"projects": items, "count": len(items),
                                       "corrupt_skipped": corrupt})
            if u.path == "/api/stats":
                items = [enrich(p) for p in projects]
                by = lambda k: {x: sum(1 for i in items if i[k] == x)
                                for x in sorted({i[k] for i in items})}
                conf_total = conflict_count(projects)
                conf_list = conflicts(projects, limit=100)
                focus = focus_strip(projects)
                now = datetime.now(timezone.utc)
                upcoming = [i for i in items if i["status"] in ACTIONABLE_STATUSES
                            and i["countdown"]["seconds"] >= 0]
                return self.send_json({
                    "total": len(items), "corrupt_skipped": corrupt,
                    "by_status": by("status"), "by_kind": by("kind"),
                    "urgency": {x: sum(1 for i in items if i["countdown"]["urgency"] == x)
                                for x in ["overdue", "critical", "soon", "ok", "done"]},
                    "conflicts": conf_list, "conflicts_total": conf_total,
                    "conflicts_truncated": conf_total > len(conf_list),
                    "focus": focus[:100], "focus_total": len(focus),
                    "focus_truncated": len(focus) > 100,
                    "avg_health": round(sum(i["health"] for i in items) / len(items)) if items else None,
                    "next": min(upcoming, key=lambda i: i["deadline_utc"], default=None)})
            if u.path in ("/api/audit", "/api/audit/export.json"):
                allrows = [dict(r) for r in c.execute("SELECT * FROM audit ORDER BY id")]
                report = audit_report(allrows, q.get("action", ""), q.get("q", ""))
                if u.path.endswith("export.json"):
                    b = json.dumps(report, indent=2).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.send_header("Content-Disposition", "attachment; filename=deadline-ops-audit.json")
                    self.send_header("Content-Length", str(len(b)))
                    self.end_headers(); self.wfile.write(b); return
                return self.send_json(report)
            if u.path == "/api/export.json":
                return self.send_json({"projects": projects, "corrupt_skipped": corrupt})
            if u.path in ("/api/export.csv", "/api/export.ics"):
                is_csv = u.path.endswith(".csv")
                b = (to_csv(projects) if is_csv else to_ics(projects)).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/csv" if is_csv else "text/calendar")
                self.send_header("Content-Disposition",
                                 f"attachment; filename=deadlines.{'csv' if is_csv else 'ics'}")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)
                return
            if u.path == "/api/focus":
                items = focus_strip(projects)
                return self.send_json({"focus": items, "count": len(items),
                                       "corrupt_skipped": corrupt,
                                       "due_24h": sum(1 for i in items
                                                      if i["bucket"] in ("overdue", "due-24h"))})
            if u.path == "/api/templates":
                return self.send_json({"templates": [
                    {"key": k, **{x: t[x] for x in ("label", "kind", "status", "priority",
                                                    "offset_hours", "tags")}}
                    for k, t in TEMPLATES.items()]})
            if u.path == "/api/palette":
                return self.send_json(palette_search(projects, q.get("q", "")))
            if u.path == "/api/calendar":
                now = datetime.now(timezone.utc)
                if q.get("view") == "week":
                    anchor = parse_deadline(q["date"]) if q.get("date") else now
                    return self.send_json(calendar_week(projects, anchor, q.get("zone", "WIB")))
                try:
                    year = int(q.get("year", now.year)); month = int(q.get("month", now.month))
                except ValueError:
                    raise ValueError("year and month must be numbers") from None
                return self.send_json(calendar_month(
                    projects, year, month, q.get("zone", "WIB")))
            if u.path == "/api/assistant":
                return self.send_json(assistant_answer(projects, q.get("q", "")))
            if u.path == "/api/reminders":
                offs = [x for x in q.get("offsets", "").split(",") if x] or None
                items = reminders(projects, offsets=offs)
                return self.send_json({"reminders": items, "count": len(items),
                                       "due": sum(1 for r in items if r["state"] == "due")})
            if u.path == "/api/selfcheck":
                return self.send_json(selfcheck(c))
            if u.path == "/api/tools/freestyle":
                return self.send_json(freestyle_prompt(q.get("seed", ""), q.get("count", 1)))
            if u.path == "/api/tools/endurance":
                return self.send_json({**endurance_readiness(projects),
                                       "corrupt_skipped": corrupt})
            if u.path == "/api/health":
                return self.send_json({"ok": True, "service": "deadline-ops"})
            return self.send_json({"error": "not found"}, 404)
        except Exception as e:
            return self.fail(e)
        finally:
            c.close()

    def do_POST(self):
        u = urlparse(self.path)
        c = db()
        try:
            self.guard_write(require_json=True)
            c.execute("BEGIN IMMEDIATE")
            data = self.json_body()
            if u.path == "/api/seed":
                prepared = []
                for s in sample_seed():
                    p = validate_project(s)
                    p["id"] = uuid.uuid5(uuid.NAMESPACE_URL, s["name"]).hex[:12]
                    enrich(p)  # prove renderable before any commit
                    prepared.append(p)
                for p in prepared:
                    save(c, p)
                audit(c, "seed", "", {"count": len(prepared)})
                c.commit()
                return self.send_json({"seeded": len(prepared)})
            if u.path == "/api/import":
                if not isinstance(data, dict):
                    raise ValueError("import body must be object")
                if "projects" in data and not isinstance(data["projects"], list):
                    raise ValueError("projects must be a list")
                if "ics" in data:
                    raw_ids = [None] * 1000
                    items = from_ics(data["ics"])
                elif "csv" in data:
                    raw_ids = [None] * 1000
                    items = from_csv(data["csv"])
                else:
                    raw = data.get("projects", [])
                    raw_ids = []
                    for x in raw:
                        if not isinstance(x, dict):
                            raise ValueError("each imported project must be an object")
                        if "id" in x and x["id"] is not None and not isinstance(x["id"], str):
                            raise ValueError("id must be text")
                        raw_ids.append(x.get("id"))
                    items = [validate_project(x) for x in raw]
                if len(items) > 1000:
                    raise ValueError("max 1000")
                # Dedupe: re-importing the same export is a no-op, reported
                # as skipped_duplicates. A row is a duplicate when its id
                # already exists, or when every content field matches an
                # existing/earlier row (natural key). New rows keep a valid
                # exported id so export -> import round-trips identity.
                existing, _ = load_projects(c)
                seen_ids = {p["id"] for p in existing}
                def natural_key(p):
                    return json.dumps({k: p.get(k) for k in
                                       ("name", "kind", "status", "priority", "deadline_utc",
                                        "url", "prize", "notes", "owner", "tags")},
                                      sort_keys=True)
                seen_keys = {natural_key(p) for p in existing}
                fresh, skipped = [], 0
                for p, raw_id in zip(items, raw_ids):
                    enrich(p)  # all-or-nothing: validate before saving any row
                    if (raw_id and raw_id in seen_ids) or natural_key(p) in seen_keys:
                        skipped += 1
                        continue
                    if raw_id and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", raw_id):
                        p["id"] = raw_id
                    else:
                        p["id"] = uuid.uuid4().hex[:12]
                    seen_ids.add(p["id"]); seen_keys.add(natural_key(p))
                    fresh.append(p)
                for p in fresh:
                    save(c, p)
                audit(c, "import", "", {"count": len(fresh), "skipped_duplicates": skipped})
                c.commit()
                return self.send_json({"imported": len(fresh),
                                       "skipped_duplicates": skipped})
            if u.path.startswith("/api/templates/"):
                key = u.path.rsplit("/", 1)[-1]
                name = (data or {}).get("name", "") if isinstance(data, dict) else ""
                if not isinstance(name, str):
                    raise ValueError("name must be text")
                p = validate_project(apply_template(key, name=name[:120]))
                p["id"] = uuid.uuid4().hex[:12]
                out = enrich(p)
                save(c, p)
                audit(c, "template", p["id"], {"template": key, "name": p["name"]})
                c.commit()
                return self.send_json(out, 201)
            if u.path == "/api/parse-announcement":
                if not isinstance(data, dict):
                    raise ValueError("body must be object")
                ref = None
                if data.get("reference"):
                    ref = parse_deadline(data["reference"])
                if not isinstance(data.get("text", ""), str):
                    raise ValueError("text must be text")
                return self.send_json(parse_announcement(data.get("text", ""), reference=ref))
            if u.path == "/api/tools/precision":
                if not isinstance(data, dict):
                    raise ValueError("body must be object")
                if not isinstance(data.get("text", ""), str):
                    raise ValueError("text must be text")
                return self.send_json(precision_certificate(data.get("text", "")))
            if u.path == "/api/tools/precision/refusal":
                if not isinstance(data, dict):
                    raise ValueError("body must be object")
                if not isinstance(data.get("text", ""), str):
                    raise ValueError("text must be text")
                return self.send_json(precision_refusal(data.get("text", "")))
            if u.path == "/api/tools/precision/verify":
                if not isinstance(data, dict):
                    raise ValueError("body must be object")
                return self.send_json(verify_certificate_detail(data.get("certificate")))
            if u.path == "/api/tools/sprint":
                if not isinstance(data, dict):
                    raise ValueError("body must be object")
                if not isinstance(data.get("code", ""), str):
                    raise ValueError("code must be text")
                return self.send_json(sprint_line_count(
                    data.get("code", ""), data.get("limit", 300)))
            if u.path == "/api/projects":
                p = validate_project(data)
                p["id"] = uuid.uuid4().hex[:12]
                out = enrich(p)  # enrich BEFORE commit: a bad row can never be stored
                save(c, p)
                audit(c, "create", p["id"], {"name": p["name"]})
                c.commit()
                return self.send_json(out, 201)
            return self.send_json({"error": "not found"}, 404)
        except Exception as e:
            c.rollback()
            return self.fail(e)
        finally:
            c.close()

    def do_PUT(self):
        u = urlparse(self.path)
        c = db()
        try:
            self.guard_write(require_json=True)
            m = re.fullmatch(r"/api/projects/([^/]+)", u.path)
            if not m:
                return self.send_json({"error": "not found"}, 404)
            c.execute("BEGIN IMMEDIATE")
            pid = m.group(1)
            row = c.execute("SELECT data FROM projects WHERE id=?", (pid,)).fetchone()
            if not row:
                return self.send_json({"error": "not found"}, 404)
            try:
                p = json.loads(row[0])
            except Exception:
                raise ValueError("stored project is corrupt; delete it and recreate") from None
            if not isinstance(p, dict):
                raise ValueError("stored project is corrupt; delete it and recreate")
            p.update(validate_project(self.json_body(), partial=True))
            p["id"] = pid
            out = enrich(p)  # prove the merged row renders before committing it
            save(c, p)
            audit(c, "update", pid, {"name": p.get("name", "")})
            c.commit()
            return self.send_json(out)
        except Exception as e:
            c.rollback()
            return self.fail(e)
        finally:
            c.close()

    def do_DELETE(self):
        u = urlparse(self.path)
        c = db()
        try:
            self.guard_write(require_json=False)
            m = re.fullmatch(r"/api/projects/([^/]+)", u.path)
            if not m:
                c.rollback()
                return self.send_json({"error": "not found"}, 404)
            c.execute("BEGIN IMMEDIATE")
            pid = m.group(1)
            cur = c.execute("DELETE FROM projects WHERE id=?", (pid,))
            if not cur.rowcount:
                c.rollback()
                return self.send_json({"error": "not found"}, 404)
            audit(c, "delete", pid, {})
            c.commit()
            return self.send_json({"deleted": pid})
        except Exception as e:
            c.rollback()
            return self.fail(e)
        finally:
            c.close()


def selfcheck(c=None):
    """Judge-runnable proof: integrity, audit chain, parser refusal, ICS alarms."""
    own = c is None
    c = c or db()
    try:
        integrity = c.execute("PRAGMA integrity_check").fetchone()[0]
        projects, corrupt = load_projects(c)
        allrows = [dict(r) for r in c.execute("SELECT * FROM audit ORDER BY id")]
        prev, ok = "GENESIS", True
        for r in allrows:
            try:
                e = {"ts": r["ts"], "action": r["action"], "project_id": r["project_id"],
                     "detail": json.loads(r["detail"])}
            except Exception:
                ok = False; break
            if r["prev"] != prev or audit_hash(prev, e) != r["hash"]:
                ok = False; break
            prev = r["hash"]
        parsed = parse_announcement("Submissions close 21 Dec 2026 18:00 UTC")
        refused = False
        try:
            parse_announcement("deadline 22/12/2026 01:00")
        except ValueError:
            refused = True
        checks = {
            "sqlite_integrity": integrity == "ok",
            "audit_chain_valid": ok,
            "audit_anchor_entries": len(allrows),
            "audit_anchor_head": prev,
            "projects_valid": len(projects),
            "corrupt_skipped": corrupt,
            "parser_zone_conversion": parsed["zones"]["WIB"] == "2026-12-22 01:00 WIB",
            "parser_refuses_ambiguous": refused,
            "ics_has_valarm": "BEGIN:VALARM" in to_ics(projects or [
                {"id": "selfcheck", "name": "Selfcheck", "kind": "other",
                 "status": "building", "deadline_utc": parsed["deadline_utc"]}]),
            "calendar_ok": calendar_month(projects, 2026, 12)["days_in_month"] == 31,
            "reminders_ok": isinstance(reminders(projects), list),
        }
        checks["ok"] = all(checks[k] for k in (
            "sqlite_integrity", "audit_chain_valid", "parser_zone_conversion",
            "parser_refuses_ambiguous", "ics_has_valarm", "calendar_ok", "reminders_ok"))
        return checks
    finally:
        if own:
            c.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--selfcheck", action="store_true", help="run integrity/parser/audit checks and exit")
    a = ap.parse_args()
    if a.selfcheck:
        result = selfcheck()
        print(json.dumps(result, indent=2))
        raise SystemExit(0 if result["ok"] else 1)
    print(f"Deadline Ops http://127.0.0.1:{a.port}")
    ThreadingHTTPServer(("127.0.0.1", a.port), H).serve_forever()
