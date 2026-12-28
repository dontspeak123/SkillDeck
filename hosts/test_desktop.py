"""Run the real Qt WebChannel and local back end in a hidden, ephemeral profile."""
from pathlib import Path
import sys,os,json,tempfile,time,runpy
from types import SimpleNamespace
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
os.environ['QTWEBENGINE_CHROMIUM_FLAGS']='--disable-gpu --disable-background-timer-throttling --disable-renderer-backgrounding'
scope=runpy.run_path(str(HERE/'launch.pyw'))
from PyQt5.QtCore import QEventLoop,QTimer,Qt
from PyQt5.QtWidgets import QApplication
from manual import ManualCatalog
from session import engine
Main=scope['Main']
QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
app=QApplication([])
def wait(ms=100):
    loop=QEventLoop();QTimer.singleShot(ms,loop.quit);loop.exec_()
def js(code):
    loop=QEventLoop();out=[]
    def cb(x):out.append(x);loop.quit()
    w.page.runJavaScript(code,cb);QTimer.singleShot(5000,loop.quit);loop.exec_()
    if not out:raise RuntimeError('JavaScript timeout')
    return out[0]
def until(predicate,what):
    end=time.monotonic()+12
    while not predicate():
        if time.monotonic()>end:raise AssertionError(what)
        wait(90)
    print('PASS',what)
def click(id):js("document.getElementById("+json.dumps(id)+").click()")
def route(payload):
    js("window.reply=null;window.panel.ask("+json.dumps(payload.pop('op'))+","+json.dumps(payload)+").then(v=>{window.reply=v})")
    until(lambda:js('!!window.reply'),'local receipt')
    return js('window.reply')
class Fake:
    io=SimpleNamespace(target=None,owner=0)
    def info(self):return dict(windows={},token='',activeHost='',bound=False,message='fixture')
    def close(self):pass
    def submit(self,*args):raise AssertionError('This fixture cannot deliver')
class Synthetic(Main):
    def isActiveWindow(self):return True
    def show(self):pass
