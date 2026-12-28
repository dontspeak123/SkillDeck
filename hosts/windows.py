"""Read-only Windows discovery. No focus, keyboard, or UIA writes."""
import ctypes as ct, os
from ctypes import wintypes as wt
from pathlib import PureWindowsPath
from guard import Window,Evidence,HOSTS
def classify(path):
    from user_paths import exe_map
    p=str(path).replace("/", "\\").casefold()
    matches=[h for h,exe in exe_map().items() if p==exe]
    return matches[0] if len(matches)==1 else ""
if os.name=="nt":
    u=ct.WinDLL("user32",use_last_error=True); k=ct.WinDLL("kernel32",use_last_error=True)
    CB=ct.WINFUNCTYPE(wt.BOOL,wt.HWND,wt.LPARAM)
    class GTI(ct.Structure):
        _fields_=[("cbSize",wt.DWORD),("flags",wt.DWORD)]+[(n,wt.HWND) for n in ("hwndActive","hwndFocus","hwndCapture","hwndMenuOwner","hwndMoveSize","hwndCaret")]+[("rcCaret",wt.RECT)]
    for obj,defs in [(u,[("GetForegroundWindow",[],wt.HWND),("GetWindowThreadProcessId",[wt.HWND,ct.POINTER(wt.DWORD)],wt.DWORD),("IsWindowVisible",[wt.HWND],wt.BOOL),("IsIconic",[wt.HWND],wt.BOOL),("GetWindowRect",[wt.HWND,ct.POINTER(wt.RECT)],wt.BOOL),("GetGUIThreadInfo",[wt.DWORD,ct.POINTER(GTI)],wt.BOOL),("EnumWindows",[CB,wt.LPARAM],wt.BOOL),("GetWindowTextLengthW",[wt.HWND],ct.c_int),("GetAncestor",[wt.HWND,wt.UINT],wt.HWND)]),(k,[("OpenProcess",[wt.DWORD,wt.BOOL,wt.DWORD],wt.HANDLE),("QueryFullProcessImageNameW",[wt.HANDLE,wt.DWORD,wt.LPWSTR,ct.POINTER(wt.DWORD)],wt.BOOL),("GetProcessTimes",[wt.HANDLE]+[ct.POINTER(wt.FILETIME)]*4,wt.BOOL),("CloseHandle",[wt.HANDLE],wt.BOOL)])]:
        for name,args,result in defs:
            m=getattr(obj,name);m.argtypes=args;m.restype=result
def identity(pid):
    h=k.OpenProcess(0x1000,False,pid)
    if not h:return ()
    try:
        n=wt.DWORD(32768);buf=ct.create_unicode_buffer(n.value);times=[wt.FILETIME() for _ in range(4)]
        if not k.QueryFullProcessImageNameW(h,0,buf,ct.byref(n)) or not k.GetProcessTimes(h,*(ct.byref(t) for t in times)):return ()
        return (buf.value,(times[0].dwHighDateTime<<32)|times[0].dwLowDateTime)
    finally:k.CloseHandle(h)
def snapshot(hwnd):
    from user_paths import exe_map
    if os.name!="nt" or not hwnd or not exe_map():return None
    pid=wt.DWORD();tid=u.GetWindowThreadProcessId(hwnd,ct.byref(pid));ident=identity(pid.value)
    host=classify(ident[0]) if ident else ""
    if not host:return None
    r=wt.RECT()
    if not u.GetWindowRect(hwnd,ct.byref(r)):return None
    g=GTI();g.cbSize=ct.sizeof(GTI)
    focus=int(g.hwndFocus or 0) if u.GetGUIThreadInfo(tid,ct.byref(g)) else 0
    if focus and int(u.GetAncestor(focus,2) or 0)!=int(hwnd):focus=0
    return Window(host,int(hwnd),pid.value,tid,ident,(r.left,r.top,r.right,r.bottom),focus,bool(u.IsIconic(hwnd)),bool(u.IsWindowVisible(hwnd)))
def foreground():return snapshot(u.GetForegroundWindow()) if os.name=="nt" else None
def visible_windows():
    from user_paths import exe_map
    if os.name!="nt" or not exe_map():return []
    result=[]
    @CB
    def visit(hwnd,_):
        if u.IsWindowVisible(hwnd) and u.GetWindowTextLengthW(hwnd)>0:
            w=snapshot(hwnd)
            if w:result.append(w)
        return True
    u.EnumWindows(visit,0);return result
class ReadOnlyDriver:
    def verify(self,host):
        w=foreground();return Evidence(w,True,False,False,False) if w and w.host==host else None
    def fill_if_unchanged(self,e,text):return False
    def send_if_unchanged(self,e,text):return False
if __name__=="__main__":
    ws=visible_windows();a=foreground()
    for host in HOSTS:print(host,"visible",sum(w.host==host for w in ws),"minimized",sum(w.host==host and w.minimized for w in ws),"foreground",bool(a and a.host==host))

