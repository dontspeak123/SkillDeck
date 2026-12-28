"""Optional copy of a reviewed, manually selected skill. Does not execute the skill."""
from pathlib import Path
from dataclasses import dataclass
import secrets,time,os,hashlib,tempfile,re,shutil,yaml,json
from session import result

INCLUDE={'references','scripts','assets','agents','examples','templates'}
@dataclass
class Bundle:
    source:Path
    dest:Path
    digest:str
    files:int
    size:int
    label:str
    name:str
    host:str
    extra:bool

def inventory(src,name):
    if not src.is_absolute() or src.suffix.lower()!='.md' or src.is_symlink() or src.resolve()!=src:
        raise ValueError('请使用本机原始技能文件。')
    root=src.parent
    files={};total=0;extra=False
    def add(f):
        nonlocal total
        if not f.is_file() or f.is_symlink() or f.resolve()!=f or not f.is_relative_to(root):raise ValueError('资源含链接或路径异常。')
        if len(files)>=240 or f.stat().st_size>8_388_608:raise ValueError('技能文件过大或数量过多。')
        if f.name.lower() in {'credentials.json','auth.json','id_rsa','.npmrc'} or f.suffix.lower() in {'.pem','.pfx','.key'} or f.name.startswith('.env'):
            raise ValueError('资源包含私有配置，请先分离。')
        b=f.read_bytes();total+=len(b)
        if total>25_165_824:raise ValueError('技能总大小超过 24 MB。')
        files[f.relative_to(root).as_posix()]=b
    add(src)
    text=files[src.name].decode('utf-8-sig').replace('\r\n','\n')
    m=re.match(r'^---[ \t]*\n(.*?)\n---[ \t]*(?:\n|$)',text,re.S)
    if not m or len(m[1])>16000:raise ValueError('缺少有效技能文件头。')
    info=yaml.safe_load(m[1])
    if not isinstance(info,dict) or info.get('name')!=name or not isinstance(info.get('description'),str) or not info['description'].strip():
        raise ValueError('请核对来源中的真实名称和用途描述。')
    for p in (root.iterdir() if src.name.lower()=='skill.md' else []):
        if p==src:continue
        if p.name not in INCLUDE:extra=True;continue
        if not p.is_dir() or p.is_symlink() or p.resolve()!=p:raise ValueError('包含重定向资源。')
        for base,ds,fs in os.walk(p,followlinks=False):
            parent=Path(base)
            if len(parent.relative_to(p).parts)>9:raise ValueError('资源层级过深。')
            for dn in ds:
                child=parent/dn
                if child.is_symlink() or child.resolve()!=child:raise ValueError('资源目录中存在链接。')
            for file in fs:add(parent/file)
    out=hashlib.sha256()
    for k,v in sorted(files.items()):
        out.update(k.encode('utf8'));out.update(b'\0');out.update(hashlib.sha256(v).digest())
    return files,out.hexdigest(),total,extra

def ready_bundle(src,name,host):
    files,_,_,extra=inventory(src,name)
    files['SKILL.md']=files.pop(src.name)
    exposed=name
    if host=='DSH' and not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*',name):
        exposed=re.sub('[^a-z0-9]+','-',name.lower()).strip('-')
        if not exposed:raise ValueError('DSH 需要英文小写、数字与连字符组成的名称。')
        data=files['SKILL.md'].decode('utf-8-sig')
        header,matched=re.subn(r"""(?m)^name:[ \t]*['"]?"""+re.escape(name)+r"""['"]?[ \t]*(?=\r?$)""",'name: '+exposed,data,count=1)
        if not matched:raise ValueError('无法单独调整副本的技能名，保留原文件。')
        files['SKILL.md']=header.encode('utf8')
        files['.agentdeck-skill.json']=json.dumps({'canonical':name},ensure_ascii=False).encode('utf8')
    dig=hashlib.sha256()
    for k,v in sorted(files.items()):dig.update(k.encode('utf8')+b'\0'+hashlib.sha256(v).digest())
    return files,dig.hexdigest(),sum(map(len,files.values())),extra,exposed

