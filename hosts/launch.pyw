"""Local PyQt5 WebChannel deck. Never loads a real Agent's webpage."""
import os,sys,json,time,threading
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
HERE=Path(__file__).resolve().parent
PROJECT=HERE.parent; UI=PROJECT/"dots-mvp"/"index.html"
# Qt binaries must come from this interpreter's own distribution.
# Only this process environment is changed; do not alter Windows PATH.
if os.name=="nt":
    pyroot=Path(sys.executable).resolve().parent
    lib=pyroot/"Library"/"bin"
    os.environ["PATH"]=os.pathsep.join((str(lib),str(pyroot),os.environ.get("PATH","")))
    os.environ["QT_QPA_PLATFORM"]="windows"
sys.path.insert(0,str(HERE))
from guard import HOSTS
from session import Tasks,Delivery,result,engine
from manual import ManualCatalog
from PyQt5.QtGui import QIcon,QPixmap,QColor,QPainter,QPen
from PyQt5.QtCore import QPoint,QRect,QSize,QLockFile,QObject,pyqtSlot,pyqtSignal,QUrl,QFile,QIODevice,QTimer,Qt
from PyQt5.QtWidgets import QApplication,QMainWindow,QFileDialog,QMessageBox,QSystemTrayIcon,QMenu,QPushButton
from PyQt5.QtWebChannel import QWebChannel
from PyQt5.QtWebEngineCore import QWebEngineUrlRequestInterceptor
from PyQt5.QtWebEngineWidgets import QWebEnginePage,QWebEngineView,QWebEngineProfile,QWebEngineScript,QWebEngineSettings

def response(ok=False,message="",host="",token="",states=None,**kw):
    return dict(ok=bool(ok),message=str(message),host=host,token=token,states=states or {},**kw)
