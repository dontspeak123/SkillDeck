"""Read-only discovery + single-use delivery via a scoped UI Automation element.
No keyboard hooks, global keys, clipboard fallback, injection, or network access.
"""
from dataclasses import dataclass
import ctypes as ct
from ctypes import wintypes as wt
import os, time, secrets, threading
from windows import u, snapshot, visible_windows

u.SetForegroundWindow.argtypes=[wt.HWND]
u.SetForegroundWindow.restype=wt.BOOL
u.GetWindowTextW.argtypes=[wt.HWND,wt.LPWSTR,ct.c_int]
imm=ct.WinDLL('imm32')
imm.ImmGetContext.argtypes=[wt.HWND];imm.ImmGetContext.restype=wt.HANDLE
imm.ImmGetCompositionStringW.argtypes=[wt.HANDLE,wt.DWORD,ct.c_void_p,wt.DWORD]
imm.ImmReleaseContext.argtypes=[wt.HWND,wt.HANDLE]
def composing(hwnd):
    ctx=imm.ImmGetContext(hwnd)
    if not ctx:return False
    try:return imm.ImmGetCompositionStringW(ctx,8,None,0)>0
    finally:imm.ImmReleaseContext(hwnd,ctx)
def title_sig(hwnd):
    title=ct.create_unicode_buffer(1024)
    u.GetWindowTextW(hwnd,title,len(title))
    return hash(title.value)
def editor_match(host,cls,name):
    tokens=cls.split()
    if host=='DSH':
        return any(t.endswith('_input') for t in tokens) and any(t in name.lower() for t in ('发消息','创建任务','send message','type a message','发送消息'))
    if host=='T3':return 'ProseMirror' in tokens and 'composer-tiptap' in tokens
    return host=='Codex' and 'ProseMirror' in tokens and any(t in name.lower() for t in ('codex','追问','继续提问','follow-up','follow up','发送消息','描述任务','ask','下一步','要求更改','add a message'))
def empty(s):return s in ('','\n','\r\n','\u200b')
def norm(s):return s.replace('\r\n','\n').replace('\r','\n').rstrip('\n')
def rect(e):
    b=e.CurrentBoundingRectangle;return b.left,b.top,b.right,b.bottom
class Stop(Exception):pass
@dataclass
class Target:
    hwnd:int
    host:str
    signature:tuple
    bounds:tuple
    token:str
    blank:bool
    seen:float
    busy:bool=False
