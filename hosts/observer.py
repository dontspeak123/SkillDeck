"""Read-only, conservative MCP presence hints. Never launch, kill or query a server.
Only retain a local executable path + the hash of its complete argument list in memory.
"""
import hashlib,json,time,tomllib
from pathlib import Path
import yaml,psutil
from windows import classify
from settings import mcp_table,ConfigPaths
from session import engine
from live import KEYS

def arguments(argv):
    return hashlib.sha256(json.dumps(argv,ensure_ascii=False,separators=(',',':')).encode()).digest()

def local_exe(s):
    if not isinstance(s,str) or not s or s.startswith(('\\','//')):return ''
    p=Path(s)
    if not p.is_absolute() or p.suffix.lower()!='.exe':return ''
    return str(p).replace('/','\\').casefold()

class Observer:
    def __init__(self,paths=None,processes=None,clock=time.monotonic,allowed=None):
        self.paths=paths or ConfigPaths.standard()
        self.processes=processes or (lambda:psutil.process_iter(['name']))
        self.clock=clock
        self.index={};self.last={};self.allowed=allowed
    def catalog(self,h):
        if self.allowed is not None and not self.allowed:return {}
        file=self.paths.primary(h)
        if not file.is_file():return {}
        meta=file.stat();sig=(meta.st_mtime_ns,meta.st_size)
        if sig[1]>2_000_000:return {}
        if self.index.get(h,(None,))[0]==sig:return self.index[h][1]
        text=file.read_text('utf-8-sig')
        doc={'DSH':yaml.safe_load,'T3':json.loads,'Codex':tomllib.loads}[h](text)
        rules={}
        for k,v in mcp_table(doc,h).items():
            if not isinstance(k,str) or not engine.KEY.fullmatch(k) or k in KEYS or not isinstance(v,dict):continue
            if self.allowed is not None and k not in self.allowed:continue
            if not v.get('enabled',True) or v.get('disabled'):continue
            if h=='T3':v=v.get('transport') or {}
            if not isinstance(v,dict):continue
            if v.get('url') or v.get('type') in ('http','sse','streamableHttp'):
                rules[k]=(None,None);continue
            program=local_exe(v.get('command'))
            argv=v.get('args',[])
            if not program or not isinstance(argv,list) or not all(isinstance(a,str) for a in argv):continue
            if Path(program).stem.lower() in ('cmd','powershell','pwsh','wscript','cscript','chatgpt','codex'):continue
            if Path(program).stem.lower() in ('python','node','pythonw') and not any(Path(a).is_absolute() and Path(a).suffix.lower() in ('.py','.js','.mjs','.cjs') for a in argv):continue
            if any(Path(a).name.lower() in ('bridge.py','idle.py') for a in argv):continue
            rules[k]=(program,arguments(argv))
        self.index[h]=(sig,rules)
        return rules
    def sample(self,h):
        now=self.clock()
        if h in self.last and now-self.last[h][0]<4.5:return self.last[h][1]
        rules=self.catalog(h);observed={};match={};names=set()
        for k,(exe,digest) in rules.items():
            if not exe:
                observed[k]=dict(status='远程登记',detail='当前配置为远程连接，未发起网络请求，在线状态未知。')
                continue
            names.add(Path(exe).name.lower());match.setdefault((exe,digest),[]).append(k)
            observed[k]=dict(status='未见实例',detail='没有核实到匹配此项的程序。权限不足、参数差异或启动器中转也会出现此状态。')
        if names:
            for p in self.processes():
                try:
                    if (p.info.get('name') or '').lower() not in names:continue
                    exe=local_exe(p.exe())
                    if not exe or not any(exe==a[0] for a in match):continue
                    argv=p.cmdline()
                    if not argv:continue
                    keys=match.get((exe,arguments(argv[1:])),[])
                    if len(keys)!=1:continue
                    key=keys[0];parent=p;owner=''
                    for _ in range(8):
                        parent=parent.parent()
                        if not parent:break
                        try:owner=classify(parent.exe())
                        except (psutil.Error,PermissionError):break
                        if owner:break
                    if owner==h:
                        observed[key]=dict(status='已运行',observed=True,detail=h+' 进程树中检测到匹配的程序及参数。仅观察，不能据此确认空闲或调用成功。')
                    elif not observed[key].get('observed'):
                        observed[key]=dict(status='检测到同服务',detail='有相同入口和参数的本机进程，未确认属于当前助手。')
                except (psutil.Error,OSError,ValueError,TypeError):continue
        self.last[h]=(now,observed)
        return observed
    def merge(self,h,states):
        try:hints=self.sample(h)
        except Exception:return states
        for k,v in hints.items():
            base=states.get(k,{})
            if base.get('managed') or base.get('live'):continue
            states[k]=dict(base,**v)
        return states
