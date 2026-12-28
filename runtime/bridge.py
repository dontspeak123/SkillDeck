"""Restricted tools-only MCP stdio proxy. Run under the selected host, never as a daemon."""
import argparse
import json
import os
import queue
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
if __package__:
    from .engine import Store,ident,fingerprint,normalize
else:
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from engine import Store,ident,fingerprint,normalize

LIMIT=1_048_576
VERSIONS=("2025-11-25","2025-06-18","2025-03-26","2024-11-05")
def wire(v):
    b=json.dumps(v,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode("utf-8")+b"\n"
    if len(b)>LIMIT:raise ValueError("消息过大")
    return b

class Refused(Exception): pass
class ChildError(Exception): pass
class ToolError(Exception):
    def __init__(self,code):self.code=code if type(code) is int else -32001

class Child:
    def __init__(self,spec,pin):
        if fingerprint(spec)!=pin:raise Refused("文件指纹改变，需重新审阅")
        s,_=normalize(spec)
        env={k:os.environ[k] for k in ("SystemRoot","WINDIR","TEMP","TMP","LANG") if k in os.environ}
        self.proc=subprocess.Popen([s["program"],*s["args"]],cwd=s["cwd"],env=env,shell=False,
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,bufsize=0,
            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        self.lines=queue.Queue(32);self.out=queue.Queue(4);self.closed=threading.Event()
        self.seq=0
        threading.Thread(target=self._read,daemon=True).start()
        threading.Thread(target=self._write,daemon=True).start()
    def _post(self,item):
        while not self.closed.is_set():
            try:self.lines.put(item,timeout=.2);return
            except queue.Full:pass
    def _read(self):
        try:
            while not self.closed.is_set():
                line=self.proc.stdout.readline(LIMIT+1)
                if not line or len(line)>LIMIT or not line.endswith(b"\n"):break
                item=json.loads(line)
                if not isinstance(item,dict) or item.get("jsonrpc")!="2.0":break
                self._post(item)
        except (ValueError,OSError,RecursionError):pass
        finally:self._post(None)
    def _write(self):
        try:
            while not self.closed.is_set():
                try:b=self.out.get(timeout=.2)
                except queue.Empty:continue
                stream=self.proc.stdin
                view=memoryview(b)
                while view:
                    n=stream.write(view)
                    if not n:raise OSError()
                    view=view[n:]
                stream.flush()
        except (ValueError,OSError):self._post(None)
    def send(self,obj):
        try:self.out.put_nowait(wire(obj))
        except queue.Full:raise ChildError()
    def rpc(self,m,p,timeout):
        self.seq+=1;rid=self.seq;self.send({"jsonrpc":"2.0","id":rid,"method":m,"params":p})
        end=time.monotonic()+timeout
        while True:
            left=end-time.monotonic()
            if left<=0: raise ChildError()
            try:item=self.lines.get(timeout=left)
            except queue.Empty: raise ChildError()
            if item is None:raise ChildError()
            if "method" in item:
                if "id" in item:self.send({"jsonrpc":"2.0","id":item["id"],"error":{"code":-32601,"message":"Client capability not supported"}})
                continue
            if item.get("id")!=rid or type(item.get("id")) is not int: raise ChildError()
            if isinstance(item.get("error"),dict):raise ToolError(item["error"].get("code"))
            if "result" not in item:raise ChildError()
            return item["result"]
    def close(self):
        self.closed.set()
        if self.proc.poll() is None:
            self.proc.terminate()
            try:self.proc.wait(1.5)
            except subprocess.TimeoutExpired:self.proc.kill();self.proc.wait(1.5)
        for stream in (self.proc.stdin,self.proc.stdout):
            try:stream.close()
            except OSError:pass

class Session:
    def __init__(self,store,h,k,idle=600,timeout=30,tick=1):
        ident(h,k);self.st=store;self.h=h;self.k=k;self.sid=uuid.uuid4().hex
        self.lock=threading.RLock();self.stop=threading.Event()
        self.idle=idle;self.timeout=timeout;self.tick=tick;self.initialized=False;self.ready=False
        self.version=VERSIONS[0];self.phase="按需";self.child=None;self.pin=None
        self.last=time.monotonic();self.activity=time.time();self.retry=0.;self.cached=None;self.background_work=False
        self.st.heartbeat(h,k,self.sid,self.phase)
        self.thread=threading.Thread(target=self._watch,daemon=True);self.thread.start()
    def event(self,c):self.st.log(self.h,self.k,c)
    def mark(self,ph):
        self.phase=ph;self.st.heartbeat(self.h,self.k,self.sid,ph)
    def allowed(self):
        if self.st.policy(self.h,self.k)=="deny":raise Refused("本项目已禁用该 MCP")
        spec,pin=self.st.trusted(self.h,self.k)
        if not pin:raise Refused("尚未经过本机审阅授权")
        return spec,pin
    def close_child(self,phase):
        if self.child:
            child,self.child=self.child,None
            try:child.close()
            finally:self.pin=None
        self.mark(phase)
    def wake(self):
        spec,pin=self.allowed()
        if self.child and (self.pin!=pin or self.child.proc.poll() is not None):
            self.close_child("按需")
        if self.child:return
        if time.monotonic()<self.retry:raise Refused("上次启动失败，稍后再试")
        self.mark("启动中")
        try:
            self.child=Child(spec,pin);self.pin=pin;self.background_work=False
            r=self.child.rpc("initialize",{"protocolVersion":self.version,"capabilities":{},"clientInfo":{"name":"Deck","version":"1"}},self.timeout)
            if not isinstance(r,dict) or r.get("protocolVersion") not in VERSIONS or not isinstance(r.get("capabilities",{}).get("tools"),dict):
                raise ChildError()
            self.child.send({"jsonrpc":"2.0","method":"notifications/initialized"})
            self.last=time.monotonic();self.event("wake");self.mark("已唤醒")
        except Exception:
            self.close_child("故障");self.event("error");self.retry=time.monotonic()+2;raise
    def _watch(self):
        while not self.stop.wait(self.tick):
            try:
                if not self.lock.acquire(False):
                    self.st.heartbeat(self.h,self.k,self.sid,self.phase);continue
                try:
                    p=self.st.policy(self.h,self.k)
                    intent,issued=self.st.take_request(self.sid)
                    if issued<self.activity:intent=None
                    _,pin=self.st.trusted(self.h,self.k)
                    if (p=="deny" or not pin) and self.child and self.background_work:
                        self.mark("保留中")
                    elif p=="deny" or not pin:
                        self.close_child("禁用" if p=="deny" else "按需")
                    elif self.child and (self.pin!=pin or self.child.proc.poll() is not None):
                        self.close_child("故障");self.event("error")
                    elif self.ready and (p=="keep" or intent=="wake") and not self.child and time.monotonic()>=self.retry:
                        self.wake();self.mark("已运行")
                    elif self.child and p=="auto" and not self.background_work and (intent=="sleep" or time.monotonic()-self.last>=self.idle):
                        self.close_child("休眠");self.event("idle")
                    else:self.st.heartbeat(self.h,self.k,self.sid,self.phase)
                finally:self.lock.release()
            except Exception:self.retry=time.monotonic()+2  # fail closed on store failure in next call
    def close(self):
        self.stop.set();self.thread.join(timeout=max(1,self.tick+0.1))
        with self.lock:
            self.ready=False;self.close_child("休眠");self.st.leave(self.sid)
    def handle(self,m,p):
        if not isinstance(p,dict):raise Refused("请求参数无效")
        if m=="ping":return {}
        if m=="initialize":
            with self.lock:
                if self.initialized:raise Refused("已初始化")
                requested=p.get("protocolVersion")
                self.version=requested if requested in VERSIONS else VERSIONS[0]
                self.initialized=True
                return {"protocolVersion":self.version,"capabilities":{"tools":{}},"serverInfo":{"name":"deck-local-stdio","version":"1.0"}}
        if m=="notifications/initialized":
            with self.lock:
                if self.initialized:self.ready=True
            return {}
        if m not in ("tools/list","tools/call"):raise ToolError(-32601)
        if not self.ready or self.stop.is_set():raise Refused("桥未完成握手")
        self.allowed()                     # deny immediately even when another call is busy
        if "task" in p:raise Refused("此桥仅支持同步工具，不接管异步任务")
        with self.lock:
            if self.stop.is_set():raise Refused("桥正在退出")
            spec,registered_pin=self.allowed()
            if m=="tools/list" and not p and not self.child and self.cached and registered_pin==self.cached[0]:
                if fingerprint(spec)!=registered_pin:raise Refused("文件指纹改变，需重新审阅")
                return self.cached[1]
            self.wake();self.mark("处理中")
            try:
                _,pin=self.allowed()
                if pin!=self.pin:raise Refused("启动项已更改")
                self.event("call" if m=="tools/call" else "list")
                result=self.child.rpc(m,p,self.timeout)
                _,pin=self.allowed()
                if pin!=self.pin:raise Refused("调用中授权发生变化")
                if m=="tools/list" and not p and isinstance(result,dict) and not result.get("nextCursor"):
                    self.cached=(pin,result)
                if isinstance(result,dict) and "task" in result:
                    self.background_work=True
                    raise Refused("子服务返回异步任务；已保护该会话不自动休眠，需在原宿主查看")
                return result
            except (ChildError,OSError,ValueError):
                self.close_child("故障");self.event("error")
                raise ChildError()  # never replay a failed call with possible side effects
            finally:
                self.last=time.monotonic();self.activity=time.time()
                if self.child:self.mark("已运行")

def serve(sess,inp,out):
    writing=threading.Lock();slots=threading.BoundedSemaphore(8)
    workers=set();wl=threading.Lock()
    def emit(obj):
        with writing:out.write(wire(obj));out.flush()
    def answer(q):
        m=q.get("method");rid=q.get("id")
        try:
            if q.get("jsonrpc")!="2.0" or not isinstance(m,str):raise ToolError(-32600)
            val=sess.handle(m,q.get("params",{}))
            if "id" in q:emit({"jsonrpc":"2.0","id":rid,"result":val})
        except Exception as e:
            if "id" in q:
                code=e.code if isinstance(e,ToolError) else -32001
                msg=str(e) if isinstance(e,Refused) else "请求失败或不支持；未重试"
                emit({"jsonrpc":"2.0","id":rid,"error":{"code":code,"message":msg}})
    def worker(q):
        try:answer(q)
        finally:
            with wl:workers.discard(threading.current_thread())
            slots.release()
    try:
        while True:
            line=inp.readline(LIMIT+1)
            if not line or len(line)>LIMIT:break
            try:q=json.loads(line)
            except (ValueError,RecursionError):emit({"jsonrpc":"2.0","id":None,"error":{"code":-32700,"message":"Invalid JSON"}});continue
            if not isinstance(q,dict):emit({"jsonrpc":"2.0","id":None,"error":{"code":-32600,"message":"Invalid request"}});continue
            m=q.get("method")
            if "id" not in q and m!="notifications/initialized":continue
            if m in ("tools/call","tools/list") and "id" in q:
                if not slots.acquire(False):
                    emit({"jsonrpc":"2.0","id":q["id"],"error":{"code":-32001,"message":"队列已满"}});continue
                t=threading.Thread(target=worker,args=(q,),daemon=True)
                with wl:workers.add(t)
                t.start()
            else:answer(q)
    finally:
        sess.stop.set()
        with wl:pending=list(workers)
        for t in pending:t.join(timeout=sess.timeout+2)
        sess.close()

def main():
    ap=argparse.ArgumentParser();ap.add_argument("--host",required=True);ap.add_argument("--id",required=True)
    a=ap.parse_args();sess=Session(Store(),a.host,a.id)
    serve(sess,sys.stdin.buffer,sys.stdout.buffer)

if __name__=="__main__":main()