class UIA:
    def __init__(self):
        import comtypes,comtypes.client
        comtypes.CoInitialize()
        self.m=comtypes.client.GetModule('UIAutomationCore.dll')
        self.a=comtypes.client.CreateObject(self.m.CUIAutomation,interface=self.m.IUIAutomation)
    def all(self,node,kind):
        xs=node.FindAll(4,self.a.CreatePropertyCondition(30003,kind))
        for i in range(min(xs.Length,256)):
            yield xs.GetElement(i)
    def inspect(self,w,probe=False):
        if not w or (not probe and not w.valid):raise Stop('窗口已关闭、隐藏或最小化。')
        root=self.a.ElementFromHandle(w.hwnd)
        if root.CurrentProcessId!=w.pid:raise Stop('进程已切换。')
        candidates=[]
        for e in self.all(root,50004):
            if e.CurrentIsPassword or e.CurrentIsOffscreen or not e.CurrentIsEnabled or not e.CurrentIsKeyboardFocusable:continue
            if not editor_match(w.host,e.CurrentClassName,e.CurrentName or ''):continue
            x,y,r,b=rect(e)
            if r-x<180 or b-y<12:continue
            try:v=e.GetCurrentPattern(10002).QueryInterface(self.m.IUIAutomationValuePattern)
            except Exception:continue
            if not v.CurrentIsReadOnly:candidates.append((e,v))
        if len(candidates)!=1:raise Stop('未找到唯一可写的聊天框，请打开目标会话并关闭搜索或对话框。')
        e,v=candidates[0]
        parents=[];parent=e
        for _ in range(3):
            parent=self.a.ControlViewWalker.GetParentElement(parent)
            if not parent:break
            parents.append(tuple(parent.GetRuntimeId()))
        signature=(w.identity,w.pid,w.hwnd,title_sig(w.hwnd),tuple(e.GetRuntimeId()),tuple(parents),hash(e.CurrentName or ''))
        return signature,e,v
    def action(self,e):
        x,y,r,b=rect(e)
        parent=e
        for _ in range(4):
            parent=self.a.ControlViewWalker.GetParentElement(parent)
            if not parent:break
            matches=[]
            for btn in self.all(parent,50000):
                if btn.CurrentIsOffscreen:continue
                title=(btn.CurrentName or '').strip().lower()
                l,t,r2,b2=rect(btn)
                if not (x-110<l<r+210 and y-35<t<b+125):continue
                if btn.CurrentIsEnabled and title in ('停止','停止生成','stop','stop generating','取消生成','中断','暂停生成'):raise Stop('宿主正在工作，未提交。')
                title=title.split(' (enter)')[0].split('（enter）')[0].strip()
                if title in ('发送','发送消息','发送信息','send a message','发送提示','发送提示词','send','send message','send prompt','提交消息','提交提示','submit prompt','send now','立即发送'):
                    matches.append(btn)
            if len(matches)>1:raise Stop('存在多个发送按钮，已取消自动发送。')
            if matches:return matches[0] if matches[0].CurrentIsEnabled else None
        return None
    def focused(self,e):
        f=self.a.GetFocusedElement()
        return bool(f and self.a.CompareElements(f,e))
    def invoke(self,button):
        button.GetCurrentPattern(10000).QueryInterface(self.m.IUIAutomationInvokePattern).Invoke()

