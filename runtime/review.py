"""Run locally in an interactive console. No write access from QWebChannel."""
import argparse,json,sys
from pathlib import Path
if __package__:
    from .engine import Store,ident,normalize,fingerprint,ROOT
else:
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from engine import Store,ident,normalize,fingerprint,ROOT

def preview(h,k):
    ident(h,k); argv=["-I","-B",str(ROOT/"bridge.py"),"--host",h,"--id",k]
    cmd=sys.executable
    if h in ("Codex","T3"):
        example="[mcp_servers."+json.dumps(k,ensure_ascii=False)+"]\ncommand = "+json.dumps(cmd,ensure_ascii=False)+"\nargs = "+json.dumps(argv,ensure_ascii=False)
    else:example=json.dumps({"command":cmd,"args":argv},ensure_ascii=False,indent=2)
    return example

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("op",choices=("trust","revoke","preview"));ap.add_argument("host");ap.add_argument("id");ap.add_argument("spec",nargs="?")
    a=ap.parse_args();ident(a.host,a.id)
    if a.op=="preview":print(preview(a.host,a.id));return
    if not sys.stdin.isatty():raise SystemExit("请从本机交互终端确认；不接受管道自动批准。")
    st=Store()
    if a.op=="revoke":
        if input("输入 REVOKE 撤销此端的批准和后续请求：")=="REVOKE":st.revoke(a.host,a.id);print("已撤销")
        return
    if not a.spec:raise SystemExit("需要仅含 program、args、cwd 的本机 JSON")
    try:
        path=Path(a.spec)
        if path.stat().st_size>16384:raise ValueError()
        s,_=normalize(json.loads(path.read_text(encoding="utf-8-sig")));pin=fingerprint(s)
    except Exception:raise SystemExit("拒绝：文件/参数/格式不受支持；勿在参数放凭据。")
    print("仅在本机审阅。工具获得当前用户权限；审核脚本、依赖、参数、工作目录。")
    print(json.dumps({"host":a.host,"id":a.id,**s,"fingerprint":pin},ensure_ascii=False,indent=2))
    if input("确认上述代码可信且参数不含秘密，输入指纹末12位：").strip()!=pin[-12:]:raise SystemExit("没有授权")
    st.permit(a.host,a.id,s,pin);print("仅保存项目内批准。未运行服务，未写入宿主。")
if __name__=="__main__":main()
