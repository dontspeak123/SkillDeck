"""Desktop session. All UI Automation calls stay in a single COM apartment.
Status, delivery and runtime operations have separate tickets. Never retry a write.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import time, secrets, sys, os, subprocess, sqlite3, json
from guard import HOSTS
from windows import u, foreground, snapshot, visible_windows
from native import Native
ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'runtime'))
import engine

class Delivery:
    def __init__(self,win):
        self.win=win
        self.pool=ThreadPoolExecutor(1,thread_name_prefix='editor')
        self.io=Native(int(win.winId()))
        self.at=0;self.scanning=None;self.windows=[];self.enum_at=0;self.active=None;self.writing=None
        self.last_foreground=0
    def clear(self):
        with self.io.lock:
            self.io.target=None
            self.io.error="请切到要用的聊天窗口。"
    def tick(self):
        now=time.monotonic()
        self.io.owner=int(self.win.winId())
        if self.writing and not self.writing.done():return
        hwnd=int(u.GetForegroundWindow() or 0)
        if self.scanning and not self.scanning.done():return
        if self.scanning:
            try:self.scanning.result()
            except Exception:self.clear()
            self.scanning=None
        if hwnd==self.io.owner:
            t=self.io.target
            if t:
                w=snapshot(t.hwnd)
                if not w or not w.valid or w.identity!=t.signature[0]:self.clear()
                elif (t.busy or not t.blank) and now-self.at>1.4:
                    self.at=now;self.scanning=self.pool.submit(self.io.recheck,t)
            return
        if self.win.has_dialog():return
        w=foreground()
        self.active=w if w and w.valid else None
        if not self.active:
            self.clear()
            self.win.hide_dock()
        else:
            if self.io.target and self.io.target.hwnd!=w.hwnd:self.clear()
            t=self.io.target
            if t and t.hwnd==w.hwnd:
                if self.win.auto_follow and not self.win.expanded and not self.win.preview:
                    self.win.set_dock(True)
                self.win.place_dock(t.bounds)
            elif not t:self.win.hide_dock()
            if self.last_foreground!=hwnd or now-self.at>1.25:
                self.at=now
                self.scanning=self.pool.submit(self.io.scan,hwnd)
        self.last_foreground=hwnd
    def info(self):
        now=time.monotonic()
        if now-self.enum_at>3:
            self.windows=visible_windows();self.enum_at=now
        ws={h:{"count":sum(w.host==h for w in self.windows),"minimized":sum(w.host==h and w.minimized for w in self.windows)} for h in HOSTS}
        t=self.io.target
        return dict(windows=ws,activeHost=t.host if t else self.active.host if self.active else "",
                    token=t.token if t and t.blank else "",blank=t.blank if t else False,
                    busy=bool(t and t.busy),bound=bool(t),message=self.io.error)
    def submit(self,host,token,text,send):
        if (self.scanning and not self.scanning.done()) or (self.writing and not self.writing.done()):
            raise ValueError('正在定位输入框或提交，请稍后再试。')
        if not self.win.isActiveWindow() or not self.io.target or self.io.target.token!=token:
            raise ValueError('绑定已变，请核对原会话。')
        self.writing=self.pool.submit(self.io.deliver,host,token,text,send)
        return self.writing
    def close(self):self.pool.shutdown(wait=False,cancel_futures=True)

def result(ok=True,message='',**kw):return dict(ok=ok,message=message,**kw)

def dots_read(path):
    """Only an explicitly selected local database, read-only."""
    db=Path(path)
    if not db.is_absolute() or db.is_symlink() or db.resolve()!=db or db.suffix.lower() not in ('.db','.sqlite','.sqlite3'):raise ValueError('请选择本机 Dots 模板数据库。')
    if not db.is_file():raise ValueError('没找到本机 Dots 模板库，可从文件导入。')
    con=sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=.8)
    try:
        items=[]
        for row, in con.execute('SELECT v FROM tpl WHERE length(v)<100000 ORDER BY rev DESC LIMIT 250'):
            try:item=json.loads(row)
            except Exception:continue
            if not isinstance(item,dict) or item.get('deleted') or item.get('deletedAt'):continue
            name=item.get('name');prefix=item.get('body')
            if isinstance(name,str) and isinstance(prefix,str) and name.strip() and prefix.strip() and len(prefix)<=40000:
                items.append(dict(name=name[:64],prefix=prefix))
        return result(items=items,message='请选择要复制的模板。')
    finally:con.close()

class Tasks:
    """One FIFO for runtime policy changes, another UIA worker owned by Delivery."""
    def __init__(self):
        self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='manager')
        self.tickets={};self.states={};self.status_future=None;self.at=0;self.last_host=''
        self.notices={};self.live={};self.observed={}
    def work(self,h,op,r):
        if op=='status':
            r=engine.status(h)
            # public edition does not scan or poll external configuration/processes
            at,observed=self.observed.get(h,(0,{}))
            if time.monotonic()-at<30:
                for k,v in observed.items():
                    base=r.get("states",{}).get(k,{})
                    if not base.get("managed") and not base.get("live") and r.get("ok"):
                        r["states"][k]={**base,**v,"detail":"手动核对（30秒内）："+v.get("detail","")}
            return r
        if op=='panelGate':return engine.panel_gate(h,r.get('flags',{}))
        if op=='control':return engine.control(h,r.get('id'),r.get('action'))
        if op=='optimize':return engine.optimize(h,r.get('policies',{}))
        if op=='livePreview':return engine.live_preview(h,r.get('policies',{}))
        if op=='liveApply':return engine.live_apply(h,r.get('token'),confirmed=True)
        if op=='liveRollback':return engine.live_rollback(h,r.get('token'),confirmed=True)
        if op=='dots':return dots_read(r.get('path',''))
        if op=='observe':
            from observer import Observer
            from settings import ConfigPaths
            states=engine.status(h)['states']
            observed=Observer(ConfigPaths.standard(),allowed=set(r.get('ids',[]))).sample(h)
            self.observed[h]=(time.monotonic(),observed)
            for k,v in observed.items():
                base=states.get(k,{})
                if not base.get("managed") and not base.get("live"):states[k]={**base,**v}
            return result(message='已核对已登记的服务。',states=states)
        raise ValueError('未知操作。')
    def track(self,h,op,future):
        now=time.monotonic()
        for k,(_,_,f,t) in list(self.tickets.items()):
            if f.done() and now-t>180:self.tickets.pop(k,None)
        key=secrets.token_urlsafe(18)
        self.tickets[key]=(h,op,future,now)
        return dict(ok=True,pending=True,job=key,op=op)
    def submit(self,h,op,r):
        if len(self.tickets)>24:raise ValueError('待完成的操作过多，稍后重试。')
        return self.track(h,op,self.pool.submit(self.work,h,op,r))
    def collect(self,h,op,f):
        try:
            out=f.result()
            if op in ('fill','send'):
                filled,sent,msg=out
                return result(sent if op=='send' else filled,msg,filled=filled,sent=sent)
            if not isinstance(out,dict):raise ValueError('本地组件未返回可识别的状态。')
            if 'states' in out and op!='livePreview':
                self.notices[h]=out.get('message','')
                self.states[h]=out.get('states',{}) if out.get('ok') or out.get('states') else {}
            if op.startswith('live') and out.get('token'):
                self.live[(h,op)]=out['token']
            return out
        except ValueError as e:
            return result(False,str(e)[:180] if type(e) is ValueError else '本地数据格式错误。')
        except Exception:return result(False,'本地操作失败，请检查文件、权限或运行环境。草稿保留。')
    def receipt(self,job):
        if job not in self.tickets:return result(False,'该操作回执已失效，请核对原窗口，避免重复执行。')
        h,op,f,t=self.tickets[job]
        if not f.done():return dict(ok=True,pending=True,job=job)
        self.tickets.pop(job)
        return dict(self.collect(h,op,f),op=op,pending=False)
    def refresh(self,h):
        if self.status_future and self.status_future.done():
            self.collect(self.last_host,'status',self.status_future);self.status_future=None
        if not self.status_future and h in HOSTS and (h!=self.last_host or time.monotonic()-self.at>2.8):
            self.last_host=h;self.at=time.monotonic()
            self.status_future=self.pool.submit(self.work,h,'status',{})
    def close(self):self.pool.shutdown(wait=False,cancel_futures=True)