class Installer:
    def __init__(self,paths):
        self.paths=paths;self.tickets={}
    def locations(self,h):
        if h=='Codex':yield 'Codex',self.paths.cx.parent/'skills'
        elif h=='DSH':
            for p in self.paths.dsh_roots:yield 'DSH 个人目录',p
        elif h=='T3':
            for n,p in self.paths.codex_homes():yield 'T3 · '+n,p/'skills'
    def plan(self,h,it):
        if it.get('sourceKind')!='skill' or it.get('missing') or h not in it.get('hosts',''):raise ValueError('请先核对技能位置和适用助手。')
        src=Path(it['path']);name=it['id']
        if not re.fullmatch(r'[\w][\w.-]{0,95}',name) or '..' in name or name.endswith('.') or os.path.isreserved(name):raise ValueError('名称不能作为目录名。')
        files,digest,size,extra,exposed=ready_bundle(src,name,h)
        items=[];self.tickets.clear()
        for label,d in self.locations(h):
            if not d.is_dir() or d.resolve()!=d.absolute():continue
            dest=d/exposed
            if (src.name.lower()=='skill.md' and dest.is_relative_to(src.parent)) or dest.exists() or dest.is_symlink() or dest.resolve()!=dest:continue
            if exposed!=name:label+='（副本名 '+exposed+'）'
            c=Bundle(src,dest,digest,len(files),size,label,name,h,extra)
            tok=secrets.token_urlsafe(18);self.tickets[tok]=(time.monotonic()+120,c)
            items.append(dict(token=tok,text='复制到 '+label,note=str(dest)))
        msg='将复制技能说明与标准资源目录。原文件和现有安装不动，需再确认。' if items else '没有可用的新目标。可能已有同名目录，或本机该提供方尚未初始化。'
        return result(items=items,message=msg)
    def commit(self,h,token,confirm):
        rec=self.tickets.pop(token,None)
        if not rec or rec[0]<time.monotonic() or rec[1].host!=h:raise ValueError('安装预览已失效。')
        c=rec[1]
        text='把 '+c.name+' 安装到 '+c.label+'？\n\n来源\n'+str(c.source.parent)+'\n目标\n'+str(c.dest)+f'\n\n共 {c.files} 个文件，{c.size} 字节。包括 SKILL.md 和标准资源目录。'
        if c.extra:text+='\n有其他顶层文件将被跳过，依赖这些文件的技能可能无法完整工作。'
        text+='\n请只安装核对过的技能。宿主可能加载其中的说明和脚本。面板不会执行脚本或重启软件。'
        if not confirm('确认安装本地技能',text):return result(False,'取消安装。')
        files,digest,_,_,exposed=ready_bundle(c.source,c.name,h)
        dest=c.dest
        if digest!=c.digest or dest.exists() or dest.is_symlink() or dest.resolve()!=dest:raise ValueError('来源或安装目标发生变化，取消复制。')
        if dest not in (d/exposed for _,d in self.locations(h)):raise ValueError('提供方发生变化。')
        stage=Path(tempfile.mkdtemp(dir=dest.parent,prefix='.agentdeck-'))
        try:
            for rel,data in files.items():
                target=stage/rel
                target.parent.mkdir(parents=True,exist_ok=True)
                with target.open('xb') as f:f.write(data)
            if any((stage/rel).read_bytes()!=value for rel,value in files.items()):raise ValueError('副本校验未通过。')
            inventory(stage/'SKILL.md',exposed)
            # Windows rename refuses to overwrite an existing destination.
            if dest.exists() or dest.resolve()!=dest:raise ValueError('目标有新文件，未覆盖。')
            stage.rename(dest)
        finally:
            if stage.exists() and stage.resolve().parent==dest.parent and stage.name.startswith('.agentdeck-'):shutil.rmtree(stage)
        return result(message='副本已核验。请在助手里确认是否加载。删除面板登记不会删除安装的副本。')
