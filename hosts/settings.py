"""Scoped, user-confirmed host settings. Only plans originate from known locations.
No host restart. No plaintext backup of host credentials in the project.
"""
from dataclasses import dataclass
from pathlib import Path
from copy import deepcopy
from io import StringIO
import os,json,re,secrets,sys,time,shutil,tomllib,tempfile,hashlib
import yaml,tomlkit
from ruamel.yaml import YAML
from session import engine,result,ROOT

def sha(data):return hashlib.sha256(data).hexdigest()
def plain_json(raw):
    def distinct(pairs):
        d=dict(pairs)
        if len(d)!=len(pairs):raise ValueError('发现重复字段，不能安全写入。')
        return d
    return json.loads(raw,object_pairs_hook=distinct)

def read(p):
    if not p.is_absolute() or str(p).startswith(('//','\\\\')) or p.resolve()!=p.absolute() or p.is_symlink():
        raise ValueError("目标是链接或重定向位置，已保留原件。")
    if not p.is_file():
        if p.exists():raise ValueError("配置路径不是文件。")
        return None
    if p.stat().st_size>2_000_000:raise ValueError('文件超过安全编辑上限。')
    return p.read_bytes()

def bytes_for(text,before):
    if before and b'\r\n' in before:text=text.replace('\r\n','\n').replace('\n','\r\n')
    return (b'\xef\xbb\xbf' if before and before.startswith(b'\xef\xbb\xbf') else b'')+text.encode('utf8')

def generate(kind,raw,fn):
    """Apply to plain data and a format-preserving tree, then compare *all* values."""
    text=(raw or b'').decode('utf-8-sig')
    if kind=='toml':
        obj=tomlkit.parse(text);before=tomllib.loads(text)
        parse=tomllib.loads
        def encode():return tomlkit.dumps(obj)
    elif kind=='yaml':
        y=YAML(typ='rt');y.preserve_quotes=True;y.width=8192
        y.indent(mapping=2,sequence=4,offset=2)
        obj=y.load(text);before=yaml.safe_load(text)
        parse=yaml.safe_load
        def encode():
            s=StringIO();y.dump(obj,s);return s.getvalue()
    else:
        obj=plain_json(text);before=deepcopy(obj)
        parse=plain_json
        def encode():
            return json.dumps(obj,ensure_ascii=False,indent=2)+('\n' if text.endswith('\n') else '')
    fn(before);fn(obj)
    data=bytes_for(encode(),raw)
    if parse(data.decode('utf-8-sig'))!=before:raise ValueError('其他设置可能一起变化，保留原件。')
    return data

def mcp_table(doc,host,create=False):
    if host=='DSH':
        if not isinstance(doc,list):raise ValueError("DSH 配置格式不符。")
        nodes=[x for x in doc if isinstance(x,dict) and x.get('id')=='mcp-manager']
        if len(nodes)!=1:raise ValueError('未识别唯一的 DSH MCP 管理器。')
        return nodes[0]['config']['servers']
    prop='mcp_servers' if host=='Codex' else 'mcpServers'
    if create and prop not in doc:doc[prop]={}
    return doc.get(prop,{})

def command_for(host,name):
    exe=Path(sys.executable).with_name('python.exe')
    if not exe.is_file():raise ValueError('未找到可用的 Python 解释器。')
    args=['-I','-B','-X','utf8',str(ROOT/'runtime'/'bridge.py'),'--host',host,'--id',name]
    cmd=dict(command=str(exe),args=args)
    if host=='T3':return dict(enabled=True,transport=dict(type='stdio',env=[],**cmd))
    if host=='DSH':return dict(enabled=True,transport='stdio',env={},**cmd)
    return dict(enabled=True,**cmd)


