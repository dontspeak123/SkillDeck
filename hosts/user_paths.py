"""Only explicit paths chosen in the local dialog. No home, drive, or process discovery."""
from pathlib import Path
import json, os, tempfile
HERE=Path(__file__).resolve().parent
FILE=HERE/'host-paths.json'
HOSTS=('Codex','DSH','T3')
def load():
    try:
        if FILE.is_symlink() or FILE.resolve()!=FILE.absolute() or not FILE.is_file() or FILE.stat().st_size>20000: return {}
        r=json.loads(FILE.read_text('utf8'))
        return r if isinstance(r,dict) else {}
    except (OSError,ValueError):return {}
def valid(path,kind):
    if not isinstance(path,str) or not Path(path).is_absolute() or path.startswith(('//','\\\\')) or len(path)>500:raise ValueError('只支持明确选择的本机路径。')
    p=Path(path)
    if p.resolve()!=p.absolute() or p.is_symlink():raise ValueError('不允许重定向路径。')
    if kind=='dir' and not p.is_dir() or kind!='dir' and not p.is_file():raise ValueError('所选路径不存在。')
    if kind=='exe' and p.suffix.lower()!='.exe':raise ValueError('请选择宿主可执行文件。')
    if kind=='config' and p.suffix.lower() not in ('.json','.toml','.yml','.yaml'):raise ValueError('配置格式未识别。')
    return str(p)
def save(section, fields):
    if section not in (*HOSTS,'workbench'):raise ValueError('宿主无效。')
    kinds={'exe':'exe','config':'config','skills':'dir'} if section in HOSTS else {'base':'dir','rules':'config'}
    if not fields or set(fields)-set(kinds):raise ValueError('未选择受支持的字段。')
    d=load(); old=d.get(section,{})
    if not isinstance(old,dict):old={}
    d[section]={**{k:v for k,v in old.items() if k in kinds},**{k:valid(v,kinds[k]) for k,v in fields.items()}}
    if FILE.is_symlink() or FILE.resolve()!=FILE.absolute():raise ValueError('登记文件路径异常。')
    with tempfile.NamedTemporaryFile(dir=HERE,prefix='.paths-',delete=False) as f:
        tmp=Path(f.name);f.write(json.dumps(d,ensure_ascii=False,indent=2).encode('utf8'));f.flush();os.fsync(f.fileno())
    try:os.replace(tmp,FILE)
    finally:tmp.unlink(missing_ok=True)
def chosen(section,key):
    v=load().get(section,{})
    if not isinstance(v,dict) or not isinstance(v.get(key),str):return None
    kind={'exe':'exe','config':'config','skills':'dir','base':'dir','rules':'config'}[key]
    try:return Path(valid(v[key],kind))
    except (OSError,ValueError):return None
def exe_map():
    return {h:str(p).replace('/','\\').casefold() for h in HOSTS if (p:=chosen(h,'exe'))}