class Native:
    """A binding belongs to one editor. Never reuse a token after an action."""
    def __init__(self,owner,api=None):
        self.owner=owner;self.api=api;self.target=None;self.error='请先切到一个聊天窗口。'
        self.lock=threading.RLock()
    def backend(self):
        if self.api is None:self.api=UIA()
        return self.api
    def scan(self,hwnd):
        w=snapshot(hwnd)
        if not w or not w.valid or u.GetForegroundWindow()!=hwnd:return None
        try:
            sig,e,v=self.backend().inspect(w)
            box=rect(e);blank=empty(v.CurrentValue);busy=False
            try:self.backend().action(e)
            except Stop:busy=True
            if u.GetForegroundWindow()!=hwnd:return None
            with self.lock:
                prev=self.target
                tok=prev.token if prev and prev.signature==sig and prev.blank==blank else secrets.token_urlsafe(20)
                self.target=Target(hwnd,w.host,sig,box,tok,blank,time.monotonic(),busy)
                self.error=('宿主忙碌或发送按钮有歧义，可稍后发送。' if busy else '') if blank else '原框已有内容，保留草稿。'
                return self.target
        except Exception as ex:
            with self.lock:
                if u.GetForegroundWindow()==hwnd:
                    self.target=None; self.error=str(ex) if isinstance(ex,Stop) else '当前聊天框无法读取，仍可手动复制。'
            return None
    def recheck(self,previous):
        """Only refresh the already-bound host. Never discover a new host behind the panel."""
        if u.GetForegroundWindow()!=self.owner or self.target is not previous:return
        try:
            w=snapshot(previous.hwnd)
            if not w or not w.valid:raise Stop("原会话已隐藏。")
            sig,e,v=self.backend().inspect(w)
            if sig!=previous.signature:raise Stop("会话发生变化，请切回目标窗口重新定位。")
            busy=False
            try:self.backend().action(e)
            except Stop:busy=True
            blank=empty(v.CurrentValue)
            token=previous.token if previous.blank==blank else secrets.token_urlsafe(20)
            updated=Target(w.hwnd,w.host,sig,rect(e),token,blank,time.monotonic(),busy)
            error=('宿主正在工作。' if busy else '') if blank else '原框已有内容，保留草稿。'
        except Exception as ex:
            updated=None
            error=str(ex) if isinstance(ex,Stop) else '无法核对原会话，请返回助手窗口。'
        with self.lock:
            if self.target is previous and u.GetForegroundWindow()==self.owner:
                self.target=updated;self.error=error
    def check(self,t,focused=False):
        if u.GetForegroundWindow()!=t.hwnd:raise Stop('焦点已切换，没有继续操作。')
        win=snapshot(t.hwnd)
        if not win or win.host!=t.host or not win.valid or composing(win.focus):raise Stop('窗口或输入法状态变化，请重新定位。')
        sig,e,v=self.backend().inspect(win)
        if sig!=t.signature:raise Stop('会话或聊天框已切换，请重新定位。')
        if focused and not self.backend().focused(e):raise Stop('焦点不在目标输入框。')
        return e,v
    def deliver(self,host,token,text,send):
        filled=False;attempted=False;invoked=False
        with self.lock:
            t=self.target
            if not t or not token or t.token!=token or t.host!=host or not t.blank or (send and t.busy):
                return False,False,'没有有效绑定，或原框有草稿。不会覆盖。'
            self.target=None
        try:
            if not isinstance(text,str) or not text.strip() or len(text)>64000 or '\0' in text:raise Stop('消息为空或超过 64000 字符。')
            if u.GetForegroundWindow()!=self.owner:raise Stop('请在助手框内主动提交。')
            w=snapshot(t.hwnd)
            if not w or not w.valid or w.identity!=t.signature[0]:raise Stop('目标窗口已变化。')
            if u.GetForegroundWindow()!=self.owner or not u.SetForegroundWindow(t.hwnd):raise Stop('无法切回目标窗口，请主动选中原输入框。')
            time.sleep(.085)
            e,v=self.check(t)
            if not empty(v.CurrentValue):raise Stop('原框已有草稿，未覆盖。')
            e.SetFocus()
            time.sleep(.07)
            e,v=self.check(t,True)
            if send:self.backend().action(e) # reject a busy host before writing
            if not empty(v.CurrentValue) or u.GetForegroundWindow()!=t.hwnd:raise Stop('原草稿或焦点发生变化，未写入。')
            attempted=True
            v.SetValue(text)
            end=time.monotonic()+2.5
            while time.monotonic()<end:
                time.sleep(.08)
                e,v=self.check(t,True)
                if norm(v.CurrentValue)==norm(text):
                    filled=True
                    if not send:return True,False,'已填入原聊天框，尚未发送。'
                    btn=self.backend().action(e)
                    if btn:
                        if not self.backend().focused(e) or u.GetForegroundWindow()!=t.hwnd or norm(v.CurrentValue)!=norm(text):raise Stop('输入发生变化，未发送。')
                        self.backend().invoke(btn)
                        invoked=True
                        for _ in range(16):
                            time.sleep(.09)
                            e,v=self.check(t)
                            if empty(v.CurrentValue):return True,True,'已点击原生发送，原输入框已清空。'
                        raise Stop('已点击发送，未确认清空，请先核对，勿重复发送。')
                elif not empty(v.CurrentValue):raise Stop('原框回读不一致，未发送。')
            raise Stop('未找到已启用的发送按钮，请查看原框。' if filled else '原框未接受文字，请复制后手动粘贴。')
        except Exception as ex:
            msg=str(ex) if isinstance(ex,Stop) else ('交接未确认，先检查原输入框，勿重复发送。' if attempted else '目标暂不可用，草稿仍在。')
            return filled,False,("已点击发送，未确认清空，请先核对，勿重复发送。" if invoked else msg)
if __name__=='__main__':
    a=UIA()
    for w in visible_windows():
        try:
            sig,e,v=a.inspect(w,probe=True)
            print(w.host,'editor OK',e.CurrentClassName,'minimized',w.minimized,'writable',not v.CurrentIsReadOnly)
        except Stop as ex:print(w.host,str(ex))