def JSON(d):return json.dumps(d,ensure_ascii=False)
ROOTS=[]
class Deck(QObject):
    def __init__(self,window,is_test=False):
        super().__init__(window)
        self.win=window;self.is_test=is_test;self.runtime=Tasks()
        self.manual=ManualCatalog(HERE/"manual-items.json",ROOTS)
        self.delivery=None if is_test else Delivery(window)
        self.known=self.catalog_keys()
        from settings import HostSettings
        self.settings=HostSettings()
        from skill_install import Installer
        self.installer=Installer(self.settings.paths)
    def catalog_keys(self):
        data=json.loads((UI.parent/'catalog.js').read_text('utf8').split('=',1)[1].strip().rstrip(';'))
        self.reference_ids={row['key']:row.get('hostIds',{}) for row in data['rows']}
        return {i['key'].casefold() for i in data['rows']}
    def close(self):
        if self.delivery:self.delivery.close()
        self.runtime.close()
    def status(self,host):
        info=self.delivery.info() if self.delivery else dict(windows={},token='',activeHost='',bound=False,message='隔离测试')
        host=host if host in HOSTS else info['activeHost'] or 'Codex'
        if self.delivery:self.runtime.refresh(host)
        return dict(info,host=host,ok=True,docked=bool(self.win.docked),
                    states=self.runtime.states.get(host,{}),runtimeNotice=self.runtime.notices.get(host,''))
    def browse(self,kind):
        if kind in ("folder","cwd"):
            path=QFileDialog.getExistingDirectory(self.win,"选择本机目录",str(Path.home()))
        elif kind in ("skill","mcp","program"):
            filters={"skill":"技能说明 (SKILL.md *.md)","mcp":"服务配置 (*.json *.toml *.yaml *.yml)",
                     "program":"入口文件 (*.exe *.py *.js *.mjs *.cjs *.cmd *.bat *.ps1)"}
            start=Path.home()
            path,_=QFileDialog.getOpenFileName(self.win,"选择文件",str(start),filters[kind])
        else:raise ValueError("文件选择类型无效。")
        if not path:return result(False,"已取消。")
        self.manual.grant(path)
        p=self.manual.checked(path,kind in ("folder","cwd"));self.manual.safe(str(p),500)
        return result(path=str(p),message="位置已选，尚未安装或执行。")
    def confirm(self,title,msg):
        if not self.win.isActiveWindow() or self.is_test:return False
        box=QMessageBox(QMessageBox.Question,title,"",QMessageBox.Yes|QMessageBox.No,self.win)
        box.setTextFormat(Qt.PlainText);box.setText(msg);box.setDefaultButton(QMessageBox.No)
        return box.exec_()==QMessageBox.Yes
    @pyqtSlot(str,result=str)
    def request(self,raw):
        try:
            if not isinstance(raw,str) or len(raw)>200000:raise ValueError('请求过长。')
            req=json.loads(raw)
            if not isinstance(req,dict):raise ValueError('请求格式错误。')
            return JSON(self.dispatch(req))
        except FileNotFoundError:return JSON(result(False,'路径不存在，请重新选择文件或目录。'))
        except PermissionError:return JSON(result(False,'当前账户没有读取或写入权限。'))
        except ValueError as e:
            return JSON(result(False,str(e)[:200] if type(e) is ValueError else '请求或本地文件格式不受支持。'))
        except Exception:return JSON(result(False,'操作失败。请检查权限、目录或运行环境。'))
    def dispatch(self,r):
        op=r.get("op");host=r.get("host","")
        if op in ('status','bind'):return self.status(host)
        if op=='receipt':
            out=self.runtime.receipt(r.get('job'))
            if out.get('catalog'):self.known=self.catalog_keys()
            return out
        if op=='resize':
            if type(r.get('expanded')) is not bool:raise ValueError('面板尺寸无效。')
            self.win.expand(r['expanded'],r.get('preview') is True)
            return result()
        if op=='manualList':
            return result(items=[] if self.is_test else self.manual.load(),activity={})
        if self.is_test:return result(False,'隔离测试模式不会操作真实宿主。')
        if not self.win.isActiveWindow():return result(False,'请先点击本面板再操作。')
        if op=='fold':
            self.win.fold_panel()
            return result()
        if op=='dock':
            self.win.set_dock(r.get('value') is True)
            return result(docked=self.win.docked,message='已切换显示方式。')
        if op=='close':
            QTimer.singleShot(10,self.win.close);return result()
        if op in ('send','fill','copy'):
            txt=r.get('text')
            if not isinstance(txt,str) or not txt.strip() or len(txt)>64000 or '\x00' in txt:raise ValueError('请输入 1 到 64000 个字符。')
            if op=='copy':
                QApplication.clipboard().setText(txt);return result(message='已复制完整消息。')
            if host not in HOSTS:raise ValueError('请选择目标助手。')
            f=self.delivery.submit(host,r.get('token'),txt,op=='send')
            return self.runtime.track(host,op,f)
        if op=='browse':return self.browse(r.get('kind'))
        if op=='inspect':
            p=r.get('path')
            try:self.manual.checked(p)
            except ValueError:
                if not isinstance(p,str) or not Path(p).is_absolute() or p.startswith(('//','\\')) or len(p)>500:raise
                if not self.confirm('允许检查所选位置？','仅读取此本地位置的名称与登记信息。不会执行文件。\n\n'+p):return result(False,'未授权此位置。')
                self.manual.grant(p)
            return result(items=self.manual.inspect(r.get('kind'),p),message='已读取候选名称，尚未执行。')
        if op=='manualBatch':
            n=self.manual.batch(r.get('items'),self.known)
            return result(items=self.manual.load(),message=f'已添加 {n} 个项目，同名项保留原样。')
        if op in ('manualSave','manualDelete'):
            it=r.get('item') or {};key=r.get('key') if op=='manualDelete' else it.get('key')
            previous=next((v for v in self.manual.load() if v['key']==key),None)
            if op=='manualSave':
                if key.casefold() in self.known and not previous:raise ValueError('目录已有相同 ID，请搜索该项目。')
                items=self.manual.save(it)
            else:items=self.manual.delete(key)
            if previous and previous['kind']=='MCP':
                after=next((v for v in items if v['key']==key),{})
                if any(after.get(k)!=previous.get(k) for k in ('path','args','cwd','hosts','sourceKind')):
                    for h in HOSTS:engine.invalidate_manual(h,previous['id'])
            return result(items=self.manual.load(),message='已保存到本地目录，未执行。' if op=='manualSave' else '已删除登记，原文件保留。')
        if op=='rescan':return result(False,'公共版不自动扫描。请使用手动添加。')
        if op=='dots':
            p,_=QFileDialog.getOpenFileName(self.win,'选择本机 Dots 模板库（可取消）',str(Path.home()),'SQLite (*.db *.sqlite *.sqlite3)')
            if not p or not self.confirm('确认模板导入','仅本地只读打开你选择的模板库？'):return result(False,'已取消。')
            return self.runtime.submit(host,op,{'path':p})
        if op=='configureHost':
            if host not in HOSTS:raise ValueError('请先选择目标助手。')
            from user_paths import save,chosen
            fields={}
            p,_=QFileDialog.getOpenFileName(self.win,'选择 '+host+' 的真实程序（可取消保留现值）',str(Path.home()),'Windows 程序 (*.exe)')
            if p:fields['exe']=p
            p,_=QFileDialog.getOpenFileName(self.win,'选择 '+host+' 的真实配置（可取消）',str(Path.home()),'配置文件 (*.toml *.json *.yaml *.yml)')
            if p:fields['config']=p
            if host=='DSH':
                p=QFileDialog.getExistingDirectory(self.win,'选择 DSH 技能目录（可取消）',str(Path.home()))
                if p:fields['skills']=p
            if not fields or not self.confirm('确认宿主登记','保存你明确选择的位置（现在不写宿主配置）？\\n'+'\\n'.join(fields.values())):return result(False,'已取消。')
            save(host,fields)
            from settings import HostSettings
            from skill_install import Installer
            self.settings=HostSettings();self.installer=Installer(self.settings.paths)
            if self.delivery:self.delivery.clear()
            return result(message='已登记位置，未读取其他安装目录。请切换到目标助手核对。')
        if op=='configureWorkbench':
            from user_paths import save
            base=QFileDialog.getExistingDirectory(self.win,'选择兼容工作台的代理目录',str(Path.home()))
            rule,_=QFileDialog.getOpenFileName(self.win,'选择兼容工作台规则文件',str(Path.home()),'JSON (*.json)')
            if not base or not rule or not self.confirm('登记可选联动','保存你选择的代理目录和规则文件？只支持已核验的兼容格式。后续变更仍需再次确认。'):return result(False,'已取消。')
            save('workbench',{'base':base,'rules':rule})
            return result(message='已登记可选联动。未更改任何外部策略。')
        if op=='observe':
            if host not in HOSTS:raise ValueError('请先选择目标助手。')
            ids=[v['id'] for v in self.manual.load() if v['kind']=='MCP' and host in v['hosts']]
            if not ids:return result(False,'请先手动登记 MCP。')
            if not self.confirm('确认本机状态检查','读取你选择的宿主配置并匹配已手动登记的服务进程？不会启动或停止服务。'):return result(False,'已取消。')
            return self.runtime.submit(host,op,{'ids':ids})
        if host not in HOSTS:raise ValueError('请先选定目标助手。')
        if op in ('trust','hostPlan','installPlan'):
            key=r.get('key')
            row=next((item for item in self.manual.load() if item['key']==key),None)
            if not row and (not isinstance(key,str) or key.casefold() not in self.known):raise ValueError('目录中找不到该项目。')
            if op=='installPlan':
                if not row:raise ValueError('请先登记技能。')
                return self.installer.plan(host,row)
            if op=='trust':
                if not row:raise ValueError('请先登记本地 MCP 程序。')
                return self.settings.permit(host,row,self.confirm)
            alias=self.reference_ids.get(key,{}).get(host)
            return self.settings.plan(host,'Skill:'+alias if alias else key, row.get('path') if row and row.get('kind')=='Skill' else None)
        if op=='installCommit':return self.installer.commit(host,r.get('token'),self.confirm)
        if op=='hostCommit':return self.settings.commit(host,r.get('token'),self.confirm)
        if op in ('control','panelGate','optimize','livePreview','liveApply','liveRollback'):
            if op in ('liveApply','liveRollback'):
                last=self.runtime.live.get((host,'livePreview' if op=='liveApply' else 'liveApply'))
                if r.get('confirmed') is not True or not last or last!=r.get('token'):
                    raise ValueError('请重新预览，当前确认已失效。')
                label='应用' if op=='liveApply' else '回退'
                if not self.confirm('确认共享策略',label+'本轮预览列出的工作台 MCP 策略？这会影响共用该代理的其他助手。忙碌、受保护或归属不明的项目会跳过。'):
                    return result(False,'已取消，未修改工作台。')
            return self.runtime.submit(host,op,r)
        return result(False,'未知或未授权的操作。')
