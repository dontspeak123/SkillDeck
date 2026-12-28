"""Optional adapter for the existing McpIdle guard-state contract. Read-only until confirmed."""
import hashlib,json,os,secrets,threading,time,uuid
from pathlib import Path
KEYS=("graphify","skillspector","shopping-public","ego-platforms","douyin-local","zhihu-hotnews")
SCOPE="全机共享此代理的宿主（不按 Codex/DSH/T3 隔离）"
LOCK=threading.RLock()
def digest(b):return hashlib.sha256(b).hexdigest()
def small(path,limit=131072):
    if path.is_symlink() or path.resolve()!=path.absolute():raise ValueError("链接或重定向目录不可写")
    if path.stat().st_size>limit:raise ValueError("非预期大小")
    data=path.read_bytes()
    if len(data)>limit:raise ValueError()
    return data
def obj(b):
    v=json.loads(b.decode("utf-8-sig"))
    if not isinstance(v,dict):raise ValueError()
    return v
def ack(ok,msg,states=None,token="",changes=None,skipped=None):
    return dict(ok=ok,message=msg,states=states or {},token=token,changes=changes or [],skipped=skipped or [])
class Guard:
    def __init__(self,base,rules,probe=None,receipts=None):
        self.base=Path(base);self.state=self.base/"guard-state";self.rules=Path(rules)
        self.probe=probe or self._probe;self.tickets={}
        self.receipts=Path(receipts) if receipts is not None else None
        self.owned={}
        if self.receipts and self.receipts.is_file():
            try:
                saved=obj(small(self.receipts))
                self.owned={k:v for k,v in saved.items() if k in KEYS and isinstance(v,str) and len(v)==64}
            except Exception:pass
    def record(self,k,policy):
        if policy is None:self.owned.pop(k,None)
        else:self.owned[k]=digest(policy)
        if self.receipts is not None:
            self.receipts.parent.mkdir(exist_ok=True,parents=True)
            tmp=self.receipts.with_suffix('.tmp')
            try:
                tmp.write_text(json.dumps(self.owned),encoding="utf8")
                os.replace(tmp,self.receipts)
            finally:tmp.unlink(missing_ok=True)
    def ours(self,k,s):return s[0] and self.owned.get(k)==digest(s[1])
    def _probe(self,r):
        # Validate that the guard reporter actually belongs to the installed Python idle adapter.
        import psutil
        try:
            p=psutil.Process(r["pid"])
            if abs(p.create_time()-float(r["started"]))>120:return None
        except psutil.NoSuchProcess:return None  # provably stale; never controls this PID
        args=p.cmdline();expected=(self.base/"idle.py").resolve()
        for a,b in zip(args,args[1:]):
            if b==r["key"] and Path(a).is_absolute() and Path(a).resolve()==expected:
                return p.name().lower() in ("python.exe","pythonw.exe")
        return False
    def snap(self,k):
        if k not in KEYS:raise ValueError()
        path=self.state/("app-"+k+".json")
        exists=path.exists()
        raw=small(path) if exists else b"{}";d=obj(raw)
        if set(d)-{"keep","disabled","auto","at"}:raise ValueError("代理策略格式待复核")
        if any(type(d[a]) is not bool for a in ("keep","disabled","auto") if a in d):raise ValueError("代理策略标志异常")
        # Mirrors catalog.is_kept for the six allow-listed MCP IDs (no native system executables).
        rule=obj(small(self.rules,1<<20))
        if not isinstance(rule.get("modes"),dict) or rule.get("limit") not in (85,90,95):raise ValueError("保护规则不可核验")
        protect=k in rule.get("pinned",{}) or rule["modes"].get("mcp-"+k,{}).get("mode")=="keep"
        rows=[];uncertain=False
        for f in self.state.glob("p[0-9]*.json"):
            try:
                r=obj(small(f))
                if r.get("key")!=k:continue
                if type(r.get("pid")) is not int or f.name!=f"p{r['pid']}.json":uncertain=True;continue
                evidence=self.probe(r)
                if evidence is None:continue
                if evidence is not True:uncertain=True;continue
                rows.append((r["pid"],r.get("manager")==1,r.get("status","?"),r.get("started")))
            except Exception:uncertain=True
        unavailable=not (self.base/(k+".json")).is_file() or not (self.base/"idle.py").is_file()
        return (exists,raw,d,sorted(rows),protect,uncertain,unavailable)
    def reason(self,s,rollback=False):
        exists,raw,d,rows,protected,uncertain,missing=s
        if missing or uncertain or not rows:return "未接管或进程归属无法证实"
        if any(not r[1] for r in rows):return "旧版代理"
        if any(r[2] not in ("idle","sleep") for r in rows):return "运行中、正在退出或状态不明"
        if protected or (not rollback and d.get("keep")):return "现有保护或保留"
        if not rollback and d.get("disabled"):return "已禁用，不能自动解除"
        return ""
    def signature(self,s):
        exists,raw,d,rows,protect,uncertain,missing=s
        return (exists,digest(raw),tuple(tuple(r) for r in rows),protect,uncertain,missing)
    def current(self,s):
        d=s[2]
        return "deny" if d.get("disabled") else ("keep" if d.get("keep") else ("预热" if d.get("auto") else "auto"))
    def states(self):
        out={}
        for k in KEYS:
            try:
                s=self.snap(k);rows=s[3];reason=self.reason(s,rollback=self.ours(k,s));d=s[2]
                if not rows or s[5] or s[6] or any(not r[1] for r in rows):status="未接管"
                elif any(r[2]=="busy" for r in rows):status="处理中"
                elif any(r[2]=="held" for r in rows):status="保留中"
                elif any(r[2]=="closing" for r in rows):status="正在退出"
                elif d.get("disabled"):status="禁用"
                elif all(r[2]=="sleep" for r in rows):status="休眠"
                elif any(r[2]=="idle" for r in rows):status="已运行"
                else:status="未知"
                out[k]=dict(status=status,detail=f"工作台跨宿主；已核 {len(rows)} 个连接；策略 {self.current(s)}。{reason}",source="McpIdle")
            except Exception:out[k]=dict(status="未接管",detail="工作台证据不足；不推断运行状态。",source="McpIdle")
        return out
    def issue(self,op,h,rows,ttl):
        now=time.monotonic()
        self.tickets={k:v for k,v in self.tickets.items() if v[3]>now}
        if len(self.tickets)>=64:self.tickets.pop(next(iter(self.tickets)))
        t=secrets.token_urlsafe(24);self.tickets[t]=(op,h,rows,now+ttl);return t
    def preview(self,h,ps):
        if h not in ("DSH","Codex","T3") or not isinstance(ps,dict) or len(ps)>512:return ack(False,"宿主或选择无效")
        with LOCK:
            rows=[];changes=[];skip=[]
            for k,p in ps.items():
                if k not in KEYS or p not in ("auto","deny","keep"):
                    skip.append(dict(name=k if k in KEYS else "其他条目",reason="不属于六类已知联动"));continue
                try:s=self.snap(k);reason=self.reason(s,rollback=self.ours(k,s))
                except Exception:reason="保护或会话信息不可核验"
                if reason:skip.append(dict(name=k,reason=reason));continue
                d=dict(s[2]);d.update(keep=p=="keep",auto=p=="keep",disabled=p=="deny")
                d["at"]=0
                if self.current(s)==p and (p!="keep" or any(row[2]!="sleep" for row in s[3])):skip.append(dict(name=k,reason="已符合，无需变更"));continue
                after=json.dumps(d,ensure_ascii=True,separators=(",",":")).encode("ascii")
                rows.append((k,self.signature(s),after,s[1] if s[0] else None))
                changes.append(dict(name=k,before=self.current(s),after=p,scope=SCOPE))
            return ack(True,"仅预览；此策略会影响同一服务所有宿主。",token=self.issue("apply",h,rows,120) if rows else "",changes=changes,skipped=skip)
    def execute(self,h,t,confirmed,reverse=False):
        if confirmed is not True:return ack(False,"需要单独确认影响所有共享宿主")
        if not isinstance(t,str):return ack(False,"票据无效")
        with LOCK:
            item=self.tickets.pop(t,None)
            if not item or item[0]!=("rollback" if reverse else "apply") or item[1]!=h or item[3]<time.monotonic():return ack(False,"票据无效、已用或过期；重新预览")
            completed=[];undo=[];skip=[]
            for item_row in item[2]:
                k,pre,target,previous=item_row[:4]
                restore_ownership=bool(len(item_row)>4 and item_row[4])
                try:
                    s=self.snap(k);sig=self.signature(s)
                    # Before apply all facts must be unchanged. Before rollback recheck source, original
                    # process identities and policy, allowing an anticipated idle -> sleep transition.
                    same=(sig==pre) if not reverse else (sig[:2]==pre[:2] and [(r[0],r[1],r[3]) for r in sig[2]]==[(r[0],r[1],r[3]) for r in pre[2]])
                    if not same or self.reason(s,rollback=reverse or self.ours(k,s)):raise ValueError()
                    # A McpIdle worker that has already warmed needs a fresh trigger.
                    if not reverse and target and obj(target).get("keep"):
                        d=obj(target);d["at"]=time.time();target=json.dumps(d,ensure_ascii=True,separators=(",",":")).encode("ascii")
                    dest=self.state/("app-"+k+".json")
                    if target is None:dest.unlink(missing_ok=True)
                    else:
                        tmp=dest.with_name("."+dest.name+"."+uuid.uuid4().hex+".tmp")
                        try:
                            with tmp.open("xb") as f:f.write(target);f.flush();os.fsync(f.fileno())
                            os.replace(tmp,dest)
                        finally:tmp.unlink(missing_ok=True)
                    now=self.snap(k)
                    if now[0]!=(target is not None) or (target is not None and now[1]!=target):raise ValueError()
                    completed.append(dict(name=k,before=self.current(s),after=self.current(now),scope=SCOPE))
                    old_owned=self.ours(k,s)
                    if not reverse:self.record(k,target)
                    else:self.record(k,target if restore_ownership else None)
                    if not reverse:undo.append((k,self.signature(now),previous,target,old_owned))
                except Exception:skip.append(dict(name=k,reason="条件变化或回读失败；请刷新工作台核实"))
            return ack(not bool(skip),"已写入并回读策略；实际运行见心跳。" if not skip else "部分或全部跳过，已回读项可单独回退。",
                       self.states(),self.issue("rollback",h,undo,900) if undo else "",completed,skip)

class Unconfigured:
    def states(self):return {}
    def preview(self,*a):return ack(False,'尚未指定兼容工作台位置。')
    def execute(self,*a,**k):return ack(False,'尚未指定兼容工作台位置。')
DEFAULT=Unconfigured()
_current=(None,DEFAULT)
def current_guard():
    global _current
    # Agent side stdio bridges may not load host UI; import only the portable path registry.
    import sys
    hostdir=Path(__file__).resolve().parent.parent/'hosts'
    if str(hostdir) not in sys.path:sys.path.insert(0,str(hostdir))
    from user_paths import chosen
    base,rule=chosen('workbench','base'),chosen('workbench','rules')
    if not base or not rule:return DEFAULT
    pair=(base,rule)
    if _current[0]!=pair:_current=(pair,Guard(base,rule,receipts=Path(__file__).parent/'var'/'shared-receipts.json'))
    return _current[1]
