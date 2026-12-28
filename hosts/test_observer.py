"""Temporary, synthetic local process metadata only."""
import sys,json,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from observer import Observer
from settings import ConfigPaths
class Process:
    def __init__(self,p,args,owner=None):
        self.p=p;self.args=args;self.pp=owner;self.info=dict(name=Path(p).name)
    def exe(self):return self.p
    def cmdline(self):return [self.p,*self.args]
    def parent(self):return self.pp
class Observation(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);p=Path(tmp.name)
        self.config=p/'settings.json';self.paths=ConfigPaths(p/'c',p/'d',self.config,())
        self.exe=str(p/'python.exe');self.args=[str(p/'fixture.py'),'--flag','secret-must-not-be-shared']
        from unittest.mock import patch
        mock=patch('user_paths.exe_map',return_value={'T3':r'c:\demo\t3.exe'});mock.start();self.addCleanup(mock.stop)
        self.par=Process(r'C:\demo\t3.exe',[])
        self.entry=dict(enabled=True,transport=dict(command=self.exe,args=self.args,type='stdio'))
        self.write({'sample':self.entry})
    def write(self,cfg):self.config.write_text(json.dumps({'mcpServers':cfg}),'utf8')
    def obs(self,*ps):return Observer(self.paths,lambda:ps)
    def test_owner_and_no_private_args(self):
        o=self.obs(Process(self.exe,self.args,self.par));r=o.sample('T3')
        self.assertTrue(r['sample']['observed']);self.assertNotIn(self.args[-1],str(r)+str(o.index))
        self.assertNotIn(self.exe,str(r))
    def test_ambiguity_does_not_claim_running(self):
        r=self.obs(Process(self.exe,self.args)).sample('T3')
        self.assertEqual(r['sample']['status'],'检测到同服务')
        self.write({'s1':self.entry,'s2':self.entry})
        r=self.obs(Process(self.exe,self.args,self.par)).sample('T3')
        self.assertFalse(any(v.get('observed') for v in r.values()))
    def test_mismatch_and_managed_precedence(self):
        r=self.obs(Process(self.exe,['different'],self.par)).sample('T3')
        self.assertEqual(r['sample']['status'],'未见实例')
        r=self.obs(Process(self.exe,self.args,self.par)).merge('T3',{'sample':dict(status='休眠',managed=True)})
        self.assertEqual(r['sample']['status'],'休眠')
    def test_remote_disabled_and_unrecognized(self):
        self.write({'sample':dict(self.entry,enabled=False),'remote':dict(transport={'type':'http','url':'https://example.invalid'}),'bare':dict(transport={'command':'python.exe'})})
        r=self.obs().sample('T3')
        self.assertEqual(list(r),['remote']);self.assertNotIn('example.invalid',str(r))
if __name__=='__main__':unittest.main(verbosity=2)