class LocalInterceptor(QWebEngineUrlRequestInterceptor):
    def __init__(self,parent,base):
        super().__init__(parent);self.base=base.resolve()
    def allowed(self,url):
        if url.scheme()=="file":
            try:
                p=Path(url.toLocalFile()).resolve()
                return p.parent==self.base and p.is_file() and p.name in ("index.html","ui.js","core.js","catalog.js","style.css","forms.js")
            except (ValueError,OSError): return False
        return url.toString()=="about:blank"
    def interceptRequest(self,info):
        if not self.allowed(info.requestUrl()):info.block(True)
class LocalPage(QWebEnginePage):
    def __init__(self,profile,interceptor,parent):
        super().__init__(profile,parent);self.interceptor=interceptor
    def acceptNavigationRequest(self,url,navtype,mainframe):
        return self.interceptor.allowed(url) and (not mainframe or url==QUrl.fromLocalFile(str(UI)))
    def createWindow(self,_):return None
COMPACT_WIDTH, COMPACT_HEIGHT = 536, 82
MIN_WIDTH = 460
FOLD_WIDTH, FOLD_HEIGHT = 86, 28
PREVIEW_HEIGHT = 307

class Main(QMainWindow):
    def __init__(self,test=False):
        super().__init__(); self.test=test;self.auto_follow=("--follow" in sys.argv and not test);self.docked=False;self.expanded=False;self.preview=False;self.box=None;self.tray=None;self.setWindowTitle("轻栈 · 技栈 SkillDeck")
        self.profile=QWebEngineProfile(self) if test else QWebEngineProfile("SkillDeckPublic",self)
        if not test:
            self.profile.setPersistentStoragePath(str(HERE/"web-storage"))
            self.profile.setCachePath(str(HERE/"web-cache"))
        self.interceptor=LocalInterceptor(self.profile,UI.parent)
        self.profile.setUrlRequestInterceptor(self.interceptor)
        self.deck=Deck(self,test);self.web=QWebEngineView(self);self.setCentralWidget(self.web)
        self.page=LocalPage(self.profile,self.interceptor,self.web);self.web.setPage(self.page)
        settings=self.page.settings()
        settings.setAttribute(QWebEngineSettings.LocalContentCanAccessRemoteUrls,False)
        settings.setAttribute(QWebEngineSettings.LocalContentCanAccessFileUrls,True)
        settings.setAttribute(QWebEngineSettings.JavascriptCanOpenWindows,False)
        settings.setAttribute(QWebEngineSettings.JavascriptCanAccessClipboard,False)
        self.page.featurePermissionRequested.connect(lambda origin,feature:self.page.setFeaturePermission(origin,feature,QWebEnginePage.PermissionDeniedByUser))
        self.channel=QWebChannel(self.page);self.channel.registerObject("deck",self.deck);self.page.setWebChannel(self.channel)
        resource=QFile(":/qtwebchannel/qwebchannel.js")
        if not resource.open(QIODevice.ReadOnly):raise RuntimeError("Qt WebChannel 官方资源缺失。")
        source=bytes(resource.readAll()).decode("utf-8")
        resource.close()
        script=QWebEngineScript();script.setName("local-deck-channel");script.setInjectionPoint(QWebEngineScript.DocumentCreation)
        script.setWorldId(QWebEngineScript.MainWorld);script.setRunsOnSubFrames(False)
        script.setSourceCode(source+"""
function connectDeck(){ if (typeof qt !== 'undefined' && qt.webChannelTransport && !window.deck) {
    new QWebChannel(qt.webChannelTransport, function(channel) { window.deck=channel.objects.deck; window.dispatchEvent(new Event('deck-ready')); });
} else if (!window.deck) { setTimeout(connectDeck, 50); }}
connectDeck();
""")
        self.page.scripts().insert(script)
        self.web.setUrl(QUrl.fromLocalFile(str(UI)));self.resize(COMPACT_WIDTH,COMPACT_HEIGHT)
        self.setWindowIcon(icon())
        self.setMinimumSize(MIN_WIDTH,COMPACT_HEIGHT)
        self.folded=False
        self.tab=QPushButton(' 提示词  ﹀',self)
        self.tab.setIcon(self.windowIcon())
        self.tab.setIconSize(QSize(15,15))
        self.tab.setFixedSize(FOLD_WIDTH,FOLD_HEIGHT)
        self.tab.setStyleSheet("QPushButton{background:#17233a;color:#82e6f5;font:11px 'Microsoft YaHei UI';border:1px solid #354a69;border-radius:6px} QPushButton:hover{background:#24425b}")
        self.tab.setCursor(Qt.PointingHandCursor)
        self.tab.setToolTip('展开提示词与技能')
        self.tab.clicked.connect(self.unfold_panel)
        self.tab.hide()
        self.setAttribute(Qt.WA_ShowWithoutActivating,True)
        if not test and "--check-install" not in sys.argv:
            if QSystemTrayIcon.isSystemTrayAvailable():
                self.tray=QSystemTrayIcon(self.windowIcon(),self)
                self.tray.setToolTip('提示词与技能 · 双击打开面板')
                menu=QMenu(self)
                menu.addAction('打开独立面板',self.open_panel)
                menu.addAction('贴靠聊天框',lambda:self.set_dock(True))
                menu.addSeparator()
                menu.addAction('退出',self.close)
                self.tray.setContextMenu(menu)
                self.tray.activated.connect(lambda reason:self.open_panel() if reason==QSystemTrayIcon.DoubleClick else None)
                self.tray.show()
            self.follow=QTimer(self);self.follow.timeout.connect(self.deck.delivery.tick);self.follow.start(320)
    def has_dialog(self):
        return bool(QApplication.activeModalWidget() or QApplication.activePopupWidget())
    def hide_dock(self):
        if self.docked and self.tray and not self.has_dialog():self.hide()
    def fold_panel(self):
        if not self.docked:
            self.showMinimized()
            return
        self.folded=True
        self.web.hide()
        self.setMinimumSize(FOLD_WIDTH,FOLD_HEIGHT)
        self.tab.show();self.tab.raise_()
        if self.box:self.place_dock(self.box)
        else:self.resize(FOLD_WIDTH,FOLD_HEIGHT)
    def unfold_panel(self):
        self.folded=False
        self.tab.hide()
        self.setMinimumSize(MIN_WIDTH,COMPACT_HEIGHT)
        self.web.show()
        self.expand(self.expanded,self.preview)
        self.web.setFocus()
    def open_panel(self):
        self.auto_follow=False
        if self.docked:self.set_dock(False)
        self.showNormal();self.raise_();self.activateWindow()
    def set_dock(self,enabled):
        start_folded=enabled and self.auto_follow
        self.auto_follow=False
        if not enabled and self.folded:self.unfold_panel()
        if self.docked==enabled:return
        self.docked=enabled
        self.setWindowFlags((Qt.Tool|Qt.FramelessWindowHint|Qt.WindowStaysOnTopHint) if enabled else Qt.Window)
        self.setAttribute(Qt.WA_ShowWithoutActivating,True)
        self.deck.delivery.io.owner=int(self.winId())
        if enabled:
            if start_folded:self.fold_panel()
            t=self.deck.delivery.io.target
            if t:self.place_dock(t.bounds)
            elif self.tray:
                self.hide()
                self.tray.showMessage('已开启贴靠','切到 Codex、DSH 或 T3 聊天窗口。可双击托盘图标返回。',QSystemTrayIcon.Information,2200)
            else:self.show()
        else:
            self.resize(930 if self.expanded else COMPACT_WIDTH,680 if self.expanded else PREVIEW_HEIGHT if self.preview else COMPACT_HEIGHT)
            desk=QApplication.primaryScreen().availableGeometry()
            self.move(desk.center()-self.rect().center())
            self.show()
    def expand(self,expanded,preview=False):
        self.expanded=expanded;self.preview=preview
        if self.docked and self.box:
            self.place_dock(self.box)
        else:
            desktop=(QApplication.screenAt(self.frameGeometry().center()) or QApplication.primaryScreen()).availableGeometry()
            width=min(desktop.width(),930 if expanded else COMPACT_WIDTH)
            height=min(desktop.height()-44,680 if expanded else PREVIEW_HEIGHT if preview else COMPACT_HEIGHT)
            self.resize(width,height)
            self.move(max(desktop.left(),min(self.x(),desktop.right()-width-8)), max(desktop.top(),min(self.y(),desktop.bottom()-height-38)))
    def place_dock(self,box):
        if not self.docked:return
        self.box=box
        x,y,r,b=box
        screen=QApplication.primaryScreen()
        # Qt exposes logical sizes while UIA rectangles are in physical pixels.
        for candidate in QApplication.screens():
            geo=candidate.geometry();scale=candidate.devicePixelRatio()
            if geo.x()<=x<geo.x()+geo.width()*scale and geo.y()<=y<geo.y()+geo.height()*scale:
                screen=candidate;break
        work=screen.availableGeometry();origin=screen.geometry().topLeft();k=screen.devicePixelRatio()
        left=origin.x()+round((x-origin.x())/k);top=origin.y()+round((y-origin.y())/k)
        col=round((r-x)/k)
        width=min(work.width()-12, FOLD_WIDTH if self.folded else 920 if self.expanded else max(MIN_WIDTH,min(COMPACT_WIDTH,col)))
        height=min(work.height()-14,FOLD_HEIGHT if self.folded else 660 if self.expanded else PREVIEW_HEIGHT if self.preview else COMPACT_HEIGHT)
        anchor=left+col-width if self.folded else left+(col-width)//2
        locx=min(work.right()-width-4,max(work.left()+4,anchor))
        locy=max(work.top()+4,min(work.bottom()-height-4,top-height-6))
        target=QRect(locx,locy,width,height)
        if self.geometry()!=target:self.setGeometry(target)
        if not self.isVisible():self.show()
    def closeEvent(self,event):
        if self.tray:self.tray.hide()
        if hasattr(self,'follow'):self.follow.stop()
        self.deck.close()
        super().closeEvent(event)
        QTimer.singleShot(0,QApplication.quit)

