"""Host-facing API. Does not import host settings or probe ports/processes."""
import hashlib
import json
import os
import re
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

HOSTS = ("Codex", "DSH", "T3")
POLICIES = ("auto", "keep", "deny")
ROOT = Path(__file__).resolve().parent
STATE = ROOT / "var"                        # override in fixture objects only
CATALOG = ROOT / "catalog-empty.md"
KEY = re.compile(r"[a-zA-Z0-9_\-.\u3400-\u9fff]{1,100}\Z")
SCHEMA = """
CREATE TABLE IF NOT EXISTS policy(h TEXT,k TEXT,p TEXT,PRIMARY KEY(h,k));
CREATE TABLE IF NOT EXISTS trusted(h TEXT,k TEXT,spec TEXT,pin TEXT,PRIMARY KEY(h,k));
CREATE TABLE IF NOT EXISTS lease(h TEXT,k TEXT,session TEXT PRIMARY KEY,phase TEXT,at REAL);
CREATE TABLE IF NOT EXISTS requests(session TEXT PRIMARY KEY,action TEXT,at REAL);
CREATE INDEX IF NOT EXISTS live ON lease(h,k,at);
CREATE TABLE IF NOT EXISTS event(id INTEGER PRIMARY KEY,h TEXT,k TEXT,at REAL,code TEXT);
"""

def ident(h,k=None):
    if h not in HOSTS or (k is not None and (not isinstance(k,str) or not KEY.fullmatch(k))):
        raise ValueError("宿主或 MCP 标识无效")

class Store:
    def __init__(self, root=None):
        self.root=Path(root) if root is not None else STATE
        self.root.mkdir(mode=0o700,parents=True,exist_ok=True)
        self.file=self.root/"bridge.sqlite3"
        with self.db() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def db(self):
        con=sqlite3.connect(self.file,timeout=2)
        try:
            with con: yield con
        finally: con.close()

    def policy(self,h,k):
        with self.db() as db: row=db.execute("SELECT p FROM policy WHERE h=? AND k=?",(h,k)).fetchone()
        return row[0] if row else "auto"

    def trusted(self,h,k):
        with self.db() as db: row=db.execute("SELECT spec,pin FROM trusted WHERE h=? AND k=?",(h,k)).fetchone()
        return (json.loads(row[0]),row[1]) if row else (None,None)

    def permit(self,h,k,spec,pin):
        ident(h,k)
        if fingerprint(spec)!=pin: raise ValueError("文件或参数有变化，请重新审阅")
        with self.db() as db: db.execute("INSERT OR REPLACE INTO trusted VALUES(?,?,?,?)",(h,k,json.dumps(spec),pin))

    def revoke(self,h,k):
        ident(h,k)
        with self.db() as db:
            db.execute("DELETE FROM trusted WHERE h=? AND k=?",(h,k))
            db.execute("INSERT OR REPLACE INTO policy VALUES(?,?,?)",(h,k,"deny"))

    def heartbeat(self,h,k,session,phase):
        now=time.time()
        with self.db() as db:
            db.execute("DELETE FROM lease WHERE at<?",(now-120,))
            db.execute("INSERT OR REPLACE INTO lease VALUES(?,?,?,?,?)",(h,k,session,phase,now))

    def leave(self,session):
        with self.db() as db:
            db.execute("DELETE FROM lease WHERE session=?",(session,))
            db.execute("DELETE FROM requests WHERE session=?",(session,))
    def request(self,h,k,action,con=None):
        ident(h,k)
        if action not in ('sleep','wake'):raise ValueError('操作无效。')
        if con is None:
            with self.db() as db:return self.request(h,k,action,db)
        now=time.time()
        con.execute("DELETE FROM requests WHERE at<?",(now-10,))
        row=con.execute("SELECT p FROM policy WHERE h=? AND k=?",(h,k)).fetchone()
        if row and (row[0]=='deny' or (row[0]=='keep' and action=='sleep')):return 0
        phases=('休眠','按需') if action=='wake' else ('已运行','已唤醒')
        sessions=con.execute("""SELECT session FROM lease WHERE h=? AND k=? AND phase IN (?,?) AND at>?
                    AND EXISTS (SELECT 1 FROM trusted WHERE h=? AND k=?)""",(h,k,*phases,now-8,h,k)).fetchall()
        con.executemany("INSERT OR REPLACE INTO requests VALUES(?,?,?)",[(sid,action,now) for sid, in sessions])
        return len(sessions)
    def take_request(self,session):
        with self.db() as db:
            row=db.execute("SELECT action,at FROM requests WHERE session=?",(session,)).fetchone()
            if row:db.execute("DELETE FROM requests WHERE session=?",(session,))
        return row if row and 0<=time.time()-row[1]<8 else (None,0)

    def log(self,h,k,code):
        if code not in ("wake","idle","call","list","deny","error","stop","handshake"): return
        with self.db() as db:
            db.execute("INSERT INTO event(h,k,at,code) VALUES(?,?,?,?)",(h,k,time.time(),code))
            db.execute("DELETE FROM event WHERE id <= (SELECT COALESCE(MAX(id),0)-400 FROM event)")

    def inventory(self,h):
        # Catalog is an offline hint only; never read raw host credentials/configs here.
        hints={}
        try:
            for row in CATALOG.read_text(encoding="utf-8-sig").splitlines():
                c=[v.strip() for v in row.strip("|").split("|")]
                if len(c)>=6 and c[0]=="MCP" and KEY.fullmatch(c[1]) and h in c[-1]:
                    hints[c[1]]="目录记录可能覆盖此端；运行及宿主配置未核验"
        except OSError: pass
        with self.db() as db:
            ps=dict(db.execute("SELECT k,p FROM policy WHERE h=?",(h,)))
            approved={k for k, in db.execute("SELECT k FROM trusted WHERE h=?",(h,))}
            live={}
            for k,ph in db.execute("SELECT k,phase FROM lease WHERE h=? AND at>?",(h,time.time()-8)):
                live.setdefault(k,[]).append(ph)
            recent={}
            for k,t,c in db.execute("SELECT k,at,code FROM event WHERE h=? ORDER BY id",(h,)):
                recent[k]=time.strftime("%H:%M:%S",time.localtime(t))+" "+c
        result={}
        for k in sorted(set(hints)|set(ps)|approved|set(live)|set(recent)):
            p=ps.get(k,"auto"); phases=live.get(k,[])
            if phases:
                state=next((s for s in ("处理中","启动中","已唤醒","已运行","故障","禁用","休眠","按需") if s in phases),"未知")
                d=f"{len(phases)} 个 stdio 桥会话有新鲜心跳；仅管理其直接子进程"
            elif k in approved: state,d="未接管","已本地审阅；目前没有新鲜桥心跳"
            elif k in hints: state,d="外部管理",hints[k]
            else: state,d="未配置","项目内无已批准启动项，无法判断外部实例"
            result[k]={"managed":k in approved and bool(phases),"status":state,"detail":f"期望 {p}。{d}。最近事件 {recent.get(k,'无')}","policy":p}
        return result

