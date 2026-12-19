#!/usr/bin/env python3
"""Crash-recovery soak: concurrent writes, kill -9 mid-flight, restart, verify.

Usage: python3 scripts/soak.py [--seconds 10] [--workers 8] [--cycles 1] [--quick]
Prints measured JSON only (no invented numbers). Stdlib only.
"""
import argparse, json, os, signal, socket, sqlite3, subprocess, sys, tempfile, threading, time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def req(port, method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method=method,
                               headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=10) as resp:
        return resp.status, json.loads(resp.read() or b"{}")

def start(port, dbpath):
    env = {**os.environ, "DEADLINE_OPS_DB": dbpath}
    p = subprocess.Popen([sys.executable, os.path.join(ROOT, "server.py"), "--port", str(port)],
                         cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        if p.poll() is not None:
            # Our server died (e.g. port already in use). Never silently
            # soak somebody else's server on that port: counts would mix
            # two databases and the verdict would be meaningless.
            raise RuntimeError(f"server exited early (code {p.returncode}); port {port} may be in use")
        try:
            req(port, "GET", "/api/health")
            if p.poll() is None:
                return p
        except Exception:
            time.sleep(0.05)
    p.kill(); raise RuntimeError("server did not start")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=10)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--port", type=int, default=18777,
                    help="0 = pick a free port (avoids collisions)")
    ap.add_argument("--cycles", type=int, default=1,
                    help="kill -9 + restart cycles (load runs --seconds per cycle)")
    ap.add_argument("--quick", action="store_true", help="2s / 4 workers (test mode)")
    a = ap.parse_args()
    if a.cycles < 1:
        ap.error("--cycles must be at least 1")
    if a.port == 0:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            a.port = sock.getsockname()[1]
    seconds = 2 if a.quick else a.seconds
    workers = 4 if a.quick else a.workers
    tmp = tempfile.mkdtemp(prefix="deadline-ops-soak-")
    dbpath = os.path.join(tmp, "soak.db")
    stats = {"created": 0, "reads": 0, "errors": 0}
    lock = threading.Lock()
    t0 = time.time()
    proc2 = None
    for cycle in range(a.cycles):
        stop = threading.Event()
        proc = start(a.port, dbpath)
        def worker(n, cycle=cycle, stop=stop):
            i = 0
            while not stop.is_set():
                try:
                    req(a.port, "POST", "/api/projects",
                        {"name": f"soak-{cycle}-{n}-{i}", "kind": "hackathon", "status": "building",
                         "priority": "normal", "deadline": "2027-01-01 00:00 UTC", "tags": ["soak"]})
                    with lock: stats["created"] += 1
                    req(a.port, "GET", "/api/stats")
                    with lock: stats["reads"] += 1
                except Exception:
                    with lock: stats["errors"] += 1
                    time.sleep(0.05)
                i += 1
        threads = [threading.Thread(target=worker, args=(n,), daemon=True) for n in range(workers)]
        for t in threads: t.start()
        time.sleep(seconds)
        proc.send_signal(signal.SIGKILL)  # crash mid-write, no graceful shutdown
        proc.wait(timeout=10)
        stop.set()
        for t in threads: t.join(timeout=5)
        # Restart on the same database after every kill; the last restart
        # stays up for the verification below.
        proc2 = start(a.port, dbpath)
        if cycle < a.cycles - 1:
            proc2.terminate(); proc2.wait(timeout=10)
    try:
        _, audit = req(a.port, "GET", "/api/audit")
        _, projects = req(a.port, "GET", "/api/projects")
        _, check = req(a.port, "GET", "/api/selfcheck")
    finally:
        proc2.terminate(); proc2.wait(timeout=10)
    conn = sqlite3.connect(dbpath)
    integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    journal = conn.execute("PRAGMA journal_mode").fetchone()[0]
    conn.close()
    result = {"seconds": round(time.time() - t0, 2), "workers": workers,
              "cycles": a.cycles, "kills": a.cycles, **stats,
              "projects_after_restart": projects["count"], "corrupt_skipped": projects["corrupt_skipped"],
              "audit_chain_valid": audit["chain_valid"], "audit_entries": audit["anchor"]["entries"],
              "sqlite_integrity": integrity, "journal_mode": journal, "selfcheck_ok": check["ok"]}
    # Every client-counted create must survive the kill cycles. >= (not ==)
    # because a create can commit server-side while its response is lost to
    # the SIGKILL, so survivors may exceed the client count, never trail it.
    result["created_survived"] = projects["count"] >= stats["created"]
    result["ok"] = (integrity == "ok" and audit["chain_valid"] and check["ok"]
                    and projects["corrupt_skipped"] == 0 and stats["created"] > 0
                    and result["created_survived"])
    print(json.dumps(result, indent=2))
    return 0 if result["ok"] else 1

if __name__ == "__main__":
    raise SystemExit(main())
