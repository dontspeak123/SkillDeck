"""Only fictional windows and private temp fixtures. Never send or register live agents."""
import tempfile,unittest,json,sys
from pathlib import Path
from dataclasses import replace
sys.path.insert(0,str(Path(__file__).parent))
from guard import Binding, Window, Evidence, handoff
from manual import ManualCatalog
from windows import classify
W=Window("DSH",100,22,33,("dummy",100),(0,0,500,600),91)
SAFE=Evidence(W,True,True,True,True)
class Mock:
    def __init__(self,after=SAFE,e=SAFE,valid=True):
        self.e=e;self.after=after;self.valid=valid;self.fills=0;self.sends=0;self.reads=0
    def verify(self,host):
        self.reads+=1
        return self.e if self.reads==1 else self.after
    def fill_if_unchanged(self,e,t):self.fills+=1;return self.valid
    def send_if_unchanged(self,e,t):self.sends+=1;return self.valid
class Guards(unittest.TestCase):
    def token(self):
        b=Binding();b.select("DSH");return b,b.observe(W)
    def test_classifier_exact(self):
        from unittest.mock import patch
        with patch('user_paths.exe_map',return_value={'DSH':r'c:\demo\dsh.exe','T3':r'c:\demo\t3.exe','Codex':r'c:\demo\codex.exe'}):
            self.assertEqual(classify(r"C:\demo\dsh.exe"),"DSH")
            self.assertEqual(classify(r"C:\demo\t3.exe"),"T3")
            self.assertEqual(classify(r"C:\demo\codex.exe"),"Codex")
        self.assertEqual(classify(r"C:\Fake\DeepSeek Harness.exe"),"")
    def test_send_explicit_only(self):
        b,t=self.token();d=Mock();self.assertEqual(handoff(b,d,"DSH",t,"虚构草稿",True)[:2],(True,True));self.assertEqual(d.sends,1)
        self.assertEqual(handoff(b,d,"DSH",t,"再次使用",True)[:2],(False,False))
    def test_fill_never_sends(self):
        b,t=self.token();d=Mock();self.assertEqual(handoff(b,d,"DSH",t,"虚构草稿",False)[:2],(True,False));self.assertEqual(d.sends,0)
    def test_guards(self):
        for kw in (dict(foreground=False),dict(focused_input=False),dict(empty_draft=False),dict(ime_clear=False),dict(window=replace(W,rect=(1,1,500,600))),dict(window=replace(W,focus=92)),dict(window=replace(W,minimized=True)),dict(window=replace(W,identity=("dummy",101))),dict(window=replace(W,tid=34))):
            with self.subTest(kw=kw):
                b,t=self.token();d=Mock(e=replace(SAFE,**kw));self.assertEqual(handoff(b,d,"DSH",t,"虚构",True)[:2],(False,False));self.assertEqual(d.fills,0)
    def test_after_change_keeps_draft(self):
        b,t=self.token();d=Mock(after=replace(SAFE,foreground=False));self.assertEqual(handoff(b,d,"DSH",t,"虚构",True)[:2],(True,False));self.assertEqual(d.sends,0)
    def test_expiry(self):
        now=[0];b=Binding(lambda:now[0]);b.select("DSH");t=b.observe(W);now[0]=21
        self.assertFalse(b.take("DSH",t,W))
class Manual(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix="中文目录-")
        self.root=Path(self.tmp.name);self.cat=ManualCatalog(self.root/"registry.json",[self.root])
        self.folder=self.root/"目录名不一致";self.folder.mkdir()
        self.skill=self.folder/"SKILL.md";self.skill.write_text("---\nname: demo-skill\ndescription: 中文说明\n---\nBODY_IGNORED","utf-8")
        self.item=dict(key="Skill:demo-skill",kind="Skill",id="demo-skill",label="测试",desc="",group="调研",hosts="DSH",path=str(self.skill),sourceKind="skill",args=[],cwd="",links=[])
    def tearDown(self):self.tmp.cleanup()
    def test_yaml_actual_name(self):
        a=self.cat.inspect("skill",str(self.skill));self.assertEqual(a[0]["id"],"demo-skill");self.assertEqual(a[0]["desc"],"中文说明")
        self.assertNotIn("BODY_IGNORED",str(a))
    def test_mcp_names_only(self):
        secret="fixture-private-example-value"
        for name,content in (("x.json",json.dumps({"mcpServers":{"svc-a":{"env":{"fixture":secret}},"svc-b":{"headers":{"test":secret}}}})),("x.toml",'[mcp_servers.service]\\ncommand="dummy"\\n'.replace("\\n","\n")),("x.yml","mcpServers:\n  svc-y:\n    command: dummy\n")):
            p=self.root/name;p.write_text(content,"utf-8");a=self.cat.inspect("mcp",str(p));self.assertTrue(a);self.assertNotIn(secret,str(a))
    def test_save_edit_delete_missing(self):
        self.cat.save(self.item);self.assertEqual(len(self.cat.load()),1)
        with self.assertRaises(ValueError):self.cat.save(self.item)
        self.skill.unlink()
        self.assertEqual(len(self.cat.load()),1)
        new=dict(self.item,edit=True,preserveSource=True,label="更新",args=["--unsafe"])
        self.assertEqual(self.cat.save(new)[0]["label"],"更新");self.assertEqual(self.cat.load()[0]["args"],[])
        self.assertEqual(self.cat.delete(self.item["key"]),[])
    def test_reject_unsafe(self):
        with self.assertRaises(ValueError):self.cat.save(dict(self.item,desc="api_key=x"))
        with self.assertRaises(ValueError):self.cat.save(dict(self.item,args=["--bad"]))
        with self.assertRaises(ValueError):self.cat.checked(str(self.root.parent))
if __name__=="__main__":unittest.main(verbosity=2)

