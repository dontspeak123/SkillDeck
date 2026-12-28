"""Private manual catalog. Read service names and skill metadata only. Never execute sources."""
from pathlib import Path
import json,os,re,tomllib,time
class ManualCatalog:

    SECRET=re.compile(r"(?i)(?:api.?key|token|secret|password|passwd|credential|bearer|authorization|https?://|(?:sk|ghp|gho|xoxb)-[a-z0-9_-]{8,}|[a-z0-9_+=]{48,})")
    ID=re.compile(r"^[\w][\w.-]{0,95}$",re.UNICODE)
    def __init__(self,storage,roots):
        self.storage=Path(storage)
        self.roots=tuple(Path(p).resolve() for p in roots if Path(p).is_dir())
        self.granted=set()
        self.storage.parent.mkdir(parents=True,exist_ok=True)
    def grant(self,path):
        # Called only for native file-picker results, never via JS path strings.
        if not Path(path).is_absolute() or str(path).startswith(("//","\\\\")):raise ValueError("只支持本地位置。")
        p=Path(path).resolve(strict=True)
        if str(p).startswith("\\\\"):raise ValueError("不支持网络路径。")
        self.granted.add(p)
        return p
    def checked(self,path,directory=None,allow_missing=False):
        if not isinstance(path,str) or not Path(path).is_absolute() or path.startswith(("//","\\\\")) or len(path)>500 or "\x00" in path:raise ValueError("路径无效。")
        p=Path(path).resolve(strict=not allow_missing)
        if str(p).startswith("\\\\") or not (p in self.granted or any(p.is_relative_to(root) for root in self.roots) or any(z.is_dir() and p.is_relative_to(z) for z in self.granted)):raise ValueError("请用「浏览」选择这个位置并授权读取。")
        if directory is not None and p.exists() and directory!=p.is_dir():raise ValueError("文件类型不匹配。")
        return p
    def safe(self,v,n,optional=False):
        if not isinstance(v,str) or len(v)>n or not optional and not v.strip():raise ValueError("信息缺失或过长。")
        if self.SECRET.search(v) or any(ord(c)<32 and c not in "\n\t" for c in v):raise ValueError("疑似敏感信息，未保存或回显。")
        return v
    def validate(self,r,preserve=False):
        if not isinstance(r,dict):raise ValueError("条目格式无效。")
        kind=r.get("kind"); ident=self.safe(r.get("id"),96)
        if kind not in ("Skill","MCP") or not self.ID.fullmatch(ident) or ".." in ident or r.get("key")!=kind+":"+ident:raise ValueError("真实 ID 或类型不匹配。")
        s=r.get("sourceKind")
        if s not in ("skill","mcp","program") or (kind=="Skill")!=(s=="skill"):raise ValueError("来源类型不匹配。")
        p=self.checked(r.get("path"),allow_missing=preserve);self.safe(str(p),500)
        args=r.get("args",[])
        if not isinstance(args,list) or len(args)>64 or (args and s!="program"):raise ValueError("仅启动程序支持传入参数，最多 64 项。")
        for arg in args:
            self.safe(arg,2048)
            if re.search(r"[\x00-\x1f]",arg):raise ValueError("参数请逐项填写，不允许控制字符。")
        if not preserve:
            if s=="skill" and (p.is_dir() or p.suffix.lower()!=".md"):raise ValueError("请选择带技能声明的 Markdown 文件。")
            if s=="program" and (p.is_dir() or p.suffix.lower() not in ('.exe','.cmd','.bat','.ps1','.js','.mjs','.py','.cjs')):raise ValueError("启动程序格式不支持。")
            if s in ("skill","mcp") and not any(x["id"]==ident for x in self.inspect(s,str(p))):raise ValueError("请核验来源并选择文件中已有的 ID。")
        cwd=str(self.checked(r["cwd"],True,allow_missing=preserve)) if r.get("cwd") else ""
        self.safe(cwd,500,True)
        links=r.get("links",[])
        if not isinstance(links,list) or len(links)>40:raise ValueError("关联项格式无效。")
        return dict(key=kind+":"+ident,kind=kind,id=ident,label=self.safe(r.get("label",ident),100),desc=self.safe(r.get("desc",""),800,True),group=self.safe(r.get("group","手工添加"),100),hosts=self.safe(r.get("hosts",""),100,True),path=str(p),sourceKind=s,args=list(args),cwd=cwd,links=[self.safe(x,100) for x in links])
    def load(self):
        if not self.storage.exists():return []
        if self.storage.stat().st_size>500000:raise ValueError("手工目录过大。")
        data=json.loads(self.storage.read_text("utf-8"))
        if not isinstance(data,list):raise ValueError("手工目录格式无效。")
        rows=[]
        for r in data:
            try:
                if not isinstance(r,dict):raise ValueError('手动目录条目格式不正确。')
                for k in ('path','cwd'):
                    if r.get(k) and Path(r[k]).is_absolute() and not r[k].startswith(("//","\\\\")):self.granted.add(Path(r[k]).resolve())
                row=self.validate(r,preserve=True)
                for key in ('addedAt','modifiedAt'):
                    value=r.get(key)
                    row[key]=value if type(value)==int and 0<value<10**13 else 0
                row["missing"]=not Path(row["path"]).is_file() or bool(row["cwd"] and not Path(row["cwd"]).is_dir())
                rows.append(row)
            except (ValueError,OSError,TypeError,AttributeError):raise ValueError('目录中有无法安全解析的记录，已暂停写入以免丢失。') from None
        return rows
    def inspect(self,kind,path):
        p=self.checked(path)
        if kind in ("skill","folder"):
            if p.is_dir():
                candidates=[p/"SKILL.md"] if (p/"SKILL.md").is_file() else [c/"SKILL.md" for c in __import__('itertools').islice(p.iterdir(),250) if (c/"SKILL.md").is_file()]
            elif p.suffix.casefold()==".md":candidates=[p]
            else:raise ValueError("请选择 SKILL.md、独立技能 Markdown 或技能目录。")
            result=[]
            for f in candidates[:100]:
                try:
                    z=self.checked(str(f),False);self.safe(str(z),500)
                    with z.open("r",encoding="utf-8-sig",errors="strict") as stream:
                        if stream.readline().strip()!="---":continue
                        lines=[];size=0
                        for line in stream:
                            if line.strip()=="---":break
                            size+=len(line)
                            if size>16000:raise ValueError("Skill 头部过长。")
                            lines.append(line)
                        else:continue
                    import yaml
                    header=yaml.safe_load("".join(lines))
                    if not isinstance(header,dict):continue
                    n=self.safe(header.get("name"),96)
                    if not self.ID.fullmatch(n):continue
                    try: desc=self.safe(header.get("description","")[:800],800,True)
                    except (ValueError,TypeError):desc="Skill 描述需人工审阅，未回显。"
                except (OSError,ValueError):continue
                except Exception:continue
                result.append(dict(id=n,label=n,desc=desc or "已验证 Skill 的 YAML 名称。",path=str(z),kind="Skill"))
            return result
        if kind not in ("mcp","program") or p.is_dir() or p.suffix.casefold() not in ((".json",".toml",".yaml",".yml") if kind=="mcp" else (".exe",".cmd",".bat",".ps1",".py",".mjs",".js",".cjs")):raise ValueError("请选择支持的配置文件或程序。")
        self.safe(str(p),500)
        if kind=="program":
            n=self.safe(re.sub(r"[^\w.-]+","-",p.stem).strip("-."),96)
            return [dict(id=n,label=n,desc="程序候选；未执行。需核对真实 MCP 服务 ID。",path=str(p),kind="MCP")]
        # Parse only service-map structure of a bounded file. Never access inner
        # per-server args/env/headers values, or return any config field values.
        if p.stat().st_size>512000:raise ValueError("配置文件过大，需手工核对。")
        try:
            raw=p.read_text(encoding="utf-8-sig")
            if p.suffix.lower()==".json":cfg=json.loads(raw)
            elif p.suffix.lower()==".toml":cfg=tomllib.loads(raw)
            else:
                import yaml
                cfg=yaml.safe_load(raw)
        except Exception:raise ValueError("配置格式未识别，未回显内容。") from None
        if isinstance(cfg,list):
            cfg={'servers':{name:{} for d in cfg if isinstance(d,dict) and d.get("id")=="mcp-manager" for name in (d.get("config") or {}).get("servers",{})}}
        if not isinstance(cfg,dict):raise ValueError("未识别 MCP 服务表。")
        mcp=cfg.get("mcp")
        tables=[cfg.get("mcpServers"),cfg.get("mcp_servers"),cfg.get("servers")]
        if isinstance(mcp,dict):tables.append(mcp.get("servers"))
        names=set()
        for table in tables:
            if isinstance(table,list):
                table={row.get('id',row.get('name','')):{} for row in table if isinstance(row,dict) and isinstance(row.get('id',row.get('name','')),str)}
            if isinstance(table,dict):
                for name in table:
                    try:
                        n=self.safe(name,96)
                        if self.ID.fullmatch(n):names.add(n)
                    except ValueError:pass
        del cfg,raw,tables
        return [dict(id=n,label=n,desc="配置中的服务名；没有读取/回显其参数或凭据，未注册或执行。",path=str(p),kind="MCP") for n in sorted(names)[:100]]
    def save(self,item):
        if not isinstance(item,dict):raise ValueError("条目无效。")
        rows=self.load();old=next((r for r in rows if r["key"].casefold()==str(item.get("key")).casefold()),None)
        if old and (item.get("edit") is not True or old["key"]!=item["key"]):raise ValueError("相同 ID 已存在，请明确编辑。")
        if not old and item.get("edit"):raise ValueError("编辑对象已不存在。")
        if item.get("preserveSource") is True:
            if not old:raise ValueError("没有可保留的来源。")
            item={**item,**{k:old[k] for k in ("key","kind","id","sourceKind","args","cwd","path")}}
        row=self.validate(item,preserve=item.get("preserveSource") is True)
        now=int(time.time()*1000)
        row.update(addedAt=old.get("addedAt",0) if old else now,modifiedAt=now)
        rows=[r for r in rows if r["key"]!=row["key"]]
        if len(rows)>=500:raise ValueError("最多500项。")
        rows.append(row);self.write(rows);return rows
    def batch(self,items,known=()):
        if not isinstance(items,list) or not 1<=len(items)<=100:raise ValueError("请一次选择 1 到 100 个条目。")
        rows=self.load()
        seen=set(known)|{r['key'].casefold() for r in rows}
        additions=[]
        for item in items:
            row=self.validate(item)
            k=row['key'].casefold()
            if k in seen:continue
            now=int(time.time()*1000)
            row.update(addedAt=now,modifiedAt=now)
            seen.add(k);additions.append(row)
        if len(rows)+len(additions)>500:raise ValueError('最多可登记 500 项。')
        if not additions:raise ValueError('没有新项目，同名项均已跳过。')
        self.write(rows+additions)
        return len(additions)
    def delete(self,key):
        if not isinstance(key,str) or len(key)>120:raise ValueError("条目 ID 无效。")
        rows=[r for r in self.load() if r["key"]!=key];self.write(rows);return rows
    def write(self,rows):
        temp=self.storage.with_suffix(".tmp");s=json.dumps(rows,ensure_ascii=False,indent=2)
        if len(s.encode("utf-8"))>500000:raise ValueError("手工目录过大。")
        try:temp.write_text(s,"utf-8");os.replace(temp,self.storage)
        finally:
            if temp.exists():temp.unlink()