def toml_delta(raw,expected,group,name,op=None):
    """Edit one table, preserving split arrays-of-tables and unrelated comments.
    tomlkit cannot parse some legal interleavings of [[skills.config]].
    Always parse the complete result with tomllib and compare its data tree.
    """
    text=(raw or b'').decode('utf-8-sig').replace('\r\n','\n')
    old=tomllib.loads(text);lines=text.splitlines(keepends=True)
    sections=[]
    for n,line in enumerate(lines):
        if not line.lstrip().startswith('['):continue
        try:header=tomllib.loads(line)
        except ValueError:continue
        if header:sections.append((n,header))
    eligible=[]
    for i,(start,header) in enumerate(sections):
        stop=sections[i+1][0] if i+1<len(sections) else len(lines)
        if group=='skills':
            if header.get('skills',{}).get('config')!=[{}]:continue
            try:row=tomllib.loads(''.join(lines[start:stop]))['skills']['config'][0]
            except (KeyError,ValueError,TypeError):continue
            if row.get('name')==name:eligible.append((start,stop))
        elif header.get('mcp_servers',{}).get(name)=={}:eligible.append((start,stop))
    if group=='skills':
        target=next(v for v in expected['skills']['config'] if v.get('name')==name)
        new=not any(v.get('name')==name for v in old.get('skills',{}).get('config',[]))
        addition='[[skills.config]]\nname = '+json.dumps(name,ensure_ascii=False)+'\nenabled = false\n'
    else:
        target=expected['mcp_servers'].get(name)
        new=op=='register'
        addition=tomlkit.dumps({'mcp_servers':{name:target}}) if new else ''
    if new:text+=('\n' if text.endswith('\n') else '\n\n')+addition
    else:
        if len(eligible)!=1:raise ValueError('当前配置没有可唯一定位的表格，保留原件。')
        start,stop=eligible[0]
        if op=='remove':del lines[start:stop]
        else:
            value='true' if target['enabled'] else 'false'
            matches=[]
            for n in range(start+1,stop):
                if re.fullmatch(r'\s*enabled\s*=\s*(true|false)[ \t]*(?:#.*)?\n?',lines[n]):matches.append(n)
            if len(matches)>1:raise ValueError('同名开关重复。')
            if matches:
                n=matches[0];lines[n]=re.sub(r'^(\s*enabled\s*=\s*)(true|false)',lambda m:m[1]+value,lines[n])
            else:
                if not lines[start].endswith('\n'):lines[start]+='\n'
                lines.insert(start+1,'enabled = '+value+'\n')
        text=''.join(lines)
    if tomllib.loads(text)!=expected:raise ValueError('修改可能影响其他配置，已取消。')
    return bytes_for(text,raw)

def mcp_edit(host,raw,name,op):
    fmt={'Codex':'toml','DSH':'yaml','T3':'json'}[host]
    def patch(doc):
        table=mcp_table(doc,host,op=='register')
        if op=='register':
            if any(k.casefold()==name.casefold() for k in table):raise ValueError('同名配置已存在，不能覆盖。')
            table[name]=command_for(host,name)
        elif op=='remove':
            if table.get(name)!=command_for(host,name):raise ValueError('仅可移除未被修改的本项目代理。')
            del table[name]
        else:
            if name not in table or not isinstance(table[name],dict):raise ValueError('未找到此 MCP。')
            table[name]['enabled']=op=='enable'
    if fmt=='toml':
        expected=tomllib.loads(raw.decode('utf-8-sig'));patch(expected)
        return toml_delta(raw,expected,'mcp_servers',name,op)
    return generate(fmt,raw,patch)

def codex_skill(raw,name,block):
    def patch(d):
        if 'skills' not in d:d['skills']={}
        ss=d['skills']
        if 'config' not in ss:
            ss['config']=[]
        arr=ss['config']
        if not isinstance(arr,list):raise ValueError('技能配置列表格式不支持。')
        matches=[i for i,v in enumerate(arr) if v.get('name')==name]
        if len(matches)>1:raise ValueError("同名规则重复，请在宿主里核对。")
        if matches:arr[matches[0]]['enabled']=not block
        elif block:
            arr.append(dict(name=name,enabled=False))
        else:raise ValueError('没有匹配的按名称禁用规则。')
    expected=tomllib.loads((raw or b'').decode('utf-8-sig'));patch(expected)
    return toml_delta(raw,expected,'skills',name)

