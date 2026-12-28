import concurrent.futures,io,json,os,pathlib,shutil,sys,tempfile,time,unittest
from unittest.mock import patch
P=pathlib.Path
BASE=P(__file__).resolve().parents[1]
sys.path.insert(0,str(BASE))
import engine,bridge,live,review
FAKE='''
import sys,json,time,os
count=0;init=False;ready=False
for line in sys.stdin:
 q=json.loads(line);m=q['method'];r={}
 if m=='initialize':init=True;r={'protocolVersion':'2025-06-18','capabilities':{'tools':{}},'serverInfo':{'name':'fixture','version':'1'}}
 elif m=='notifications/initialized':ready=init;continue
 elif m=='tools/list':r={'tools':[{'name':'echo','inputSchema':{'type':'object'}}]}
 elif m=='tools/call':
  if not ready:sys.exit(3)
  count+=1
  a=q['params'].get('arguments',{})
  if a.get('exit'):sys.exit(4)
  time.sleep(a.get('delay',0))
  r={'content':[{'type':'text','text':str(count)}],'structuredContent':{'pid':os.getpid(),'count':count,'test':a.get('test')}}
 print(json.dumps({'jsonrpc':'2.0','id':q['id'],'result':r}),flush=True)
'''
H="Codex";K="fixture"
class TestBridge(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(dir=BASE/"tests")
  self.root=P(self.tmp.name).resolve();self.db=engine.Store(self.root/"private")
  self.file=self.root/"fixture.py";self.file.write_text(FAKE,encoding="utf8")
  self.spec={"program":sys.executable,"args":["-I","-B",str(self.file)],"cwd":str(self.root)}
  self.sessions=[]
 def tearDown(self):
  for s in self.sessions:s.close()
  self.tmp.cleanup()
 def trust(self):
  spec,_=engine.normalize(self.spec);self.db.permit(H,K,spec,engine.fingerprint(spec))
 def sess(self):
  s=bridge.Session(self.db,H,K,idle=.5,timeout=5,tick=.08);self.sessions.append(s)
  s.handle("initialize",{"protocolVersion":"2025-06-18"});s.handle("notifications/initialized",{})
  return s
 def policy(self,p):
  with self.db.db() as db:db.execute("INSERT OR REPLACE INTO policy VALUES(?,?,?)",(H,K,p))
 def do(self,s,**kwargs):
  return s.handle("tools/call",{"name":"echo","arguments":kwargs})["structuredContent"]
 def until(self,f):
  end=time.monotonic()+6
  while time.monotonic()<end:
   if f():return
   time.sleep(.04)
  self.fail("state not reached")
 def test_untrusted_and_invalid_inputs(self):
  s=self.sess()
  with self.assertRaises(bridge.Refused):self.do(s)
  self.assertIsNone(s.child)
  for a in (["-c","print(9)"],["-I","-B",str(self.file),"--token=foo"]):
   with self.assertRaises(ValueError):engine.normalize(dict(self.spec,args=a))
 def test_lazy_idle_fresh_handshake_after_wake(self):
  self.trust();s=self.sess();self.assertIsNone(s.child)
  self.assertEqual(s.handle("tools/list",{})["tools"][0]["name"],"echo")
  self.assertEqual(self.do(s)["count"],1);first=s.child.proc
  self.until(lambda:s.phase=="休眠")
  self.assertIsNotNone(first.poll());self.assertEqual(self.do(s)["count"],1)
 def test_keep_deny_while_busy_and_reenable(self):
  self.trust();s=self.sess();self.policy("keep");self.until(lambda:s.child is not None and s.phase=="已运行")
  time.sleep(.8);self.assertIsNone(s.child.proc.poll());self.assertEqual(self.do(s)["count"],1)
  with concurrent.futures.ThreadPoolExecutor(2) as ex:
   f=ex.submit(self.do,s,delay=.9);self.until(lambda:s.phase=="处理中");self.policy("deny")
   with self.assertRaises(bridge.Refused):self.do(s)
   with self.assertRaises(bridge.Refused):f.result(5)
  self.until(lambda:s.child is None and s.phase=="禁用");self.policy("auto");self.assertEqual(self.do(s)["count"],1)
 def test_concurrent_calls_busy_survives_idle_timer(self):
  self.trust();s=self.sess()
  with concurrent.futures.ThreadPoolExecutor(3) as ex:
   out=list(ex.map(lambda i:self.do(s,delay=.65,test=i),range(3)))
  self.assertEqual([r["test"] for r in out],[0,1,2]);self.assertEqual(sorted(r["count"] for r in out),[1,2,3])
  self.assertEqual(len({r["pid"] for r in out}),1)
 def test_crash_no_replay_and_next_request_recovers(self):
  self.trust();s=self.sess()
  with self.assertRaises(bridge.ChildError):self.do(s,exit=True)
  self.assertIsNone(s.child);self.assertEqual(self.do(s)["count"],1)
 def test_fingerprint_and_revocation_fail_closed(self):
  self.trust();s=self.sess();self.file.write_text(FAKE+"\n# changed")
  with self.assertRaises(bridge.Refused):self.do(s)
  self.assertIsNone(s.child);self.db.revoke(H,K)
  with self.assertRaises(bridge.Refused):self.do(s)
 def test_public_api_policy_atomic_scope_and_no_args_in_history(self):
  self.trust();s=self.sess();self.do(s,test="fixture-marker-private")
  with patch.object(engine,"STATE",self.root/"private"),patch.object(engine,"CATALOG",self.root/"missing"),patch.object(engine,"guard",return_value=type("Empty",(),{"states":lambda self:{}})()):
   r=engine.optimize(H,{K:"keep"});self.assertTrue(r["ok"])
   self.assertFalse(engine.optimize(H,{K:"deny","bad":"invalid"})["ok"]);self.assertEqual(self.db.policy(H,K),"keep")
   self.assertEqual(self.db.policy("T3",K),"auto");self.assertNotIn("fixture-marker-private",json.dumps(engine.status(H)))
   text=(self.root/"private"/"bridge.sqlite3").read_bytes()
   self.assertNotIn(b"fixture-marker-private",text)
 def test_stdio_framing_initialize_ping_and_unsupported(self):
  s=self.sess();self.sessions.remove(s);reqs=[{"jsonrpc":"2.0","id":1,"method":"ping"},{"jsonrpc":"2.0","id":2,"method":"resources/read"}]
  out=io.BytesIO();bridge.serve(s,io.BytesIO(b"".join(map(bridge.wire,reqs))),out)
  vals=[json.loads(r) for r in out.getvalue().splitlines()]
  self.assertEqual(vals[0],{"jsonrpc":"2.0","id":1,"result":{}});self.assertEqual(vals[1]["error"]["code"],-32601)
 def test_config_preview_non_mutating(self):
  for h in ("DSH","Codex","T3"):
   self.assertIn("bridge.py",review.preview(h,K))
  self.assertEqual(self.db.trusted(H,K),(None,None))
 def test_full_host_proxy_child_stdio_chain(self):
  # Two real fixture processes: the host speaks stdio to our bridge; the bridge owns the fake service.
  self.trust()
  runner=self.root/"fixture_host_entry.py"
  runner.write_text("import sys\nfrom pathlib import Path\nsys.path.insert(0,sys.argv[1])\nimport bridge\nbridge.serve(bridge.Session(bridge.Store(sys.argv[2]),'Codex','fixture',0.3,3,0.1),sys.stdin.buffer,sys.stdout.buffer)\n",encoding="utf8")
  import subprocess
  proc=subprocess.Popen([sys.executable,"-I","-B",str(runner),str(BASE),str(self.db.root)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
  ex=concurrent.futures.ThreadPoolExecutor(1)
  def send(v):proc.stdin.write(bridge.wire({"jsonrpc":"2.0",**v}));proc.stdin.flush()
  def ask(v):
   send(v);return json.loads(ex.submit(proc.stdout.readline).result(8))
  try:
   ans=ask(dict(id=1,method="initialize",params={"protocolVersion":"2025-06-18"}))
   self.assertEqual(ans["result"]["protocolVersion"],"2025-06-18")
   send(dict(method="notifications/initialized"))
   self.assertEqual(ask(dict(id=2,method="tools/list"))["result"]["tools"][0]["name"],"echo")
   call=lambda n:ask(dict(id=n,method="tools/call",params=dict(name="echo",arguments={})))
   self.assertEqual(call(3)["result"]["structuredContent"]["count"],1)
   self.until(lambda:self.db.inventory(H)[K]["status"]=="休眠")
   self.assertEqual(ask(dict(id=4,method="tools/list"))["result"]["tools"][0]["name"],"echo")
   self.assertEqual(self.db.inventory(H)[K]["status"],"休眠")
   self.assertEqual(call(5)["result"]["structuredContent"]["count"],1)
   self.policy("deny");self.assertIn("error",call(6));self.policy("auto")
   self.assertEqual(call(7)["id"],7);proc.stdin.close();self.assertEqual(proc.wait(8),0)
  finally:
   if proc.poll() is None:proc.kill();proc.wait(3)
   ex.shutdown(wait=True);proc.stdout.close()
   if not proc.stdin.closed:proc.stdin.close()
 def test_optimization_does_not_touch_busy_or_reload_stale(self):
  self.trust();s=self.sess();s.idle=300
  self.do(s)
  with patch.object(engine,"STATE",self.db.root),patch.object(engine,"merged",return_value={}):
   self.assertTrue(engine.optimize(H,{K:'auto'})['ok'])
   self.until(lambda:s.phase=='休眠')
   self.assertTrue(engine.control(H,K,'wake')['ok'])
   self.until(lambda:s.phase=='已运行')
   with concurrent.futures.ThreadPoolExecutor(1) as ex:
    f=ex.submit(self.do,s,delay=.6);self.until(lambda:s.phase=='处理中')
    self.assertFalse(engine.control(H,K,'sleep')['ok'])
    self.assertTrue(engine.optimize(H,{K:'auto'})['ok'])
    self.assertEqual(f.result(5)['count'],1)
   time.sleep(.25);self.assertEqual(s.phase,'已运行')
   self.policy('keep');self.assertFalse(engine.control(H,K,'sleep')['ok'])
   self.policy('auto');self.assertTrue(engine.control(H,K,'sleep')['ok']);self.until(lambda:s.phase=='休眠')
   self.policy("deny");self.assertFalse(engine.control(H,K,'wake')['ok'])
 def test_panel_gate_across_hosts_without_start(self):
  with patch.object(engine,"STATE",self.db.root),patch.object(engine,"merged",return_value={}):
   self.assertTrue(engine.panel_gate("DSH",{K:True})["ok"])
   for h in engine.HOSTS:self.assertEqual(self.db.policy(h,K),"deny")
   self.assertFalse(engine.panel_gate(H,{K:'wrong'})["ok"])
   self.assertTrue(engine.panel_gate(H,{K:False})["ok"])
   for h in engine.HOSTS:
    self.assertEqual(self.db.policy(h,K),"auto")
    self.assertEqual(self.db.trusted(h,K),(None,None))
 def test_retire_manual_source(self):
  self.trust()
  with patch.object(engine,"STATE",self.db.root):
   self.assertTrue(engine.invalidate_manual(H,K)["ok"])
  self.assertEqual(self.db.trusted(H,K),(None,None))
class TestGuard(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(dir=BASE/"tests");base=P(self.tmp.name).resolve();self.base=base
  self.state=base/"guard-state";self.state.mkdir();(base/"idle.py").touch()
  self.rule=base/"rules.json";self.write(self.rule,{"modes":{},"limit":90})
  for k in live.KEYS:(base/(k+".json")).touch()
  self.g=live.Guard(base,self.rule,probe=lambda r:r.get("started")==1234)
  self.rec()
 def tearDown(self):self.tmp.cleanup()
 def write(self,p,d):p.write_text(json.dumps(d),encoding="utf8")
 def rec(self,**kw):self.write(self.state/"p913.json",dict(dict(key="graphify",status="idle",manager=1,pid=913,started=1234),**kw))
 def test_preview_apply_once_rollback_and_readback(self):
  r=self.g.preview(H,{"graphify":"deny","unknown":"keep"})
  self.assertTrue(r["token"]);self.assertEqual(len(r["skipped"]),1);f=self.state/"app-graphify.json";self.assertFalse(f.exists())
  self.assertFalse(self.g.execute(H,r["token"],False)["ok"])
  a=self.g.execute(H,r["token"],True);self.assertTrue(a["ok"]);self.assertTrue(json.loads(f.read_bytes())["disabled"])
  self.assertFalse(self.g.execute(H,r["token"],True)["ok"]);self.assertEqual(self.g.states()["graphify"]["status"],"禁用")
  undo=self.g.execute(H,a["token"],True,True);self.assertTrue(undo["ok"]);self.assertFalse(f.exists())
 def test_busy_held_legacy_disabled_protected_and_unmanaged_skipped(self):
  for kw in ({"status":"busy"},{"status":"held"},{"status":"closing"},{"manager":0},{"started":0}):
   self.rec(**kw);self.assertFalse(self.g.preview(H,{"graphify":"deny"})["token"])
  self.rec();f=self.state/"app-graphify.json"
  for d in ({"disabled":True},{"keep":True}):
   self.write(f,d);self.assertFalse(self.g.preview(H,{"graphify":"auto"})["token"])
  f.unlink();self.write(self.rule,{"modes":{"mcp-graphify":{"mode":"keep"}},"limit":90})
  self.assertFalse(self.g.preview(H,{"graphify":"deny"})["token"])
  self.assertEqual(self.g.states()["skillspector"]["status"],"未接管")
 def test_release_only_own_unchanged_keep_and_deny_after_reopen(self):
  saved=self.base/'panel-state.json';self.rec(status='sleep')
  def app():return live.Guard(self.base,self.rule,probe=lambda r:r.get("started")==1234,receipts=saved)
  g=app()
  def change(p):
   token=g.preview(H,{"graphify":p})["token"];self.assertTrue(token)
   out=g.execute(H,token,True);self.assertTrue(out['ok'])
   return json.loads((self.state/'app-graphify.json').read_bytes())
  self.assertGreater(change('keep')['at'],0)
  g=app();self.assertTrue(change('deny')['disabled'])
  g=app();self.assertFalse(change('auto')['disabled'])
  self.write(self.state/'app-graphify.json',{'keep':True,'auto':True,'at':7})
  self.assertFalse(app().preview(H,{"graphify":'auto'})["token"])
 def test_changed_after_preview_or_rollback_guarded(self):
  t=self.g.preview(H,{"graphify":"keep"})["token"];self.rec(status="busy")
  self.assertFalse(self.g.execute(H,t,True)["ok"]);self.rec()
  a=self.g.execute(H,self.g.preview(H,{"graphify":"keep"})["token"],True);self.assertTrue(a["ok"])
  f=self.state/"app-graphify.json";self.write(f,{"keep":True,"at":456})
  self.assertFalse(self.g.execute(H,a["token"],True,True)["ok"]);self.assertEqual(json.loads(f.read_bytes())["at"],456)
if __name__=="__main__":unittest.main(verbosity=2)
