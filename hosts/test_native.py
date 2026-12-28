"""Run the production Native.deliver state machine without any real window."""
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import native
from guard import Window

class Fixture:
    def __init__(self):
        self.letter='';self.focus=False;self.calls=[];self.sent=[];self.id=1;self.fg=10
        self.edit=SimpleNamespace(CurrentBoundingRectangle=SimpleNamespace(left=8,top=10,right=600,bottom=50),SetFocus=self.activate)
        self.busy=False;self.ignore=False;self.owner=20;self.active=True
    @property
    def CurrentValue(self):return self.letter
    def SetValue(self,text):
        self.calls.append(text);self.letter=text
    def activate(self):self.focus=True
    def inspect(self,w):
        return (w.identity,self.id),self.edit,self
    def action(self,e):
        if self.busy:raise native.Stop("宿主正在工作")
        return 'local-button'
    def focused(self,e):return self.focus and e is self.edit
    def invoke(self,b):
        if b!='local-button':raise AssertionError('unexpected action')
        self.sent.append(self.letter)
        if not self.ignore:self.letter=''
    def window(self,h):return Window(self.host,h,42,43,('fixture',self.pid),(1,2,1024,700),h,not self.active,True)
    def GetForegroundWindow(self):return self.fg
    def SetForegroundWindow(self,h):self.fg=h;return True

class Handoff(unittest.TestCase):
    def setUp(self):
        self.f=Fixture();self.f.host='Codex';self.f.pid=1
        for p in [patch.object(native,'snapshot',self.f.window),patch.object(native,'u',self.f),
                  patch.object(native,'composing',lambda hwnd:False),patch.object(native.time,'sleep',lambda t:None)]:
            p.start();self.addCleanup(p.stop)
        self.agent=native.Native(20,self.f);self.text='第一行\n第二行 中文 ✨'
    def bind(self):
        self.f.fg=10;t=self.agent.scan(10);self.f.fg=20;return t.token
    def submit(self,t,send=True):return self.agent.deliver(self.f.host,t,self.text,send)
    def test_selectors_avoid_search_boxes(self):
        self.assertTrue(native.editor_match('Codex','ProseMirror','和 Codex 一起工作'))
        self.assertTrue(native.editor_match('DSH','abcd_input','发消息或创建任务…'))
        self.assertTrue(native.editor_match('T3','tiptap ProseMirror composer-tiptap',''))
        for h in ('Codex','DSH','T3'):
            self.assertFalse(native.editor_match(h,'td-bud-input','搜索'))
    def test_delivery_and_duplicate_on_each_host(self):
        for h in ('Codex','DSH','T3'):
            self.f.host=h;t=self.bind()
            self.assertEqual(self.submit(t)[:2],(True,True))
            self.assertFalse(self.submit(t)[0])
        self.assertEqual(self.f.sent,[self.text]*3)
    def test_no_submit_in_fill(self):
        self.assertEqual(self.submit(self.bind(),False)[:2],(True,False))
        self.assertEqual(self.f.letter,self.text);self.assertFalse(self.f.sent)
    def test_draft_during_focus(self):
        self.f.edit.SetFocus=lambda:(self.f.activate(),setattr(self.f,'letter','原稿'))
        self.assertFalse(self.submit(self.bind())[0]);self.assertEqual(self.f.letter,'原稿')
        self.assertFalse(self.f.calls)
    def test_existing_draft(self):
        self.f.letter='别覆盖我';self.assertFalse(self.submit(self.bind())[0]);self.assertFalse(self.f.calls)
    def test_foreground_switched(self):
        t=self.bind();self.f.fg=99;self.assertFalse(self.submit(t)[0]);self.assertFalse(self.f.calls)
    def test_process_or_session_switched(self):
        t=self.bind();self.f.pid+=1;self.assertFalse(self.submit(t)[0])
        t=self.bind();self.f.id+=1;self.assertFalse(self.submit(t)[0])
        self.assertFalse(self.f.calls)
    def test_wrong_host(self):
        t=self.bind();self.f.host='T3';self.assertFalse(self.submit(t)[0]);self.assertFalse(self.f.calls)
    def test_minimized(self):
        t=self.bind();self.f.active=False;self.assertFalse(self.submit(t)[0]);self.assertFalse(self.f.calls)
    def test_foreground_lost_after_write(self):
        def set_value(s):self.f.letter=s;self.f.fg=100
        self.f.SetValue=set_value
        self.assertFalse(self.submit(self.bind())[1]);self.assertFalse(self.f.sent)
    def test_input_method_is_active(self):
        with patch.object(native,'composing',lambda h:True):
            self.assertFalse(self.submit(self.bind())[0]);self.assertFalse(self.f.calls)
    def test_busy_host(self):
        t=self.bind();self.f.busy=True
        self.assertFalse(self.submit(t)[0]);self.assertFalse(self.f.calls)
    def test_ambiguous_receipt_no_replay(self):
        t=self.bind();self.f.ignore=True
        a=self.submit(t);self.assertTrue(a[0]);self.assertFalse(a[1]);self.assertIn('未确认',a[2]);self.assertFalse(self.submit(t)[1])
        self.assertEqual(len(self.f.sent),1)
    def test_busy_to_ready_without_changing_the_foreground(self):
        self.f.busy=True;token=self.bind();self.assertTrue(self.agent.target.busy)
        self.f.busy=False;self.agent.recheck(self.agent.target)
        self.assertFalse(self.agent.target.busy)
        self.assertEqual(self.f.fg,20)
        self.assertEqual(self.agent.target.token,token)
        self.assertTrue(self.submit(token)[1])
    def test_background_session_change_never_rebinds(self):
        token=self.bind();self.f.id+=1
        self.agent.recheck(self.agent.target)
        self.assertIsNone(self.agent.target)
        self.assertFalse(self.submit(token)[1])
        self.assertFalse(self.f.calls)
    def test_stale_recheck_does_not_replace_current_session(self):
        self.bind();old=self.agent.target;self.f.id+=1;token=self.bind()
        self.agent.recheck(old)
        self.assertEqual(self.agent.target.token,token)
    def test_read_back_before_submit(self):
        self.f.SetValue=lambda s:setattr(self.f,'letter',s+'?')
        self.assertFalse(self.submit(self.bind())[1]);self.assertFalse(self.f.sent)

if __name__=='__main__':unittest.main(verbosity=2)