def dsh_flag(raw,key):
    """Change only the one top-level DSH skill field. Never patch the body."""
    text=raw.decode('utf-8-sig').replace('\r\n','\n')
    m=re.match(r'\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)',text,re.S)
    if not m:raise ValueError('技能文件缺少 YAML 文件头。')
    doc=yaml.safe_load(m[1]);flag='disable-model-invocation'
    if not isinstance(doc,dict) or doc.get('name')!=key:raise ValueError('技能名与文件不一致。')
    enabled=doc.get(flag,False)
    if type(enabled) is not bool:raise ValueError('技能文件头中的禁用值不明确。')
    if flag in doc:
        prefix,n=re.subn(r'(?im)^(disable-model-invocation:[ \t]*)(?:true|false)([ \t]*(?:#.*)?)$',lambda x:x[1]+str(not enabled).lower()+x[2],m[1])
        if n!=1:raise ValueError('无法单独编辑调用开关，保留原件。')
    else:prefix=flag+': true\n'+m[1]
    if yaml.safe_load(prefix)!={**doc,flag:not enabled}:raise ValueError('文件头验证失败。')
    return bytes_for(text[:m.start(1)]+prefix+text[m.end(1):],raw),not enabled

def reviewed(row):
    if row.get('sourceKind')!='program' or row.get('missing'):raise ValueError('请先登记有效的 MCP 程序。')
    path=Path(row['path']).resolve(strict=True)
    cmd=str(path);args=list(row['args'])
    if path.suffix.lower()=='.py':
        cmd=str(Path(sys.executable).with_name('python.exe'));args=['-I','-B',str(path),*args]
    elif path.suffix.lower() in ('.js','.mjs','.cjs'):
        cmd=shutil.which('node.exe') or '';args=[str(path),*args]
    spec,_=engine.normalize(dict(program=cmd,args=args,cwd=row.get('cwd') or str(path.parent)))
    return spec,engine.fingerprint(spec)

@dataclass
class ConfigPaths:
    cx:Path
    ds:Path
    t3:Path
    dsh_roots:tuple
    @staticmethod
    def standard():
        from user_paths import chosen
        empty=ROOT/'unconfigured-hosts'
        return ConfigPaths(chosen('Codex','config') or empty/'codex'/'config.toml',
                    chosen('DSH','config') or empty/'dsh'/'cordis.patch.yml',
                    chosen('T3','config') or empty/'t3'/'settings.json',
                    tuple(p for p in (chosen('DSH','skills'),) if p))
    def codex_homes(self):
        raw=read(self.t3)
        if raw is None:return
        doc=plain_json(raw.decode('utf-8-sig'));seen=set()
        for n,v in doc.get('providerInstances',{}).items():
            if v.get('enabled') is False or v.get('driver')!='codex':continue
            path=v.get('config',{}).get('homePath')
            if not path:continue
            home=Path(path)
            if home.is_absolute() and home.is_relative_to(self.t3.parent/'providers') and home.resolve()==home and home not in seen and home.is_dir():
                seen.add(home);yield n,home
    def primary(self,h):return {'Codex':self.cx,'DSH':self.ds,'T3':self.t3}[h]

@dataclass
class Change:
    host:str
    key:str
    dest:Path
    before:bytes|None
    after:bytes|None
    text:str
    cohort:str
    block:bool|None=None
    rollback:bool=False
    def description(self):
        return self.text+'\n'+self.key+'\n'+str(self.dest)+'\n\n'+self.cohort+'\n\n只更改列出的项目。当前会话可回退，不重启助手。'