def failure(message):
    return {"ok":False,"message":message,"states":{}}

def guard():
    if __package__:
        from .live import current_guard
    else:
        from live import current_guard
    return current_guard()

def live_preview(host,policies):
    return guard().preview(host,policies)

def invalidate_manual(host,service):
    """Optional host callback after deleting/changing an MCP source. Never grants trust."""
    try:
        ident(host,service);st=Store()
        with st.db() as db:
            db.execute("DELETE FROM trusted WHERE h=? AND k=?",(host,service))
        return {"ok":True,"message":"旧启动授权已撤销；须从本机终端重新审阅。","states":{}}
    except (ValueError,OSError,sqlite3.Error):
        return failure("未能撤销，须在本机终端复核旧授权")

def live_apply(host,token,confirmed=False):
    return guard().execute(host,token,confirmed)

def live_rollback(host,token,confirmed=False):
    return guard().execute(host,token,confirmed,reverse=True)

def merged(st,host):
    states=st.inventory(host)
    for k,v in guard().states().items():
        own=states.get(k)
        if own:
            own["live"]=v
            if own["status"] in ("外部管理","未配置","未接管"):
                own["detail"]+="。"+v["detail"]
                if v["status"]!="未接管":own["status"]="共享代理："+v["status"]
        else:states[k]={"status":v["status"],"detail":v["detail"],"live":v}
    return states

def status(host):
    try:
        ident(host);return {"ok":True,"message":"已读本项目心跳及手动登记的兼容工作台；缺少心跳不等于进程已停止。","states":merged(Store(),host)}
    except (ValueError,OSError,sqlite3.Error):return failure("宿主无效或项目状态不可读")

