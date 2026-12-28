"""Single-use binding and fail-closed guarded handoff."""
from dataclasses import dataclass
import secrets, time
HOSTS=("Codex","DSH","T3")
@dataclass(frozen=True)
class Window:
    host:str; hwnd:int; pid:int; tid:int; identity:tuple; rect:tuple
    focus:int=0; minimized:bool=False; visible:bool=True
    @property
    def valid(self):
        return (self.host in HOSTS and min(self.hwnd,self.pid,self.tid)>0 and
                bool(self.identity) and self.visible and not self.minimized and
                len(self.rect)==4 and self.rect[2]>self.rect[0] and self.rect[3]>self.rect[1])
    @property
    def fingerprint(self):
        return (self.host,self.hwnd,self.pid,self.tid,self.identity,self.rect,self.focus)
@dataclass(frozen=True)
class Evidence:
    window:Window; foreground:bool; focused_input:bool; empty_draft:bool; ime_clear:bool
    @property
    def safe(self):
        return (self.window.valid and self.window.focus>0 and self.foreground and
                self.focused_input is True and self.empty_draft is True and self.ime_clear is True)
class Binding:
    def __init__(self,clock=time.monotonic): self.clock=clock; self.selected=""; self.record=None
    def select(self,host):
        if host not in HOSTS: raise ValueError("请选择 Agent。")
        self.selected,self.record=host,None
    def observe(self,w):
        if not w or not w.valid or w.host!=self.selected:
            self.record=None; return ""
        if self.record and self.record[1]==w.fingerprint and self.record[2]>self.clock():return self.record[0]
        token=secrets.token_urlsafe(24);self.record=(token,w.fingerprint,self.clock()+20);return token
    def take(self,host,token,w):
        record,self.record=self.record,None
        return bool(record and host==self.selected and w and w.valid and isinstance(token,str) and
                    secrets.compare_digest(token,record[0]) and record[1]==w.fingerprint and self.clock()<record[2])
def handoff(binding,driver,host,token,text,send=False):
    e=driver.verify(host)
    if not binding.take(host,token,e.window if e else None):
        return False,False,"绑定过期或窗口变化，请复制后手工粘贴。"
    if not e.safe:return False,False,"无法证明输入焦点、空草稿与中文输入法状态，未写入。"
    if not driver.fill_if_unchanged(e,text):return False,False,"写入条件变化，未确认写入。"
    a=driver.verify(host)
    if not a or not a.window.valid or a.window.fingerprint!=e.window.fingerprint or not a.foreground or not a.focused_input or not a.ime_clear:
        return True,False,"保留草稿，窗口或输入状态变化，未发送。"
    if not send:return True,False,"已写入草稿，请自行发送。"
    if not driver.send_if_unchanged(a,text):return True,False,"草稿状态变化，未发送。"
    return True,True,"已通过受验证的目标提交。"