def atomic_write(p,before,after):
    if read(p)!=before:raise ValueError('预览后配置发生变化，已取消。请重新核对。')
    if after is None:
        p.unlink()
    else:
        if not p.parent.is_dir():raise ValueError('宿主目录不存在。')
        with tempfile.NamedTemporaryFile(dir=p.parent,prefix='.deck-',suffix='.tmp',delete=False) as f:
            tmp=Path(f.name)
            try:f.write(after);f.flush();os.fsync(f.fileno())
            except Exception:
                f.close();tmp.unlink(missing_ok=True);raise
        try:
            if read(p)!=before:raise ValueError('写入前发现配置已经变化。')
            if before is None:os.rename(tmp,p)
            else:os.replace(tmp,p)
        finally:tmp.unlink(missing_ok=True)
    if read(p)!=after:raise ValueError('写入后回读不符，请核对原文件。')

class HostSettings:
    def __init__(self,paths=None,store=None):
        self.paths=paths or ConfigPaths.standard()
        self.store=store
        self.pending={};self.undo={}
    def db(self):
        if self.store is None:self.store=engine.Store()
        return self.store
    def permit(self,h,row,confirm):
        ident=row['id'];engine.ident(h,ident)
        if h not in row.get('hosts',''):raise ValueError('请先在登记里核对适用助手。')
        spec,pin=reviewed(row)
        text=('允许 '+h+' 按需启动 '+ident+'？\n\n解释器或程序\n'+spec['program']+'\n参数\n'+json.dumps(spec['args'],ensure_ascii=False)+
              '\n工作目录\n'+spec['cwd']+'\n文件指纹\n'+pin[:24]+'…\n\n仅信任你审阅过的来源。程序会以当前账户运行，文件指纹不能替代代码审查。接入宿主需单独确认。')
        if not confirm('审阅本机 MCP',text):return result(False,'已取消。')
        self.db().permit(h,ident,spec,pin)
        return result(message='已授予本地按需启动权限。请核对是否需要把代理登记到该助手。')
    def ticket(self,c):
        now=time.monotonic()
        self.pending={t:v for t,v in self.pending.items() if v[0]>=now}
        while len(self.pending)>=24:self.pending.pop(next(iter(self.pending)))
        t=secrets.token_urlsafe(22);self.pending[t]=(now+120,c)
        out=dict(text=c.text,token=t,note=str(c.dest))
        if c.block is not None:out['block']=c.block
        return out
    def mcp_options(self,h,key,name,p,scope=None):
        raw=read(p)
        if raw is None:return []
        doc={'Codex':tomllib.loads,'T3':plain_json,'DSH':yaml.safe_load}[h](raw.decode('utf-8-sig'))
        tab=mcp_table(doc,h)
        out=[]
        if name in tab:
            row=tab[name]
            if type(row.get('enabled',True)) is not bool or 'disabled' in row:raise ValueError('该项具有其他启用规则，请在宿主端操作。')
            block=row.get('enabled',True)
            op='disable' if block else 'enable'
            label='停用' if block else '启用'
            out.append(Change(h,key,p,raw,mcp_edit(h,raw,name,op),label+' '+h+' 中的 '+name,'只影响此配置里的 MCP，已有连接可能需要重新加载。',block))
            if row==command_for(h,name):
                out.append(Change(h,key,p,raw,mcp_edit(h,raw,name,'remove'),'移除本项目代理登记','只移除本项目生成且未改动的代理配置。不会删除来源。'))
        elif self.db().trusted(h,name)[1]:
            out.append(Change(h,key,p,raw,mcp_edit(h,raw,name,'register'),'将本项目代理登记到 '+h,
                    '会添加本地 stdio 桥。宿主可在重载时查询工具，可能启动已授权的程序。原有服务不覆盖。'))
        return out
    def skill_options(self,h,key,name,source=None):
        out=[]
        if h=='DSH':
            # Check only local, non-redirected skill sources. Never edit a symlink target.
            for base in self.paths.dsh_roots:
                if not base.is_dir() or base.resolve()!=base:continue
                candidates=[Path(source)] if source else []
                for p in candidates:
                    if not p.is_relative_to(base) or p.name.lower()!='skill.md':continue
                    try:
                        if p.resolve()!=p or p.is_symlink():continue
                        with p.open('r',encoding='utf-8-sig') as f:front=f.read(1000)
                        nm=re.search(r"(?m)^name:\s*['\"]?([\w.-]{1,100})",front)
                        if not nm or nm[1]!=name:continue
                        raw=read(p)
                        data,block=dsh_flag(raw,name)
                        shared=base.parent.name=='.agents'
                        label=('关闭' if block else '允许')+'模型调用 · '+('共享目录' if shared else 'DSH 目录')+' · '+p.parent.name
                        scope=('这是多个助手共享的技能文件。其他识别该开关的助手也会受到影响。' if shared else '只修改这个 DSH 技能副本。')+'仅修改文件头 disable-model-invocation。其他同名来源和人工命令仍可能可用。'
                        out.append(Change(h,key,p,raw,data,label,scope,block))
                    except (ValueError,OSError,yaml.YAMLError):continue
        else:
            targets=[('Codex',self.paths.cx)] if h=='Codex' else [(label,dir/'config.toml') for label,dir in self.paths.codex_homes()]
            for label,p in targets:
                raw=read(p)
                if raw is None and h!='T3':continue
                doc=tomllib.loads((raw or b'').decode('utf-8-sig'))
                opts=doc.get('skills',{}).get('config',[])
                block=not any(row.get('name')==name and row.get('enabled') is False for row in opts)
                scope='仅作用于 '+label+'，按 Skill 的真实名称设置 enabled。独立路径规则保持原样，重新加载后再确认。'
                if h=='T3':scope+=' 仅限此 Codex 提供方，不影响其他 T3 提供方。'
                if raw is None:scope+=' 会在已有的提供方目录中创建 config.toml。'
                out.append(Change(h,key,p,raw,codex_skill(raw,name,block),('停用' if block else '启用')+'同名技能 · '+label,scope,block))
        return out
    def plan(self,h,key,source=None):
        if not isinstance(key,str) or ':' not in key:raise ValueError("项目标识无效。")
        kind,name=key.split(':',1);engine.ident(h,name)
        options=[]
        for (host,k,p),prev in list(self.undo.items()):
            if (host,k)==(h,key) and read(p)==prev.after:
                options.append(Change(h,key,p,prev.after,prev.before,'回退 · '+prev.text,prev.cohort,None,True))
        if kind=='Skill':
            options.extend(self.skill_options(h,key,name,source))
            note='按文件或提供方逐项确认。其他同名来源、独立工具和已经加载的会话可能仍可使用。'
        elif kind=='MCP':
            options.extend(self.mcp_options(h,key,name,self.paths.primary(h)))
            note='按此助手的 MCP 配置处理。保存后请在合适时间重新加载，面板不会重启软件。'
        else:raise ValueError('未知类型。')
        if not options:note='没找到可单独操作的宿主登记。可保留面板选择，或先审阅并接入本地 MCP 程序。' if kind=='MCP' else '未找到可编辑的独立技能文件或提供方。面板禁用和消息约束仍可使用。'
        return result(items=[self.ticket(c) for c in options],message=note)
    def commit(self,h,t,confirm):
        pending=self.pending.pop(t,None)
        if not pending or pending[0]<time.monotonic() or pending[1].host!=h:raise ValueError('确认已失效，请重新预览。')
        c=pending[1]
        if not confirm('确认宿主设置',c.description()):return result(False,'已取消。宿主设置未改动。')
        idx=(h,c.key,c.dest)
        if c.after is not None and c.before is None and c.dest.name!='config.toml':raise ValueError('不允许创建该文件。')
        atomic_write(c.dest,c.before,c.after)
        if c.rollback:self.undo.pop(idx,None)
        else:
            self.undo[idx]=c
            while len(self.undo)>16:self.undo.pop(next(iter(self.undo)))
        return result(message='已写入并回读 '+h+' 设置。实际加载需在宿主确认，当前会话可从「宿主设置」回退。' if not c.rollback else '已回读确认恢复原文件。面板的选择和禁用可另行调整。')
