import json, os, sys, threading, unittest, urllib.request, urllib.error
sys.path.insert(0,'.')
os.environ["DEADLINE_OPS_DB"]="/tmp/deadline_ops_test.db"
for _suffix in ("","-wal","-shm"):
 if os.path.exists("/tmp/deadline_ops_test.db"+_suffix): os.remove("/tmp/deadline_ops_test.db"+_suffix)
import server
from http.server import ThreadingHTTPServer
srv=ThreadingHTTPServer(("127.0.0.1",0),server.H); port=srv.server_address[1]
threading.Thread(target=srv.serve_forever,daemon=True).start()
def req(path,method="GET",data=None):
 r=urllib.request.Request(f"http://127.0.0.1:{port}"+path,method=method,
  data=json.dumps(data).encode() if data is not None else None,headers={"Content-Type":"application/json"})
 try:
  with urllib.request.urlopen(r) as resp: return resp.status,json.loads(resp.read() or b"{}")
 except urllib.error.HTTPError as e: return e.code,json.loads(e.read() or b"{}")
class API(unittest.TestCase):
 def test_health(self): self.assertEqual(req("/api/health")[1]["ok"],True)
 def test_seed_and_list(self):
  self.assertEqual(req("/api/seed","POST",{})[1]["seeded"],4)
  s,j=req("/api/projects"); self.assertGreaterEqual(j["count"],4)
 def test_filter_api(self):
  s,j=req("/api/projects?status=building"); self.assertTrue(all(p["status"]=="building" for p in j["projects"]))
 def test_create_update_delete(self):
  s,p=req("/api/projects","POST",{"name":"Temp","deadline":"2027-01-01 00:00 WIB"}); self.assertEqual(s,201)
  s,p2=req("/api/projects/"+p["id"],"PUT",{"status":"submitted"}); self.assertEqual(p2["status"],"submitted")
  s,j=req("/api/projects/"+p["id"],"DELETE"); self.assertEqual(j["deleted"],p["id"])
 def test_bad_create_400(self):
  s,j=req("/api/projects","POST",{"name":"Bad","deadline":"2027-01-01"}); self.assertEqual(s,400)
 def test_stats(self):
  s,j=req("/api/stats"); self.assertIn("by_status",j); self.assertIn("next",j)
 def test_audit_chain(self):
  req("/api/seed","POST",{}); s,j=req("/api/audit"); self.assertTrue(j["chain_valid"]); self.assertGreater(len(j["audit"]),0)
 def test_export_import_json(self):
  s,j=req("/api/export.json"); n=len(j["projects"])
  s,j2=req("/api/import","POST",{"projects":[{"name":"Imported","deadline":"2027-02-01 09:00 WITA"}]})
  self.assertEqual(j2["imported"],1)
 def test_import_csv(self):
  s,j=req("/api/import","POST",{"csv":"name,kind,status,priority,deadline,url,prize,tags,notes\nCSV One,bounty,idea,low,2027-03-01 09:00 WIT,,,x,\n"})
  self.assertEqual(j["imported"],1)
 def test_404(self): self.assertEqual(req("/nope")[0],404)
if __name__=="__main__": unittest.main()
