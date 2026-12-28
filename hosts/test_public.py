"""Release isolation and manual workflow; temporary source and registry only."""
from pathlib import Path
import unittest,tempfile,json,sys
from unittest.mock import patch
ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'hosts'))
import user_paths,register
from settings import ConfigPaths
from manual import ManualCatalog
from windows import classify
class Public(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.tmp=Path(t.name).resolve()
        patcher=patch.object(user_paths,'FILE',self.tmp/'explicit.json');patcher.start();self.addCleanup(patcher.stop)
    def test_empty_default_no_discovery(self):
        self.assertEqual(user_paths.load(),{})
        self.assertEqual(user_paths.exe_map(),{})
        self.assertEqual(classify(r'C:\\Shared\\codex.exe'),'')
        self.assertFalse(ConfigPaths.standard().cx.exists())
        self.assertEqual(ConfigPaths.standard().dsh_roots,())
    def test_explicit_config_selected(self):
        exe=self.tmp/'demo.exe';exe.write_bytes(b'fixture')
        conf=self.tmp/'demo.toml';conf.write_text('# fixture','utf8')
        user_paths.save('Codex',{'exe':str(exe),'config':str(conf)})
        self.assertEqual(ConfigPaths.standard().cx,conf)
        self.assertEqual(classify(str(exe)),'Codex')
        user_paths.save('T3',{'exe':str(exe)})
        self.assertEqual(classify(str(exe)),'')
    def test_manual_metadata_preview_and_registration(self):
        f=self.tmp/'one.md';f.write_text('---\nname: demo-note\ndescription: 说明\n---\nFIXTURE BODY','utf8')
        reg=ManualCatalog(self.tmp/'manual.json',[])
        rows=register.prepare(reg,'skill',str(f));summary=register.public(rows)
        self.assertEqual(summary[0]['id'],'demo-note')
        self.assertNotIn('FIXTURE BODY',str(summary));self.assertNotIn(str(f),str(summary))
        self.assertFalse(reg.storage.exists())
        self.assertTrue(register.register(reg,rows,'demo-note','skill','示例','学习','Codex')['registeredOnly'])
        self.assertEqual(reg.load()[0]['id'],'demo-note')
        with self.assertRaises(ValueError):register.register(reg,rows,'demo-note','skill','示例','学习','Codex')
    def test_mcp_config_only_names(self):
        f=self.tmp/'one.json';f.write_text(json.dumps({'mcpServers':{'demo':{'env':{'x':'sample-private-secret-value'},'command':'never-run'}}}),encoding='utf8')
        reg=ManualCatalog(self.tmp/'manual.json',[])
        rows=register.prepare(reg,'mcp',str(f));summary=register.public(rows)
        self.assertEqual(summary[0]['id'],'demo');self.assertNotIn('sample-private-secret-value',str(summary))
        self.assertNotIn('never-run',str(summary))
    def test_file_grant_required(self):
        f=self.tmp/'one.md';f.write_text('---\nname: test\ndescription: demo\n---','utf8')
        reg=ManualCatalog(self.tmp/'manual.json',[])
        with self.assertRaises(ValueError):reg.inspect('skill',str(f))
if __name__=='__main__':unittest.main(verbosity=2)