def icon():
    pm=QPixmap(128,128);pm.fill(Qt.transparent)
    p=QPainter(pm);p.setRenderHint(QPainter.Antialiasing);p.setPen(Qt.NoPen)
    p.setBrush(QColor('#112039'));p.drawRoundedRect(3,3,122,122,29,29)
    p.setPen(QPen(QColor('#45d3ed'),8,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin))
    p.drawLine(27,42,64,23);p.drawLine(64,23,101,42);p.drawLine(101,42,64,61);p.drawLine(64,61,27,42)
    p.drawLine(27,63,64,82);p.drawLine(64,82,101,63)
    p.drawLine(27,85,64,104);p.drawLine(64,104,101,85)
    p.end();return QIcon(pm)

def main():
    test="--self-test" in sys.argv
    check_install="--check-install" in sys.argv
    if test or check_install:
        os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS","--disable-gpu")
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)
    app=QApplication([sys.argv[0]])
    app.setApplicationName("轻栈 · 技栈 SkillDeck")
    if '--make-icon' in sys.argv:
        return 0 if icon().pixmap(128,128).save(str(HERE/'agentdeck.ico'),'ICO') else 5
    if not test:
        from PyQt5.QtNetwork import QLocalServer,QLocalSocket
        import hashlib
        address='AgentDeck-'+hashlib.sha256(str(HERE).encode('utf8')).hexdigest()[:18]
        lock=QLockFile(str(HERE/'panel.lock'))
        if not lock.tryLock(80):
            if check_install:return 7
            sock=QLocalSocket()
            sock.connectToServer(address)
            if sock.waitForConnected(800):
                sock.write(b'open');sock.waitForBytesWritten(300);sock.disconnectFromServer()
            return 0
        srv=QLocalServer()
        srv.setSocketOptions(QLocalServer.UserAccessOption)
        srv.listen(address)
    main=Main(test)
    if test or check_install:
        def check():
            js="""(() => { if (!window.deck || !window.forms || !window.panel || !document.getElementById('n')?.textContent) return false; window.deck.request(JSON.stringify({op:'status'}),r=>document.documentElement.dataset.deckReply=r);return true; })()"""
            main.page.runJavaScript(js)
        def verify():
            def done(v):
                if not v:print("bridge pending");return
                try:
                    r=json.loads(v);assert r["ok"] and "windows" in r and "states" in r
                    assert not main.isVisible()
                    if check_install:assert srv.isListening()
                    print("QWebChannel local roundtrip OK; no message or focus changes");app.exit(0)
                except Exception as e:print("bridge response invalid",type(e).__name__);app.exit(3)
            main.page.runJavaScript("document.documentElement.dataset.deckReply || ''",done)
        starter=QTimer();starter.timeout.connect(check);starter.start(600)
        timer=QTimer();timer.timeout.connect(verify);timer.start(900)
        QTimer.singleShot(15000,lambda:app.exit(4))
    else:
        def reopen():
            conn=srv.nextPendingConnection()
            if conn:conn.close();conn.deleteLater()
            main.open_panel()
        srv.newConnection.connect(reopen)
        if '--dock' in sys.argv:main.set_dock(True)
        else:main.show()
    code=app.exec_()
    main.deck.close()
    if not test:srv.close();lock.unlock()
    return code
if __name__=="__main__":
    sys.exit(main())
