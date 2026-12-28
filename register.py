"""Manual registration only. No execution, host configuration, or external scan."""
import argparse, json, pathlib, sys
ROOT=pathlib.Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'hosts'))
from manual import ManualCatalog
def prepare(reg,kind,path):
    reg.grant(path)
    return reg.inspect(kind,path)
def public(rows):
    return [{k:r[k] for k in ('id','kind','label','desc') if k in r} for r in rows]
def register(reg,rows,ident,kind,label,group,host):
    matches=[r for r in rows if r['id']==ident]
    if len(matches)!=1:raise ValueError('请核对唯一 ID。')
    row=dict(matches[0]);row.update(key=row['kind']+':'+ident,sourceKind='skill' if kind in ('skill','folder') else kind,hosts=host,args=[],cwd='',links=[],group=group,label=label or row['label'])
    reg.save(row)
    return dict(ok=True,kind=row['kind'],id=ident,registeredOnly=True)
def main():
    ap=argparse.ArgumentParser(description='手动登记技能与 MCP，不启动、不安装、不推送。')
    ap.add_argument('operation',choices=['preview','register']);ap.add_argument('--kind',choices=['skill','folder','mcp','program'],required=True);ap.add_argument('--path',required=True)
    ap.add_argument('--id');ap.add_argument('--label');ap.add_argument('--group',default='手动添加');ap.add_argument('--host',choices=['Codex','DSH','T3','Codex、DSH、T3'],default='Codex、DSH、T3')
    a=ap.parse_args()
    try:
        reg=ManualCatalog(ROOT/'hosts/manual-items.json',[])
        rows=prepare(reg,a.kind,a.path)
        print(json.dumps({'items':public(rows),'executed':False},ensure_ascii=False))
        if a.operation=='preview':return 0
        if not a.id or not sys.stdin.isatty():raise ValueError('写入需用户在终端确认。AI 可先预览，再请用户确认；无自动确认选项。')
        if input('只登记 ID '+a.id+'，不执行或修改宿主。输入该 ID 确认：').strip()!=a.id:raise ValueError('已取消。')
        from PyQt5.QtCore import QCoreApplication,QLockFile
        app=QCoreApplication([]);lock=QLockFile(str(ROOT/'hosts/panel.lock'))
        if not lock.tryLock(80):raise ValueError('面板正在运行；请改用面板手动添加，避免并发覆盖。')
        try:
            after=prepare(reg,a.kind,a.path)
            if public(after)!=public(rows):raise ValueError('来源变化，请重新预览。')
            print(json.dumps(register(reg,after,a.id,a.kind,a.label,a.group,a.host),ensure_ascii=False))
        finally:lock.unlock()
        return 0
    except (OSError,ValueError,TypeError):print('登记未完成：请检查路径、ID、配置格式或权限。',file=sys.stderr);return 2
if __name__=='__main__':sys.exit(main())