with tempfile.TemporaryDirectory(prefix='AgentDeck-Qt-') as d:
    root=Path(d);engine.STATE=root/'runtime';engine.CATALOG=root/'catalog-empty'
    from windows import u
    w=Synthetic(True)
    w.setAttribute(Qt.WA_DontShowOnScreen,True)
    w.setAttribute(Qt.WA_ShowWithoutActivating,True)
    w.setWindowFlag(Qt.WindowDoesNotAcceptFocus,True)
    w.resize(1020,758)
    Main.show(w)
    assert not u.IsWindowVisible(int(w.winId()))
    # All real setting paths are inaccessible to this test harness.
    w.deck.settings=None;w.deck.installer=None
    w.deck.manual=ManualCatalog(root/'records.json',[root]);w.deck.delivery=Fake()
    w.deck.is_test=False
    fake=SimpleNamespace(states=lambda:{})
    engine.guard=lambda:fake
    until(lambda:js("!!(window.panel && window.forms && window.deck && document.getElementById('n').textContent)"),'real Qt page, forms and bridge ready')
    def viewport(width,height):
        w.resize(width,height);w.web.resize(width,height)
        wait(180)
        metrics=js('[innerWidth,innerHeight,document.documentElement.scrollWidth,document.documentElement.scrollHeight]')
        print('layout',metrics)
        assert abs(metrics[0]-width)<=1 and abs(metrics[1]-height)<=1
        assert metrics[2]<=metrics[0]+1 and metrics[3]<=metrics[1]+1
        assert js("""[...document.querySelectorAll('header,.action,.heading,.search,.ranking,.list,aside')].every(e=>
            !e.offsetWidth || e.scrollWidth<=e.clientWidth+1)"""), 'horizontal clipping'
    js("panel.$('prefix').value='{{level}}';panel.$('prefix').dispatchEvent(new Event('input'))")
    for width in (460,520,536,610,800):
        viewport(width,scope['COMPACT_HEIGHT'])
        assert js("panel.$('body').clientHeight>=30 && panel.$('send').getBoundingClientRect().bottom<=innerHeight")
    print('PASS compact composer fits five widths')
    click('showPreview');wait(220)
    viewport(460,scope['PREVIEW_HEIGHT'])
    click('collapsePreview');wait(150)
    print('PASS standalone preview fits minimum width')
    click('drawerBtn');wait(250)
    for width,height in ((460,610),(610,600),(799,650),(800,620),(940,720),(1020,758)):
        viewport(width,height)
        assert js("panel.$('list').clientHeight>=210 && panel.$('library').offsetWidth>0")
        assert js("!!panel.$('settings').offsetWidth===(innerWidth>=800)")
        if width<800:
            click('settingsTab')
            assert js("!panel.$('library').offsetWidth && panel.$('settings').offsetWidth>0 && panel.$('save').getBoundingClientRect().right<=innerWidth")
            click('libraryTab')
    print('PASS tabs and split view at six expanded widths')
    click('drawerBtn');wait(200)
    assert not u.IsWindowVisible(int(w.winId()))
    src=root/'测试位置';src.mkdir();skill=src/'SKILL.md'
    skill.write_text('---\nname: local-note-check\ndescription: 本机笔记查询\n---\nprivate_fixture_body',encoding='utf8')
    click('drawerBtn');click('manAdd')
    js("document.getElementById('mPath').value="+json.dumps(str(src/'SKILL.md')))
    click('mInspect')
    until(lambda:js("document.getElementById('mId').value==='local-note-check'"),'inspect actual Unicode path')
    js("document.getElementById('mLabel').value='本机验收样例';")
    click('mSave')
    until(lambda:(root/'records.json').is_file() and js("!document.getElementById('manualDlg').open&&document.getElementById('list').innerText.includes('本机验收样例')"),'save and find via Qt')
    js("document.querySelector('#list .row .switch').click();document.getElementById('body').value='样例';document.getElementById('body').dispatchEvent(new Event('input'))")
    preview=js("document.getElementById('out').textContent")
    assert '$local-note-check' in preview and 'private_fixture_body' not in preview and str(src) not in preview
    print('PASS prompt contains ID but no path or private body')
    r=route(dict(op='optimize',host='DSH',policies={'sample-mcp':'keep'}))
    assert r['ok'] and engine.Store().policy('DSH','sample-mcp')=='keep'
    print('PASS real asynchronous optimize receipt')
    r=route(dict(op='panelGate',host='Codex',flags={'sample-mcp':True}))
    assert r['ok'] and all(engine.Store().policy(h,'sample-mcp')=='deny' for h in engine.HOSTS)
    print('PASS global bridge gate')
    js('window.confirm=()=>true;window.forms.remove("Skill:local-note-check")')
    until(lambda:len(w.deck.manual.load())==0 and skill.is_file(),'delete registry only')
    w.hide();w.auto_follow=True;w.set_dock(True);w.expand(False);w.place_dock((300,730,960,772))
    assert w.folded and w.width()==86 and w.height()==28, (w.width(),w.height())
    w.tab.click();wait(150)
    print('PASS starts tucked at dock and click restores editor')
    assert w.docked and not w.isVisible() and 460<=w.width()<=536 and w.height()==82
    js("panel.$('body').value='草稿保留'")
    w.fold_panel();w.place_dock((310,720,980,765));wait(100)
    assert w.folded and w.web.isHidden() and not w.tab.isHidden() and w.width()==86 and w.height()==28
    w.tab.click();wait(150)
    assert not w.folded and js("panel.$('body').value==='草稿保留'") and w.height()==82
    print('PASS fold follows dock and restores draft')
    w.set_dock(False);assert not w.docked
    print('PASS dock geometry and switch to independent')
    w.deck.close();w.close();wait(100)
    print('desktop fixture complete')
