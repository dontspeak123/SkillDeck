"""Isolated public-edition regression. Never tests real host messages, config or API."""
import os,sys,pathlib,subprocess,tempfile,shutil,re
ROOT=pathlib.Path(__file__).resolve().parent
PY=pathlib.Path(sys.executable).with_name('python.exe')
def main():
    total=0;failed=[]
    with tempfile.TemporaryDirectory(prefix='SkillDeck-verification-') as td:
        stage=pathlib.Path(td)/'app'
        shutil.copytree(ROOT,stage,ignore=shutil.ignore_patterns('var','web-storage','web-cache','host-paths.json','manual-items.json','panel.lock','__pycache__','.venv'))
        tasks=[('node',['node','--test','--test-reporter=tap','dots-mvp/test_core.js'],'node')]
        for file in ['test_hosts','test_native','test_settings','test_observer','test_public']:
            tasks.append((file,[str(PY),'-B','-X','utf8','hosts/'+file+'.py','-q'],'python'))
        tasks.extend([('runtime',[str(PY),'-I','-B','-X','utf8','runtime/tests/test_runtime.py','-q'],'python'),
            ('Qt desktop',[str(PY),'-I','-B','-X','utf8','hosts/test_desktop.py'],'desktop'),
            ('launcher',[str(PY),'-I','-B','-X','utf8','hosts/launch.pyw','--self-test'],'single')])
        for title,args,kind in tasks:
            try:
                r=subprocess.run(args,cwd=stage,stdin=subprocess.DEVNULL,capture_output=True,encoding='utf8',errors='replace',timeout=100,env=dict(os.environ,PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1'))
                out=r.stdout+r.stderr
                n=len(re.findall(r'^ok \d+ - ',out,re.M)) if kind=='node' else int(re.search(r'Ran (\d+) tests?',out)[1]) if kind=='python' and re.search(r'Ran (\d+) tests?',out) else len(re.findall(r'^PASS ',out,re.M)) if kind=='desktop' else 1
                if r.returncode or not n:
                    failed.append(title);print('FAIL',title,r.returncode,out[-1700:],flush=True)
                else:total+=n;print('PASS',title,n,flush=True)
            except (OSError,subprocess.TimeoutExpired) as e:failed.append(title);print('BLOCKED',title,type(e).__name__,flush=True)
    print('TOTAL',total,'FAILURES',failed)
    return bool(failed)
if __name__=='__main__':sys.exit(main())
