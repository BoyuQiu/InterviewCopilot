"""主窗口负责页面导航、设备状态、设置和任务生命周期。"""
import logging
import threading
import time

from PySide6.QtCore import Signal, Slot, Qt, QTimer, QSize, QByteArray, QEvent
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QStackedWidget, QFrame, QWidget, QDialog, QHBoxLayout,
    QMessageBox, QCheckBox, QButtonGroup, QSizePolicy, QScrollArea, QSlider
)
from . import api_provider, audio, cloud, tts
from .config import KEY_GROUPS, API_FIRST, Settings
from .engine import Cache
from .generation import Generation
from .library import Library
from .library_ui import LibraryPage
from .live import Live
from .local import LocalProvider
from .pages import Pages, meters
from .storage import Store, elapsed
from .stealth_ui import StealthUI
from .workspace_ui import CODE_PAGE, CodingWorkspace
from .widgets import label, row, button, column, logo, icon, theme

NAV=[("首页","house"),("实时面试","broadcast"),("模拟面试","chats"),
     ("简历管理","file-text"),("个人知识库","books"),("面试记录","clock-counter-clockwise"),
     ("模型管理","cpu"),("设置","gear"),("窗口与伴读","eye-slash"),("编程笔试","code")]


class Window(QMainWindow,Pages,CodingWorkspace,Live,Generation,StealthUI):
    dispatch=Signal(object)

    def __init__(self,directory,testing=False):
        super().__init__()
        self.testing=testing
        if not testing:
            tts.purge_temp()
        self.conf=Settings(directory)
        self.db=Store(directory)
        self.library=Library(directory)
        self.provider=LocalProvider()
        self.cache=Cache()
        self.token=threading.Event()
        self.audio_lock=threading.Lock()
        self.audio_id=0
        self.audio_engine=None
        self.session=self.review_id=None
        self.preview=None
        self.generating=self.paused=self.mock=self.closing=False
        self.generation_kind=""
        self.stream_observed=False
        self.stealth_active=False
        self.stealth_capture_ok=False
        self.answer_queue=[]
        self._panicked=False
        self._main_alpha_memory=self._main_opacity()
        if self._main_alpha_memory>=0.999:
            self._main_alpha_memory=0.88
        self.companion=None
        self._companion_was_connected=False
        self.hotkeys=None
        self.hotkey_status={}
        self.tray=None
        self.tts_id=0
        self._last_tts_wav=b""
        self._voices_loaded=False
        self.warming=self.installing=self.probing=False
        self.tick_count=0
        self.target_boxes=[]
        self.dispatch.connect(self.run_post,Qt.QueuedConnection)
        app=QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        self.setWindowIcon(logo())
        self.setWindowTitle("Interview Copilot")
        self.setWindowFlag(Qt.WindowStaysOnTopHint,self.conf["pin"])
        self.resize(1240,786)
        if self.conf["geometry"] and not testing:
            self.restoreGeometry(QByteArray.fromBase64(self.conf["geometry"].encode()))
        else:
            area=QApplication.primaryScreen().availableGeometry()
            self.resize(min(self.width(),area.width()-14),min(self.height(),area.height()-22))
        body=QWidget()
        self.setCentralWidget(body)
        h=QHBoxLayout(body)
        h.setContentsMargins(0,0,0,0)
        h.setSpacing(0)
        self.rail=QFrame()
        self.rail.setObjectName("rail")
        self.rail.setFixedWidth(212)
        sidebar=column(self.rail,14,5)
        sidebar.addSpacing(10)
        badge=label()
        badge.setPixmap(self.windowIcon().pixmap(34,34))
        sidebar.addLayout(row(badge,label("Interview Copilot","brand"),None,spacing=8))
        sidebar.addSpacing(10)
        self.nav=[]
        self.group=QButtonGroup(self)
        for i,(title,glyph) in enumerate(NAV):
            if i in (3,6):
                sidebar.addSpacing(7)
                line=QFrame()
                line.setObjectName("divider")
                sidebar.addWidget(line)
                sidebar.addSpacing(7)
            btn=button("   "+title,lambda idx=i:self.go(idx),"nav",glyph)
            btn.setIconSize(QSize(20,20))
            btn.setCheckable(True)
            self.group.addButton(btn,i)
            self.nav.append(btn)
            if i==CODE_PAGE:
                sidebar.insertWidget(sidebar.indexOf(self.nav[1])+1,btn)
            else:
                sidebar.addWidget(btn)
        for i in (1,2,CODE_PAGE):
            self.nav[i].setToolTip("在面试和笔试之间切换会保存上一场记录，关闭音源并停止未完成的生成。")
        sidebar.addStretch()
        self.record_badge=label("","positive")
        sidebar.addWidget(self.record_badge)
        self.pin=button("窗口置顶",self.pin_window,"","arrow-up-right")
        self.pin.setCheckable(True)
        self.pin.setChecked(self.conf["pin"])
        sidebar.addWidget(self.pin)
        self.main_alpha_label=label("","muted")
        self.main_alpha_slider=QSlider(Qt.Horizontal)
        self.main_alpha_slider.setRange(30,100)
        self.main_alpha_slider.setSingleStep(5)
        self.main_alpha_slider.setPageStep(10)
        self.main_alpha_slider.valueChanged.connect(self.main_opacity_changed)
        sidebar.addLayout(row(label("主窗不透明度","muted"),None,self.main_alpha_label))
        sidebar.addWidget(self.main_alpha_slider)
        self._set_main_opacity_percent(round(self._main_opacity()*100),save=False)
        sidebar.addSpacing(7)
        self.route_badge=label("","muted",True)
        sidebar.addWidget(self.route_badge)
        h.addWidget(self.rail)
        self.stack=QStackedWidget()
        # 当前屏幕不足以容纳大字号时允许整页滚动。
        container=QScrollArea()
        container.setWidgetResizable(True)
        container.setWidget(self.stack)
        content=QWidget()
        layout=column(content,6,4)
        self.main_protect=button("窗口隐私模式",self.toggle_stealth)
        self.main_protect.setCheckable(True)
        self.main_protect.setParent(content)
        self.main_protect.hide()
        self.mask_titles=button("收起名称",self.toggle_title_mask)
        self.mask_titles.setCheckable(True)
        self.mask_titles.setChecked(self.conf["mask_titles"])
        self.mask_titles.setToolTip("收起首页记录名、当前简历名和面试标题中的公司岗位。正文、历史和资料页仍显示完整内容。")
        self.key_toggle=button("快捷键说明",self.toggle_key_guide)
        self.key_toggle.setCheckable(True)
        self.main_feedback=label("","muted")
        self.main_feedback.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        toolbar=row(self.mask_titles,self.key_toggle,self.main_feedback)
        toolbar.setStretch(2,1)
        layout.addLayout(toolbar)
        self.key_guide=label("","muted",True)
        layout.addWidget(self.key_guide)
        layout.addWidget(container,1)
        h.addWidget(content,1)
        self.pages=[self.home_page(),self.targets(False),self.targets(True),LibraryPage(self.library,True),
                    LibraryPage(self.library,False),self.history_page(),self.model_page(),self.settings_page(),
                    self.stealth_page(),self.coding_page()]
        self.live=self.live_page()
        for w in self.pages+[self.live]:
            self.stack.addWidget(w)
        self.toast=label("","tag",True)
        self.toast.setParent(body)
        self.toast.hide()
        self.toast_timer=QTimer(self)
        self.toast_timer.setSingleShot(True)
        self.toast_timer.timeout.connect(self.toast.hide)
        self.shortcuts={}
        for k,slot in [("ask",self.submit),("stop",lambda:self.stop_code() if self.on_code_page() else self.abort()),
                       ("float",lambda:self.live_command(self.hold.click)),
                       ("prev_q",lambda:self.move_question(-1)),("next_q",lambda:self.move_question(1)),
                       ("page_up",lambda:self.scroll_answer(-1)),("page_down",lambda:self.scroll_answer(1)),
                       ("reanswer",lambda:self.live_command(self.regenerate)),
                       ("region",self.capture_code_problem),("lock_top",self.pin.click),
                       ("guide",self.toggle_key_guide),
                       ("hide",self.toggle_panic),("shot",self.capture_code_problem),("speak",self.speak_current),
                       ("alpha",self.toggle_main_alpha),
                       ("phone_up",lambda:self.phone_command("up")),
                       ("phone_down",lambda:self.phone_command("down")),
                       ("phone_top",lambda:self.phone_command("top")),
                       ("phone_read",lambda:self.phone_command("read")),
                       ("phone_stop",lambda:self.phone_command("stop"))]:
            key=QShortcut(QKeySequence(self.conf[k]),self)
            key.activated.connect(slot)
            self.shortcuts[k]=key
        self.refresh_key_guide()
        self.apply_theme()
        QApplication.instance().styleHints().colorSchemeChanged.connect(self.apply_theme)
        self.scan_models()
        self.scan_devices()
        self.go(0)
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(500)
        if self.conf["stealth"]:
            self.set_stealth(True,quiet=True)
        if not testing:
            self.setup_global_hotkeys()
            QTimer.singleShot(100,self.startup)

    def startup(self):
        if not self.conf["welcome"]:
            self.wizard()
        pending=self.db.unfinished()
        if pending and not self.session:
            if QMessageBox.question(self,"继续未结束的面试",
                    f"发现上次未结束的面试（{pending.mode}）：{pending.title}\n{pending.date} 开始，"
                    f"已记录 {len(pending.turns)} 道问题、{elapsed(pending.seconds)}。\n\n"
                    "继续这场面试？选择「否」会将它标记为已结束并保留在面试记录中。",
                    QMessageBox.Yes|QMessageBox.No,QMessageBox.Yes)==QMessageBox.Yes:
                self.begin(pending,True)
            else:
                pending.ended=True
                self.db.save(pending)
        if self.conf["warm"] and self.models.count():
            self.warmup()

    def wizard(self):
        d=QDialog(self)
        d.setWindowTitle("欢迎使用 Interview Copilot")
        d.setMinimumWidth(590)
        l=column(d,28,17)
        l.addWidget(label("选择练习方式","title"))
        l.addWidget(label("实时面试可按需导入本机资料、授权转写。编程笔试可从图片识别题面，"
                          "核对后再生成解法。无需先填写简历。","subtitle",True))
        l.addWidget(label("文字问答可配置自己的 API，也可按需下载本地模型。只使用 API 无需下载问答模型。","muted",True))
        for name,value in [("问答模型",self.models.currentText() or "待下载"),
                           ("语音识别","已就绪" if audio.ready() else "待下载"),
                           ("个人数据","默认关闭录音。API 优先会向配置的服务发送问题和相关资料。")]:
            l.addLayout(row(label(name,"subtitle"),None,label(value,"positive")))
        l.addWidget(label("请在经允许的场景使用。AI 会出错，请核实技术细节与个人经历。"
                          "可以先在「简历管理」中导入简历，也可以直接进行文字练习。","subtitle",True))
        home=button("进入首页",d.accept,"primary")
        home.setDefault(True)
        actions=row(button("设备设置",lambda:d.done(2)),None,home)
        actions.insertWidget(1,button("配置 API",lambda:d.done(4)))
        actions.insertWidget(2,button("选择本地模型",lambda:d.done(3)))
        l.addLayout(actions)
        code=d.exec()
        if code:
            self.pref("welcome",True)
            if code==2:
                self.go(7)
            elif code in (3,4):
                self.go(6)
                if code==3:
                    self.download()
                else:
                    self.api_base_edit.setFocus()
            else:
                self.go(0)

    def notice(self,text):
        if self.closing:
            return
        self.toast.setText(text[:210])
        self.toast.setMaximumWidth(max(290,self.width()-255))
        self.toast.adjustSize()
        self.toast.move(max(5,(self.width()-self.toast.width())//2),max(5,self.height()-self.toast.height()-24))
        self.toast.show()
        self.toast.raise_()
        self.toast_timer.start(4800)

    def live_command(self,action):
        if self.session and self.stack.currentWidget() is self.live and not self.mock and not self.paused:
            action()

    def move_question(self,step):
        if self.session and self.stack.currentWidget() is self.live:
            pos=self.questions.currentRow()+step
            if 0<=pos<self.questions.count():
                self.questions.setCurrentRow(pos)

    def scroll_answer(self,step):
        if self.on_code_page():
            widget=self.code_result
        elif self.stack.currentWidget() in (self.live,self.pages[5]):
            widget=self.reply if self.stack.currentWidget() is self.live else self.report
        else:
            return
        bar=widget.verticalScrollBar()
        bar.setValue(bar.value()+step*bar.pageStep())

    def toggle_key_guide(self):
        self.pref("show_keys",not self.conf["show_keys"])
        self.show_keys_box.setChecked(self.conf["show_keys"])
        self.refresh_key_guide()

    def refresh_key_guide(self):
        self.key_guide.setText("    ·    ".join(title+" "+self.conf[k] for group in KEY_GROUPS for k,title in group))
        self.key_guide.setVisible(self.conf["show_keys"])
        self.key_toggle.setChecked(self.conf["show_keys"])

    def toggle_title_mask(self):
        self.pref("mask_titles",self.mask_titles.isChecked())
        if self.session:
            self.refresh_session_title()
        if self.stack.currentIndex() in (0,1,2):
            self.go(self.stack.currentIndex())

    def go(self,index):
        self.switch_workspace(index)
        if self.session and index==1 and self.mock:
            # 用户已明确选择真人提问，不能静默留在 AI 出题模式。
            return self.switch_mock_to_live()
        if self.session and index==2 and not self.mock:
            self._finish_session()
            self.notice("实时面试已保存，音源已关闭。点「开始模拟面试」后才会由 AI 提问。")
        if index in (1,2) and self.session:
            target=self.live
        else:
            target=self.pages[index]
        self.nav[index].setChecked(True)
        self.stack.setCurrentWidget(target)
        if index==CODE_PAGE:
            self.enter_code_page()
        if index==0:
            self.update_home()
        if index in (1,2) and not self.session:
            resume=self.library.current_resume()
            if resume and self.conf["mask_titles"]:
                resume="已收起名称"
            self.target_boxes[index-1][0].setText("当前简历   "+(resume or "未选用"))
        if index==5:
            self.history_refresh()
        if index==6:
            self.scan_models()
            self.sample()
        if index==8:
            self.on_stealth_page()
        self.tint_icons()

    def apply_theme(self,*args):
        self.dark=theme(QApplication.instance(),self.conf["theme"],self.conf["size"])
        self.tint_icons()

    def tint_icons(self):
        for btn,(_,glyph) in zip(self.nav,NAV):
            c=("#b8bcff" if self.dark else "#4e51ce") if btn.isChecked() else ("#a5abc0" if self.dark else "#697287")
            btn.setIcon(icon(glyph,c))

    def pref(self,k,v):
        self.conf[k]=v
        self.conf.save()

    def style_changed(self,v):
        self.style_box.setCurrentText(v)
        self.pref("style",v)

    def pin_window(self):
        state=self.pin.isChecked()
        self.pref("pin",state)
        self.setWindowFlag(Qt.WindowStaysOnTopHint,state)
        self.show()
        self.setWindowOpacity(self._main_opacity())
        if self.stealth_active:
            self.set_stealth(True,quiet=True)

    def save_config(self):
        keys={k:w.keySequence().toString() for k,w in self.keys.items()}
        if not all(keys.values()) or len(set(keys.values()))!=len(keys):
            return self.notice("请为各操作设置不同的非空快捷键")
        if self.global_keys.isChecked():
            from .stealth import parse_hotkey
            global_titles = dict(item for group in KEY_GROUPS for item in group)
            for key in ("hide","shot","speak","alpha","phone_up","phone_down","phone_top","phone_read","phone_stop"):
                try:
                    parse_hotkey(keys[key])
                except ValueError as exc:
                    return self.notice(
                        f"全局快捷键格式不受支持：{global_titles.get(key,key)} {keys[key]}（{exc}）")
        previous=self.conf.copy()
        self.conf.update(show_keys=self.show_keys_box.isChecked(),theme=self.theme_box.currentText(),size=self.font_size.value(),
            style=self.style_box.currentText(),prompt=self.prompt.toPlainText(),hotwords=self.hotwords.text(),
            retrieval_limit=self.retrieval_limit.value(),strict_notes=self.strict_notes.isChecked(),
            code_language=self.code_language.currentText(),silence_ms=self.silence_ms.value(),
            detect_questions=self.detect.isChecked(),auto=self.auto.isChecked(),
            api_auto_consent=self.auto_cloud.isChecked(),warm=self.warm.isChecked(),
            global_keys=self.global_keys.isChecked(),**keys)
        for k,v in self.devices.items():
            self.conf[k]=v.currentText() if v.currentData() is not None else ""
        try:
            self.conf.save()
        except Exception as exc:
            self.conf.clear()
            self.conf.update(previous)
            return self.notice("设置保存失败："+str(exc)[:80])
        if hasattr(self,"stealth_prompt"):
            self.stealth_prompt.setPlainText(self.conf["prompt"])
        self.reset_voice_mode()
        self.refresh_key_guide()
        self.style_live.setCurrentText(self.conf["style"])
        for k,w in self.shortcuts.items():
            w.setKey(QKeySequence(keys[k]))
        self._set_main_opacity_percent(round(self._main_opacity()*100),save=False)
        self.apply_theme()
        if self.session and any(b.isChecked() for b in self.inputs.values()):
            self.capture()
        if not self.global_keys.isChecked():
            self.notice("设置已保存")
        elif self.hotkeys is None or self.testing:
            self.notice("设置已保存；应用内快捷键生效")
        else:
            status=self.rebind_hotkeys()
            if not status:
                self.notice("设置已保存；系统全局快捷键未初始化，目前仅应用内快捷键生效")
            elif all(status.values()):
                self.notice("设置已保存")
            else:
                self.notice("设置已保存；部分全局快捷键被占用或为系统保留，应用内快捷键仍有效")

    def scan_devices(self):
        sequence=getattr(self,"_device_scan_seq",0)+1
        self._device_scan_seq=sequence
        def finish(found):
            if sequence!=self._device_scan_seq or getattr(self,"closing",False):
                return
            for k,box in self.devices.items():
                chosen=box.currentText() or self.conf[k]
                box.clear()
                for idx,name in found[k].items():
                    box.addItem(name,idx)
                if not box.count():
                    box.addItem("未检测到设备",None)
                index=box.findText(chosen) if chosen else -1
                if index<0 and self.conf[k]:
                    index=box.findText(self.conf[k])
                box.setCurrentIndex(index if index>=0 else 0)
            self.indicators()
        self.background(audio.devices,finish)

    def scan_models(self):
        names=self.provider.list_models()
        for w in (self.models,self.quick_model):
            w.blockSignals(True)
            w.clear()
            for name in names:
                w.addItem(name.removesuffix(".gguf"),name)
            w.setCurrentIndex(max(0,w.findData(self.conf["model"])))
            w.blockSignals(False)
        self.conf["model"]=self.models.currentData() or ""
        self.indicators()

    def quick_change(self,i):
        if i>=0:
            self.models.setCurrentIndex(i)

    def model_change(self,i):
        if i>=0:
            self.pref("model",self.models.currentData())
            self.quick_model.setCurrentIndex(i)
            self.indicators()

    def warmup(self):
        if self.warming or not self.models.count():
            return self.notice("模型正在预热或尚未安装")
        self.warming=True
        name=self.conf["model"]
        def done(err=None):
            self.warming=False
            self.indicators()
            if err:
                self.notice(err)
        self.background(lambda:self.provider.warmup(name),done,done)

    def download(self):
        if self.installing:
            return self.notice("模型正在安装中")
        from download_models import OPTIONS, install_selected
        dialog=QDialog(self)
        dialog.setWindowTitle("选择本地模型")
        dialog.setMinimumWidth(500)
        layout=column(dialog,24,14)
        layout.addWidget(label("按需下载","section"))
        layout.addWidget(label("仅用 API 做文字问答可以跳过。使用语音时先安装转写，"
                              "终稿复核可选。","muted",True))
        choices={}
        for key,title in OPTIONS.items():
            item=QCheckBox(title)
            choices[key]=item
            layout.addWidget(item)
        layout.addWidget(label("问答模型共用约 59 MB 的推理程序。下载时请预留所选大小两倍以上的空间。"
                              "已有文件会先校验。","muted",True))
        layout.addWidget(label("下载源为 GitHub、ModelScope 和 Hugging Face。请先阅读随包的第三方许可说明。"
                              "下载后，请在「思考回复」选择是否使用本地生成。","muted",True))
        accept=button("下载并校验",dialog.accept,"primary")
        accept.setEnabled(False)
        for item in choices.values():
            item.toggled.connect(lambda _:accept.setEnabled(any(v.isChecked() for v in choices.values())))
        layout.addLayout(row(None,button("取消",dialog.reject),accept))
        if dialog.exec()!=QDialog.Accepted:
            return
        selection=tuple(k for k,v in choices.items() if v.isChecked())
        self.installing=True
        self.install_status.show()
        self.install_status.setText("正在检查所选文件…")
        def update(message):
            self.post(lambda:self.install_status.setText(message))
        def done(err=None):
            self.installing=False
            self.scan_models()
            message=err or "校验完成。若更新了正在使用的模型或复核组件，请重启程序。"
            self.install_status.setText(message)
            self.notice(message)
        self.background(lambda:install_selected(selection,update),done,done)

    def check_cloud(self):
        self.cloud_status.setText("正在通过官方客户端查询登录及订阅额度…")
        def finish(data):
            plan,windows=data
            rates=" / ".join(str(x)+"%" for x in windows.values()) or "未知"
            self.cloud_status.setText(f"ChatGPT {plan} · 各额度窗口已用 {rates}。仅明确确认的技术任务可发送。")
        self.background(lambda:cloud.account(True),finish,
            lambda e:self.cloud_status.setText("无法确认 Plus 登录或额度。将保留本地模式。"))

    def indicators(self):
        name=self.models.currentText()
        state=("正在安装或校验模型…" if self.installing else "正在预热…" if self.warming else
               self.provider.status if name else "请下载模型")
        running=self.provider.active_model.removesuffix(".gguf")
        if running and name!=running:
            state+=" · 已加载 "+running
        display_state=state
        if self.conf.get("mode")==API_FIRST and not self.installing and not self.warming:
            display_state=("API 已配置" if api_provider.configured(self.conf) else "API 未配置")
            display_state+=(" · 本地可用" if name else " · 尚未安装本地备用模型")
        self.summary[1][0].setText(name or "未安装")
        self.summary[1][1].setText(display_state)
        m,s=[b.currentData() is not None for b in self.devices.values()]
        self.summary[2][0].setText("双路可用" if m and s else "发现单路设备" if m or s else "未发现设备")
        self.summary[2][1].setText("语音模型已安装" if audio.ready() else "语音模型待下载")
        self.provider_state.setText(state+"    ·    "+self.summary[2][1].text())
        self.engine_hint.setText(display_state+"   ·   AI 内容请复核")
        self.route_badge.setText("●   "+self.conf["mode"])

    def sample(self):
        if self.probing:
            return
        self.probing=True
        def done(values):
            self.probing=False
            for w,v in zip(self.stats,values):
                w.setText(v)
        self.background(meters,done,lambda _:done(["—"]*4))

    def tick(self):
        self.tick_count+=1
        if self.on_code_page():
            self.sync_code_panel()
        if self.stealth_active and self.tick_count%4==0:
            self.reassert_stealth()
        if self.session and not self.paused:
            self.session.seconds=int(self.duration+time.monotonic()-self.started)
            self.clock.setText(elapsed(self.session.seconds))
            if self.tick_count%30==0:
                self.db.save(self.session)
        if self.tick_count%4==0 and self.stack.currentIndex()==6:
            self.sample()
        if self.provider.tps>0:
            self.stats[6].setText(f"{self.provider.tps:.1f} t/s")
        if getattr(self,"companion",None) is not None:
            self.pump_companion()
            self.refresh_companion_badge()
        self.indicators()

    def showEvent(self,event):
        super().showEvent(event)
        if getattr(self,"stealth_active",False):
            QTimer.singleShot(0,self.reassert_stealth)

    def eventFilter(self,watched,event):
        if (event.type()==QEvent.Type.Show and getattr(self,"stealth_active",False)
                and isinstance(watched,QWidget) and watched is not self and watched.isWindow()):
            self._guard_top_level_widget(watched)
        return super().eventFilter(watched,event)

    @Slot(object)
    def run_post(self,fn):
        if not self.closing:
            fn()

    def post(self,fn):
        if not self.closing:
            self.dispatch.emit(fn)

    def background(self,work,done=None,error=None):
        def run():
            try:
                value=work()
                if done:
                    self.post(lambda:done(value))
            except Exception as exc:
                logging.warning("后台任务失败 %s 任务 %s",type(exc).__name__,getattr(work,"__qualname__","unknown"))
                msg=str(exc)[:200] if isinstance(exc,(RuntimeError,ValueError)) else "操作失败，请检查本地文件、设备或网络。"
                self.post(lambda:(error or self.notice)(msg))
        threading.Thread(target=run,daemon=True).start()

    def _close_audio(self):
        # 先使所有已排队的启动和回调失效。主线程不争用可能仍在加载模型的锁。
        self.audio_id+=1
        engine=self.audio_engine
        if engine is None:
            return
        if hasattr(engine,"request_stop"):
            engine.request_stop()

        def release():
            try:
                engine.stop()
            except Exception as exc:
                logging.warning("音频退出失败 %s",type(exc).__name__)

        # 允许 Qt 立即关闭，进程正常退出前仍等待音频驱动执行清理。
        threading.Thread(target=release,name="AudioCleanup",daemon=False).start()

    def closeEvent(self,event):
        if not self.testing and any(not p._discard() for p in self.pages[3:5]):
            event.ignore()
            return
        self.closing=True
        try:
            try:
                self._close_audio()
            except Exception as exc:
                logging.warning("关闭音频失败 %s", type(exc).__name__)
            if self.probe_token:
                self.probe_token.set()
            try:
                self.cleanup_stealth()
            except Exception as exc:
                logging.warning("关闭窗口隐私/伴读失败 %s", type(exc).__name__)
            self.timer.stop()
            self.token.set()
            if self.session:
                try:
                    self.db.save(self.session)
                except Exception as exc:
                    logging.warning("退出保存面试记录失败 %s", type(exc).__name__)
            try:
                self.pref("geometry",bytes(self.saveGeometry().toBase64()).decode())
            except Exception as exc:
                logging.warning("退出保存窗口位置失败 %s", type(exc).__name__)
        finally:
            for name, action in (("数据库", self.db.close), ("本地模型", self.provider.close)):
                try:
                    action()
                except Exception as exc:
                    logging.warning("关闭%s失败 %s", name, type(exc).__name__)
            event.accept()
            if not self.testing:
                QApplication.instance().quit()
