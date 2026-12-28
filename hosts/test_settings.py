"""Test only temporary host files. No user profile or real launch permissions."""
from pathlib import Path
import unittest,tempfile,json,tomllib,yaml
from settings import HostSettings,ConfigPaths,engine,command_for,mcp_edit,codex_skill
from manual import ManualCatalog
from session import Tasks

def yes(*args):return True
def no(*args):return False
class Scope(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory(prefix='技能管理器 测试-');self.addCleanup(td.cleanup)
        self.tmp=p=Path(td.name)
        self.cx=p/'config.toml';self.ds=p/'cordis.patch.yml';self.t3=p/'settings.json'
        self.cx.write_bytes(b'# first\n[[skills.config]]\npath="retained"\nenabled=false\n[mcp_servers.demo]\ncommand="placeholder"\nenabled = true # preserve note\n[other]\nvalue="untouched"\n[[skills.config]]\npath="also-retained"\nenabled=false\n')
        self.ds.write_text("""- id: mcp-manager
  config:
    servers:
      demo:
        transport: stdio
        command: sample
        enabled: true
        env:
          mock: fixture-value
- id: unchanged
  config:
    value: 中文
""",encoding='utf8')
        (p/'providers/demo').mkdir(parents=True)
        self.t3.write_text(json.dumps(dict(providerInstances={'sample':dict(driver='codex',enabled=True,config={'homePath':str(p/'providers/demo')})},mcpServers={'demo':dict(enabled=True,transport={'type':'stdio','command':'demo'})},other={'value':'untouched'}),indent=2),encoding='utf8')
        self.ds_skill=p/'skills'/'id-not-folder'/'SKILL.md';self.ds_skill.parent.mkdir(parents=True)
        self.ds_skill.write_bytes('---\r\nname: note-skill\r\ndescription: 中文说明\r\n---\r\n# 文件内容保留\r\n'.encode())
        self.paths=ConfigPaths(self.cx,self.ds,self.t3,(p/'skills',))
        self.db=engine.Store(p/'private')
        self.app=HostSettings(self.paths,self.db)
    def change(self,h,k,idx=0):
        p=self.app.plan(h,k,str(self.ds_skill) if h=='DSH' and k.startswith('Skill:') else None);self.assertTrue(p['items'],p['message'])
        return self.app.commit(h,p['items'][idx]['token'],yes)
    def test_three_mcp_host_scope_rollback(self):
        for h,f in [('Codex',self.cx),('DSH',self.ds),('T3',self.t3)]:
            with self.subTest(host=h):
                old=f.read_bytes()
                plan=self.app.plan(h,'MCP:demo')
                self.assertNotIn('fixture-value',str(plan));self.assertEqual(f.read_bytes(),old)
                self.assertTrue(self.app.commit(h,plan['items'][0]['token'],yes)['ok'])
                self.assertNotEqual(f.read_bytes(),old)
                if h=='Codex':self.assertIn(b'enabled = false # preserve note',f.read_bytes())
                if h=='DSH':self.assertIn(b'fixture-value',f.read_bytes())
                self.assertTrue(self.change(h,'MCP:demo')['ok'])
                self.assertEqual(old,f.read_bytes())
    def test_cancel_expiry_and_one_use(self):
        raw=self.cx.read_bytes()
        to=self.app.plan('Codex','Skill:safe')['items'][0]['token']
        self.assertFalse(self.app.commit('Codex',to,no)['ok'])
        with self.assertRaises(ValueError):self.app.commit('Codex',to,yes)
        to=self.app.plan('Codex','Skill:safe')['items'][0]['token']
        self.app.pending[to]=(0,self.app.pending[to][1])
        with self.assertRaises(ValueError):self.app.commit('Codex',to,yes)
        self.assertEqual(raw,self.cx.read_bytes())
    def test_concurrent_change_no_overwrite(self):
        t=self.app.plan('Codex','Skill:demo')['items'][0]['token']
        expected=self.cx.read_bytes()+b'\n# user edit\n';self.cx.write_bytes(expected)
        with self.assertRaises(ValueError):self.app.commit('Codex',t,yes)
        self.assertEqual(self.cx.read_bytes(),expected)
    def test_codex_split_table_and_inverse(self):
        old=self.cx.read_bytes();self.change('Codex','Skill:note-skill')
        d=tomllib.loads(self.cx.read_text('utf8'))
        self.assertEqual(d['skills']['config'][-1],dict(name='note-skill',enabled=False))
        self.assertEqual(len(d['skills']['config']),3)
        self.assertEqual(tomllib.loads(codex_skill(self.cx.read_bytes(),'note-skill',False).decode())['skills']['config'][-1]['enabled'],True)
        self.change('Codex','Skill:note-skill')
        self.assertEqual(self.cx.read_bytes(),old)
    def test_dsh_file_header_only(self):
        old=self.ds_skill.read_bytes();self.change('DSH','Skill:note-skill')
        after=self.ds_skill.read_bytes()
        self.assertEqual(after.replace(b'disable-model-invocation: true\r\n',b''),old)
        self.change('DSH','Skill:note-skill')
        self.assertEqual(self.ds_skill.read_bytes(),old)
    def test_t3_codex_new_config_rollback(self):
        new=self.tmp/'providers/demo/config.toml';self.assertFalse(new.exists())
        self.change('T3','Skill:safe')
        self.assertTrue(new.is_file())
        self.change('T3','Skill:safe');self.assertFalse(new.exists())
    def test_mcp_program_local_permit_and_registration(self):
        p=self.tmp/'test server.py';p.write_text('raise RuntimeError("must not execute on registration")',encoding='utf8')
        it=dict(id='local',sourceKind='program',path=str(p),args=['--stdio','local path'],cwd=str(self.tmp),hosts='Codex、DSH、T3')
        for h,f in [('T3',self.t3),('DSH',self.ds),('Codex',self.cx)]:
            with self.subTest(host=h):
                old=f.read_bytes()
                self.assertEqual(len(self.app.plan(h,'MCP:local')['items']),0)
                self.assertFalse(self.app.permit(h,it,no)['ok']);self.assertEqual(self.db.trusted(h,'local'),(None,None))
                self.assertTrue(self.app.permit(h,it,yes)['ok'])
                self.assertTrue(self.change(h,'MCP:local')['ok']);self.assertNotIn(b'test server.py',f.read_bytes())
                self.assertIn(b'bridge.py',f.read_bytes())
                self.change(h,'MCP:local');self.assertEqual(old,f.read_bytes())
    def test_reject_unsafe_or_duplicate(self):
        with self.assertRaises(ValueError):mcp_edit('T3',self.t3.read_bytes(),'demo','register')
        with self.assertRaises(ValueError):mcp_edit('Codex',self.cx.read_bytes(),'demo','remove')
        with self.assertRaises(ValueError):self.app.plan('Codex','MCP:../../bad')
    def test_host_mismatch(self):
        t=self.app.plan('DSH','MCP:demo')['items'][0]['token']
        with self.assertRaises(ValueError):self.app.commit('T3',t,yes)
    def test_manual_folder_import_and_dedupe(self):
        cat=ManualCatalog(self.tmp/'manual.json',[])
        cat.grant(self.ds_skill.parent.parent)
        item=cat.inspect('folder',str(self.ds_skill.parent.parent))[0]
        self.assertEqual(item['path'],str(self.ds_skill))
        item.update(key='Skill:note-skill',sourceKind='skill')
        self.assertEqual(cat.batch([item,item]),1)
        again=ManualCatalog(cat.storage,[])
        self.assertEqual(len(again.load()),1)
        self.assertEqual(again.load()[0]['label'],'note-skill')
        with self.assertRaises(ValueError):again.batch([item])
        self.assertEqual(again.load()[0]['path'],str(self.ds_skill))
    def test_rollback_will_not_touch_new_edits(self):
        self.change('Codex','Skill:note-skill')
        raw=self.cx.read_bytes()+b'# newer\n';self.cx.write_bytes(raw)
        opts=self.app.plan('Codex','Skill:note-skill')['items']
        self.assertFalse(any(x['text'].startswith('回退') for x in opts))
    def test_manual_file_config_and_dsh_id(self):
        c=ManualCatalog(self.tmp/'records.json',[self.tmp])
        self.assertEqual(c.inspect('mcp',str(self.ds))[0]['id'],'demo')
        self.assertEqual(c.inspect('mcp',str(self.cx))[0]['id'],'demo')
        self.assertEqual(c.inspect('mcp',str(self.t3))[0]['id'],'demo')
        self.assertFalse(any('fixture-value' in str(c.inspect('mcp',str(f))) for f in (self.cx,self.ds,self.t3)))
    def test_skill_review_copy_and_no_overwrite(self):
        from skill_install import Installer
        inst=Installer(self.paths)
        base=self.tmp/'manualsrc';base.mkdir();src=base/'SKILL.md'
        src.write_text('---\nname: safe-demo\ndescription: 中文用途\n---\n内容',encoding='utf-8')
        (base/'references').mkdir();(base/'references/a.txt').write_text('ref',encoding='utf8')
        (base/'other.txt').write_text('private',encoding='utf8')
        it=dict(id='safe-demo',path=str(src),hosts='Codex',sourceKind='skill')
        t=inst.plan('Codex',it)['items'][0]['token']
        self.assertFalse(inst.commit('Codex',t,no)['ok'])
        t=inst.plan('Codex',it)['items'][0]['token']
        self.assertTrue(inst.commit('Codex',t,yes)['ok'])
        saved=self.tmp/'skills/safe-demo'
        self.assertEqual((saved/'SKILL.md').read_bytes(),src.read_bytes())
        self.assertTrue((saved/'references/a.txt').exists())
        self.assertFalse((saved/'other.txt').exists())
        self.assertFalse(inst.plan('Codex',it)['items'])
    def test_skill_reject_changed_sources(self):
        from skill_install import Installer
        ins=Installer(self.paths);src=self.ds_skill
        it=dict(id='note-skill',path=str(src),hosts='Codex',sourceKind='skill')
        t=ins.plan('Codex',it)['items'][0]['token']
        src.write_text(src.read_text('utf8')+'change',encoding='utf8')
        with self.assertRaises(ValueError):ins.commit('Codex',t,yes)
        self.assertFalse((self.tmp/'skills/note-skill').exists())
    def test_dsh_compatibility_copy_only_changes_copy(self):
        from skill_install import Installer
        ins=Installer(self.paths);base=self.tmp/'manual';base.mkdir()
        src=base/'SKILL.md';old=b'---\nname: demo_name\ndescription: one\n---\nbody demo_name'
        src.write_bytes(old)
        it=dict(id='demo_name',path=str(src),hosts='DSH',sourceKind='skill')
        t=ins.plan('DSH',it)['items'][0]['token']
        self.assertTrue(ins.commit('DSH',t,yes)['ok'])
        dest=self.tmp/'skills/demo-name'
        self.assertEqual((dest/'SKILL.md').read_bytes(),old.replace(b'name: demo_name',b'name: demo-name'))
        self.assertEqual(src.read_bytes(),old)
        self.assertEqual(json.loads((dest/'.agentdeck-skill.json').read_bytes())['canonical'],'demo_name')
    def test_flat_markdown_only_copies_one_skill(self):
        from skill_install import Installer
        ins=Installer(self.paths);src=self.tmp/'memo.md'
        src.write_bytes(b'---\nname: local-note\ndescription: simple\n---\nbody')
        c=ManualCatalog(self.tmp/'manual.json',[self.tmp])
        self.assertEqual(c.inspect('skill',str(src))[0]['id'],'local-note')
        item=dict(id='local-note',path=str(src),hosts='DSH',sourceKind='skill')
        t=ins.plan('DSH',item)['items'][0]['token']
        self.assertTrue(ins.commit('DSH',t,yes)['ok'])
        self.assertEqual([v.name for v in (self.tmp/'skills/local-note').iterdir()],['SKILL.md'])
    def test_receipt_one_use(self):
        q=Tasks();self.addCleanup(q.close)
        f=q.pool.submit(lambda:(True,False,'mock'));f.result()
        t=q.track('DSH','fill',f)['job'];self.assertTrue(q.receipt(t)['filled']);self.assertFalse(q.receipt(t)['ok'])

if __name__=='__main__':unittest.main(verbosity=2)