def panel_gate(host,flags):
    """Panel bans are global across this project's bridges. External hosts are separate."""
    try:
        ident(host)
        if not isinstance(flags,dict) or not 1<=len(flags)<=512:raise ValueError()
        for k,b in flags.items():
            ident(host,k)
            if type(b) is not bool:raise ValueError()
        st=Store()
        with st.db() as db:
            for k,b in flags.items():
                if b:db.executemany('INSERT OR REPLACE INTO policy VALUES(?,?,"deny")',[(h,k) for h in HOSTS])
                else:db.execute('UPDATE policy SET p="auto" WHERE k=? AND p="deny"',(k,))
        return dict(ok=True,message="已更新三个助手的本地代理禁用状态。独立配置与共享工作台需单独确认。",states=merged(st,host))
    except (ValueError,OSError,sqlite3.Error):
        return failure('本地代理策略未保存，请重试并核对运行状态。')

def control(host,service,action):
    try:
        ident(host,service)
        st=Store()
        n=st.request(host,service,action)
        if not n:return failure('当前没有可操作的本地代理会话。运行中、常驻、未接管或已禁用的项目不会强制退出。')
        return dict(ok=True,message='已向 '+str(n)+' 个本地会话提出'+('休眠' if action=='sleep' else '唤醒')+'请求。请看实际状态。')
    except (ValueError,OSError,sqlite3.Error):return failure('操作未执行，请核对本机代理。')

def optimize(host,policies):
    try:
        ident(host)
        if not isinstance(policies,dict) or len(policies)>512: raise ValueError()
        for k,p in policies.items():
            ident(host,k)
            if p not in POLICIES: raise ValueError()
        st=Store()
        with st.db() as db:
            db.executemany("INSERT OR REPLACE INTO policy VALUES(?,?,?)",[(host,k,p) for k,p in policies.items()])
            count=sum(st.request(host,k,'sleep',db) for k,p in policies.items() if p=='auto')
        return {"ok":True,"message":f"已保存本地策略，已向 {count} 个空闲会话请求休眠。工作台联动需另行确认。","states":merged(st,host)}
    except (ValueError,OSError,sqlite3.Error):return failure("策略无效或项目私有状态写入失败")

def local_path(s,folder=False):
    if not isinstance(s,str) or not s or s.startswith(("//","\\\\")) or not Path(s).is_absolute():raise ValueError("需要绝对本地路径")
    path=Path(s).resolve(strict=True)
    if str(path).startswith(("//","\\\\")) or not (path.is_dir() if folder else path.is_file()):raise ValueError("路径不可用")
    return path

def normalize(spec):
    if not isinstance(spec,dict) or set(spec)!={"program","args","cwd"}:raise ValueError("仅接受 program、args、cwd")
    exe=local_path(spec["program"]); cwd=local_path(spec["cwd"],True)
    argv=spec["args"]
    if not isinstance(argv,list) or len(argv)>64:raise ValueError("参数必须为字符串数组")
    # Intentionally permit only reviewed isolated Python scripts, Node scripts, or
    # Windows executables explicitly named as an MCP server. No shell/URL/inline code.
    if any(not isinstance(a,str) or len(a)>2048 or re.search(r"[\x00-\x1f]|://|(?:token|password|passwd|api[_-]?key|authorization|bearer|secret|credential|sk-[A-Za-z0-9])",a,re.I) for a in argv):
        raise ValueError("参数不允许凭据、URL 或控制字符")
    n=exe.stem.lower()
    script=None
    if n in ("python","python3") or re.fullmatch(r"python3\.\d+",n):
        if len(argv)<3 or argv[:2]!=["-I","-B"]: raise ValueError("Python 仅接受 -I -B 绝对路径.py")
        script=local_path(argv[2])
        if script.suffix.lower()!=".py": raise ValueError("需要 .py")
        argv=[*argv[:2],str(script),*argv[3:]]
    elif n=="node":
        if not argv: raise ValueError("Node 需要绝对脚本路径")
        script=local_path(argv[0])
        if script.suffix.lower() not in (".js",".mjs",".cjs"):raise ValueError("需要 JS 入口")
        argv=[str(script),*argv[1:]]
    elif exe.suffix.lower()!=".exe" or not re.fullmatch(r"(?:mcp-[\w-]+|[\w-]+-mcp)(?:-server)?",n):
        raise ValueError("仅支持审阅过的 MCP EXE 或 Python/Node 本地脚本")
    return {"program":str(exe),"args":argv,"cwd":str(cwd)}, [exe]+([script] if script else [])

def fingerprint(spec):
    normalized,files=normalize(spec)
    out=hashlib.sha256(json.dumps(normalized,sort_keys=True,ensure_ascii=False).encode())
    for path in files:
        with path.open("rb") as f:
            for chunk in iter(lambda:f.read(1<<20),b""):out.update(chunk)
    return out.hexdigest()
