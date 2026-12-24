"""主页、设置、性能和历史。后台工作由主窗口调度。"""
import os
import subprocess
import threading
from urllib.parse import urlsplit
from pathlib import Path
import psutil
from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QWidget, QCheckBox, QSpinBox, QPlainTextEdit, QKeySequenceEdit, QLineEdit,
    QFileDialog, QMessageBox, QListWidget, QListWidgetItem, QAbstractItemView,
    QHBoxLayout, QGridLayout, QFormLayout, QDialog, QSplitter, QSizePolicy, QApplication
)
from .config import (KEY_GROUPS, API_DEFAULT_BASE, API_DEFAULT_MODEL, MODES, STYLES, MOCKS, SCENES,
                     CODE_LANGUAGES, CODING_SCENE, ROOT)
from . import api_provider
from .widgets import Stepper, label, row, button, page, Hero, card, combo, column, icon
from .storage import elapsed, Interview
from .export import markdown, export


def text_box(hint, height=None, read=False):
    w=QPlainTextEdit()
    w.setPlaceholderText(hint)
    w.setReadOnly(read)
    if height:
        w.setFixedHeight(height)
    return w


def meters():
    cpu=psutil.cpu_percent(interval=.12)
    ram=psutil.virtual_memory()
    gpu=vram="—"
    try:
        s=subprocess.check_output(["nvidia-smi.exe","--query-gpu=utilization.gpu,memory.used,memory.total",
            "--format=csv,noheader,nounits"], creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=3,stderr=subprocess.DEVNULL).decode().splitlines()[0]
        load,used,total=[float(x) for x in s.split(",")]
        gpu=f"{load:.0f} %"
        vram=f"{used/1024:.1f} / {total/1024:.0f} GB"
    except (OSError,ValueError,subprocess.SubprocessError,IndexError):
        pass
    return [f"{cpu:.0f} %",f"{ram.percent:.0f} %",gpu,vram]


class Pages:
    def home_page(self):
        w,l=page("首页","",True)
        hero=Hero()
        hero.setMinimumHeight(195)
        col=column(hero,27,13)
        self.welcome=label("选择今天的练习","hero")
        col.addWidget(self.welcome)
        self.hero_sub=label("","heroSub",True)
        col.addWidget(self.hero_sub)
        col.addStretch()
        self.launch=button("实时面试",lambda:self.go(1),"heroGo","broadcast")
        self.code_launch=button("编程笔试",lambda:self.go(9),"heroGo","code")
        self.mock_launch=button("模拟面试 · AI 提问",lambda:self.go(2),"heroAlt")
        col.addLayout(row(self.launch,self.code_launch,self.mock_launch,None))
        l.addWidget(hero)
        l.addSpacing(3)
        layout=QHBoxLayout()
        layout.setSpacing(14)
        self.summary=[]
        for name, glyph, idx in [("当前简历","file-text",3),("模型与 API","cpu",6),("音频设备","headphones",7)]:
            f,c=card()
            pic=label()
            pic.setPixmap(icon(glyph,"#7775dc").pixmap(23,23))
            c.addLayout(row(pic,label(name,"subtitle"),None,button("查看",lambda n=idx:self.go(n),"link")))
            val=label("检测中","section",True)
            desc=label("","muted",True)
            c.addWidget(val)
            c.addWidget(desc)
            self.summary.append((val,desc))
            layout.addWidget(f,1)
        l.addLayout(layout)
        recent,b=card(21)
        b.addLayout(row(label("最近练习","section"),None,button("全部记录  →",lambda:self.go(5),"link")))
        self.recent=QListWidget()
        self.recent.setObjectName("reading")
        self.recent.setMinimumHeight(112)
        self.recent.itemClicked.connect(self.open_recent)
        b.addWidget(self.recent)
        self.empty=label("还没有练习记录\n面试问题和编程练习将分开保存在本机。","subtitle")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setMinimumHeight(106)
        b.addWidget(self.empty)
        l.addWidget(recent,1)
        return w

    def open_recent(self,item):
        self.find.clear()
        self.go(5)
        self.history_refresh(item.data(Qt.UserRole))

    def update_home(self):
        mask=self.conf["mask_titles"]
        coding=self.in_coding_session()
        self.launch.setText("回到面试" if self.session and not coding and not self.mock else "实时面试")
        self.code_launch.setText("回到笔试" if coding else "编程笔试")
        self.mock_launch.setText("回到模拟" if self.session and self.mock else "模拟面试 · AI 提问")
        if self.session:
            self.welcome.setText("编程笔试进行中" if coding else "模拟面试进行中" if self.mock else "实时面试进行中")
            self.hero_sub.setText("切换面试与笔试会保存当前记录、停止生成并关闭音源。")
        else:
            self.welcome.setText("选择今天的练习")
            self.hero_sub.setText("实时面试可结合本机资料和授权转写。编程笔试只使用核对过的题面，可直接输入或从图片识别。")
        resume=self.library.current_resume()
        self.summary[0][0].setText(("已收起名称" if mask else resume[:21]) if resume else "未选用简历")
        self.summary[0][1].setText("仅引用已确认资料" if resume else "可导入 PDF、Word 或文本")
        self.recent.clear()
        for s in self.db.recent(limit=4):
            name=("编程笔试" if s.scene==CODING_SCENE else s.mode) if mask else s.title[:26]
            item=QListWidgetItem(f"{name}     ·     {s.date[:16]}     ·     {len(s.turns)} 题     {elapsed(s.seconds)}")
            item.setData(Qt.UserRole,s.sid)
            self.recent.addItem(item)
        self.recent.setVisible(bool(self.recent.count()))
        self.empty.setVisible(not self.recent.count())
        self.indicators()

    def model_page(self):
        w,l=page("模型管理","API 优先时按 4B、0.6B 的顺序备用。下拉选项用于本地模式和手动预热。",True)
        f,b=card()
        b.addWidget(label("推理设置","section"))
        self.models=combo([])
        self.models.setMinimumWidth(200)
        self.models.currentIndexChanged.connect(self.model_change)
        self.routing=combo(MODES,self.conf["mode"])
        self.routing.setMinimumWidth(270)
        self.routing.currentTextChanged.connect(self.api_routing_changed)
        b.addLayout(row(self.models,button("预热",self.warmup,"primary"),button("重新检测",self.scan_models),button("下载模型",self.download)))
        self.install_status=label("", "muted", True)
        self.install_status.hide()
        b.addWidget(self.install_status)
        b.addLayout(row(label("思考回复"),self.routing,button("检查 Codex 订阅",self.check_cloud),None))
        self.api_base_edit=QLineEdit(self.conf["api_base"])
        self.api_base_edit.setPlaceholderText(API_DEFAULT_BASE)
        self.api_model_edit=QLineEdit(self.conf["api_model"])
        self.api_model_edit.setPlaceholderText(API_DEFAULT_MODEL)
        self.api_key_edit=QLineEdit(self.conf["api_key"])
        self.api_key_edit.setEchoMode(QLineEdit.Password)
        self.api_key_edit.setPlaceholderText("留空时读取环境变量 INTERVIEW_API_KEY")
        b.addLayout(row(label("API 地址"),self.api_base_edit,label("API 模型"),self.api_model_edit,None))
        self.api_timeout=Stepper()
        self.api_timeout.setRange(2,60)
        self.api_timeout.setSuffix(" 秒")
        self.api_timeout.setValue(self.conf["api_first_timeout"])
        b.addLayout(row(label("API 密钥"),self.api_key_edit,label("简答首字等待"),self.api_timeout))
        self.probe_token=None
        self.probe_button=button("测试连接",self.test_api_connection)
        b.addLayout(row(button("保存 API 设置",self.save_api_settings,"primary"),self.probe_button,None))
        b.addWidget(label("测试会向上方地址发送一条固定短句，可能消耗少量额度。测试通过后请保存设置。","muted",True))
        self.api_status=label(api_provider.describe(self.conf),"muted",True)
        b.addWidget(self.api_status)
        for field in (self.api_base_edit,self.api_model_edit,self.api_key_edit):
            field.textChanged.connect(self.api_edited)
        self.api_timeout.valueChanged.connect(self.api_edited)
        self.provider_state=label("","positive",True)
        b.addWidget(self.provider_state)
        b.addWidget(label("API 优先会把手动提问、模拟和复盘所需的题目、岗位要求、偏好、相关对话和资料片段发给所配置的服务。自动语音题需另行允许。联网查询需逐次确认。原始录音留在本机。","muted",True))
        self.cloud_status=label("Codex 手动模式仍按次确认；API 优先模式不需要官方 Codex CLI。","muted",True)
        b.addWidget(self.cloud_status)
        l.addWidget(f)
        f,b=card()
        b.addWidget(label("运行监测","section"))
        grid=QGridLayout()
        grid.setSpacing(19)
        self.stats=[]
        for idx,k in enumerate(["CPU","内存","NVIDIA GPU","显存","转写耗时","首字响应","生成速度","问题判定"]):
            v=label("—","metric")
            self.stats.append(v)
            r,c=divmod(idx,4)
            grid.addWidget(label(k,"muted"),2*r,c)
            grid.addWidget(v,2*r+1,c)
        b.addLayout(grid)
        b.addWidget(label("占用为整机采样。延迟和速度取最近一次任务，缺少测量时显示横线。","muted",True))
        l.addWidget(f)
        l.addWidget(label(f"模型目录   {ROOT/'models'}","muted",True))
        l.addStretch()
        return w

    def api_routing_changed(self,value):
        self.pref("mode",value)
        self.reset_voice_mode()
        if hasattr(self,"api_status"):
            self.api_status.setText(api_provider.describe(self.conf))
            self.indicators()

    def api_edited(self,*args):
        if self.probe_token:
            self.probe_token.set()
            self.probe_token=None
            self.probe_button.setText("测试连接")
        self.api_status.setText("设置尚未保存。可先测试连接，再保存用于回答。")

    def api_form(self):
        base=self.api_base_edit.text().strip()
        model=self.api_model_edit.text().strip()
        key=self.api_key_edit.text().strip()
        if not api_provider.valid_base(base):
            self.api_status.setText("请输入 HTTPS 服务地址，HTTP 仅限本机回环地址。")
            return None
        if not model:
            self.api_status.setText("请填写 API 模型名，例如 "+API_DEFAULT_MODEL)
            return None
        previous=self.conf["api_base"]
        env_key=os.environ.get("INTERVIEW_API_KEY","").strip()
        old_key=self.conf["api_key"] or env_key
        if (api_provider.valid_base(previous) and urlsplit(base).netloc!=urlsplit(previous).netloc
                and old_key and (not key or key==self.conf["api_key"])):
            self.api_status.setText("服务地址已更换。请先清空旧密钥并保存新地址，再填写对应服务的新密钥；若使用环境变量 INTERVIEW_API_KEY，请先为启动进程更换该变量。")
            return None
        return dict(api_base=base,api_model=model,api_key=key,api_first_timeout=self.api_timeout.value())

    def test_api_connection(self):
        if self.probe_token:
            self.api_edited()
            self.api_status.setText("测试已停止")
            return
        cfg=self.api_form()
        if not cfg:
            return
        if not api_provider.configured(cfg):
            self.api_status.setText("未配置 API 密钥，未发送测试。当前可用本地模型。")
            return
        token=self.probe_token=threading.Event()
        self.probe_button.setText("取消测试")
        self.api_status.setText("正在验证 API 登录和生成能力…")
        def finish(message):
            if self.probe_token is token and not token.is_set():
                self.probe_token=None
                self.probe_button.setText("测试连接")
                self.api_status.setText(message)
        self.background(lambda:api_provider.probe(cfg,token),finish,finish)

    def save_api_settings(self):
        values=self.api_form()
        if not values:
            return
        old=self.conf.copy()
        old_cloud=self.auto_cloud.isChecked()
        if old["api_base"]!=values["api_base"]:
            self.conf["api_auto_consent"]=False
            self.auto_cloud.setChecked(False)
        self.conf.update(values)
        try:
            self.conf.save()
        except (OSError,RuntimeError,ValueError):
            self.conf.update(old)
            self.auto_cloud.blockSignals(True)
            self.auto_cloud.setChecked(old_cloud)
            self.auto_cloud.blockSignals(False)
            self.api_status.setText("设置保存失败，请检查本机凭据保护和目录权限。")
            return
        if old["api_base"]!=values["api_base"]:
            self.reset_voice_mode()
        self.api_status.setText(api_provider.describe(self.conf))
        self.indicators()
        self.notice("API 设置已保存。可点击「测试连接」验证服务。")

    def settings_page(self):
        w,l=page("设置","选择设备与偏好，点击保存应用设置。",True)
        f,b=card()
        b.addLayout(row(label("声音与转写","section"),None,button("刷新设备",self.scan_devices)))
        self.devices={}
        for key,text in [("mic","麦克风"),("system","系统回环")]:
            v=combo([])
            self.devices[key]=v
            b.addLayout(row(label(text),v))
        self.detect=QCheckBox("从系统声音中识别问题，加入问题列表")
        self.auto=QCheckBox("识别后自动回答（默认仅在本机生成）")
        self.auto_cloud=QCheckBox("允许自动语音题使用 API，发送题目、相关对话和命中资料")
        self.detect.setChecked(self.conf["detect_questions"])
        self.auto.setChecked(self.conf["auto"] and self.detect.isChecked())
        self.auto_cloud.setChecked(self.conf["api_auto_consent"] and self.auto.isChecked())
        def sync_switches():
            self.auto.setEnabled(self.detect.isChecked())
            if not self.detect.isChecked():
                self.auto.setChecked(False)
            self.auto_cloud.setEnabled(self.auto.isChecked())
            if not self.auto.isChecked():
                self.auto_cloud.setChecked(False)
        self.detect.toggled.connect(sync_switches)
        self.auto.toggled.connect(sync_switches)
        sync_switches()
        for option in (self.detect,self.auto,self.auto_cloud):
            b.addWidget(option)
        b.addWidget(label("按需回答时，选择识别出的题目再点「生成简答」。自动外发仅在 API 优先模式生效。","muted",True))
        self.silence_ms=Stepper()
        self.silence_ms.setRange(250,2000)
        self.silence_ms.setSingleStep(50)
        self.silence_ms.setSuffix(" ms")
        self.silence_ms.setValue(self.conf["silence_ms"])
        self.retrieval_limit=Stepper()
        self.retrieval_limit.setRange(1,10)
        self.retrieval_limit.setValue(self.conf["retrieval_limit"])
        self.strict_notes=QCheckBox("严格资料模式（未命中本地资料时不生成）")
        self.strict_notes.setChecked(self.conf["strict_notes"])
        self.code_language=combo(CODE_LANGUAGES,self.conf["code_language"])
        b.addLayout(row(label("断句静音"),self.silence_ms,label("资料片段上限"),self.retrieval_limit,
                        label("编程语言"),self.code_language,None))
        b.addWidget(self.strict_notes)
        self.hotwords=QLineEdit(self.conf["hotwords"])
        self.hotwords.setPlaceholderText("自定义热词，用逗号分隔")
        b.addWidget(self.hotwords)
        b.addWidget(label("使用蓝牙耳机时先在 Windows 连接，再刷新并选择端点。切换设备时会短暂中断采集。","muted",True))
        l.addWidget(f)
        f,b=card()
        b.addWidget(label("回答与外观","section"))
        self.theme_box=combo(["跟随系统","浅色","深色"],self.conf["theme"])
        self.font_size=Stepper()
        self.font_size.setRange(12,20)
        self.font_size.setValue(self.conf["size"])
        self.style_box=combo(STYLES,self.conf["style"])
        b.addLayout(row(label("主题"),self.theme_box,label("字号"),self.font_size,label("回答风格"),self.style_box,None))
        self.prompt=text_box("自定义回答偏好，例如优先说明设计权衡与验证办法",72)
        self.prompt.setPlainText(self.conf["prompt"])
        b.addWidget(self.prompt)
        self.warm=QCheckBox("启动时预热本地模型")
        self.warm.setChecked(self.conf["warm"])
        b.addWidget(self.warm)
        self.tts_enabled_setting=QCheckBox("启用机器朗读（Windows 本机语音播报，默认关闭）")
        self.tts_enabled_setting.setChecked(bool(self.conf.get("tts_enabled", False)))
        self.tts_enabled_setting.toggled.connect(self.tts_enabled_changed)
        b.addWidget(self.tts_enabled_setting)
        self.global_keys=QCheckBox("启用系统全局快捷键（会在其他应用中响应截图等操作）")
        self.global_keys.setChecked(self.conf["global_keys"])
        b.addWidget(self.global_keys)
        self.keys={}
        self.show_keys_box=QCheckBox("主界面常驻快捷键说明")
        self.show_keys_box.setChecked(self.conf["show_keys"])
        b.addWidget(self.show_keys_box)
        for group in KEY_GROUPS:
            line=QHBoxLayout()
            for key,title in group:
                self.keys[key]=QKeySequenceEdit(QKeySequence(self.conf[key]))
                line.addWidget(label(title))
                line.addWidget(self.keys[key])
            b.addLayout(line)
        b.addWidget(label("隐藏/显示、截图解题、语音播报、主窗半透明和手机页面控制会尝试注册为系统全局快捷键，切到其他窗口时也能使用；若被占用，应用内快捷键仍有效。主窗不透明度可在左侧栏拖动滑块实时调节。","muted",True))
        l.addWidget(f)
        l.addLayout(row(button("保存设置",self.save_config,"primary"),button("初始向导",self.wizard),None))
        l.addStretch()
        return w

    def targets(self, mock):
        w,l=page("模拟面试 · AI 提问" if mock else "实时面试 · 对方提问",
                 "AI 会根据你的回答追问。要识别真人面试官的问题，请选择实时辅助。" if mock else
                 "进入后可手动提问，或在获得许可后开启系统声音，识别对方的问题。",True)
        f,b=card(23,16)
        company=QLineEdit(self.conf["company"])
        job=QLineEdit(self.conf["job"])
        company.setPlaceholderText("公司名称（可选）")
        job.setPlaceholderText("输入岗位，或从常用岗位中选择")
        presets=combo(["常用岗位","嵌入式软件工程师","FPGA 开发工程师","数字 IC 设计工程师","硬件工程师",
                       "Linux 驱动工程师","自动化工程师","电气工程师","算法工程师","机器学习工程师",
                       "数据分析师","数据库工程师","测试工程师","运维工程师","前端工程师","Java 开发工程师",
                       "C++ 开发工程师","Python 开发工程师","后端开发工程师","产品经理","项目经理",
                       "运营专员","市场营销","销售工程师","财务专员","人力资源专员"])
        presets.setMinimumWidth(145)
        presets.activated.connect(lambda i:job.setText(presets.itemText(i)) if i else None)
        jd=text_box("粘贴招聘要求、技术栈与岗位职责…",152)
        jd.setPlainText(self.conf["jd"])
        b.addWidget(label("面试目标","section"))
        b.addLayout(row(company,job,presets))
        b.addWidget(jd)
        mode=combo(MOCKS) if mock else None
        client=label("", "subtitle",True)
        b.addLayout(row(client,None,button("切换简历",lambda:self.go(3),"link"),
                        button("个人知识库",lambda:self.go(4),"link")))
        if mock:
            b.addLayout(row(label("面试类型"),mode,None))
        b.addWidget(label("默认关闭麦克风和系统声音。获得参与者许可后可单独开启，转写保存在本机，不存原始录音。"
                          "使用 API 时，问题、对话和相关资料会发送至所配置的服务。","muted",True))
        def begin(live_instead=False):
            c,j,d=company.text().strip(),job.text().strip(),jd.toPlainText().strip()
            self.conf.update(company=c,job=j,jd=d)
            for _,other_company,other_job,other_jd in self.target_boxes:
                if other_job is not job:
                    other_company.setText(c)
                    other_job.setText(j)
                    other_jd.setPlainText(d)
            self.conf.save()
            scene=self.conf.get("scene",SCENES[0])
            if scene==CODING_SCENE:
                scene=self.conf["interview_scene"]
            self.begin(Interview(c,j,d,mode.currentText() if mock and not live_instead else "实时辅助",self.library.current_resume(),
                                 scene=scene if scene in SCENES and scene!=CODING_SCENE else SCENES[0]))
        actions=row(button("开始模拟面试" if mock else "进入实时辅助",begin,"primary","play"),None)
        if mock:
            actions.insertWidget(1,button("真人提问，进入实时辅助",lambda:begin(live_instead=True)))
        b.addLayout(actions)
        l.addWidget(f)
        l.addStretch()
        self.target_boxes.append((client,company,job,jd))
        return w

    def history_page(self):
        w,l=page("面试记录","在本机搜索问题、回答、备注和复盘。支持按 Ctrl 或 Shift 多选。")
        self.find=QLineEdit()
        self.find.setPlaceholderText("搜索公司、岗位或面试内容")
        self.find.textChanged.connect(lambda:self.history_refresh())
        l.addLayout(row(self.find,button("删除选中",self.remove_history,"danger"),button("导出",self.export_history,"primary")))
        self.past=QListWidget()
        self.past.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.past.currentItemChanged.connect(self.show_record)
        self.report=text_box("选择一场面试，查看详细记录。",read=True)
        sp=QSplitter()
        sp.addWidget(self.past)
        sp.addWidget(self.report)
        sp.setSizes([265,650])
        l.addWidget(sp,1)
        self.review_progress=label("","muted",True)
        l.addWidget(self.review_progress)
        self.record_name=QLineEdit()
        self.record_name.setPlaceholderText("记录别名")
        self.record_name.setToolTip("仅用于区分和搜索这场面试，保留原公司、岗位和转写。")
        self.notes=QLineEdit()
        self.notes.setPlaceholderText("个人备注")
        self.weak=QLineEdit()
        self.weak.setPlaceholderText("薄弱知识点")
        self.review_btn=button("生成复盘",self.review_record,"primary")
        l.addLayout(row(self.record_name,self.notes,self.weak,button("保存",self.save_notes),self.review_btn))
        return w

    def history_refresh(self,sid=None):
        self.past.blockSignals(True)
        self.past.clear()
        pos=-1 if sid else 0
        for s in self.db.recent(self.find.text()):
            if s.sid==sid:
                pos=self.past.count()
            item=QListWidgetItem(f"{s.title[:17]}\n{s.date[:16]}   ·   {len(s.turns)} 题")
            item.setToolTip(f"{s.title}\n{s.date}　{s.company}　{s.job}")
            item.setData(Qt.UserRole,s.sid)
            self.past.addItem(item)
        self.past.blockSignals(False)
        self.past.setCurrentRow(pos)
        self.show_record()

    def selected(self):
        item=self.past.currentItem()
        if item:
            return self.db.load(item.data(Qt.UserRole))

    def show_record(self,*args):
        s=self.selected()
        if s and s.review:
            from dataclasses import replace
            self.report.setPlainText("面试复盘\n"+s.review+"\n\n──── 面试记录 ────\n"+markdown(replace(s,review="")))
        else:
            self.report.setPlainText(markdown(s) if s else "")
        if not self.review_id:
            self.review_btn.setText("重新复盘" if s and s.review else "生成复盘")
        self.record_name.setText(s.record_name if s else "")
        self.notes.setText(s.notes if s else "")
        self.weak.setText(s.weak if s else "")

    def save_notes(self):
        s=self.selected()
        if s:
            if self.session and self.session.sid==s.sid:
                s=self.session
            renamed = s.record_name != self.record_name.text().strip()
            s.record_name=self.record_name.text().strip()
            s.notes=self.notes.text()
            s.weak=self.weak.text()
            self.db.save(s)
            if renamed:
                self.history_refresh(s.sid)
            else:
                self.show_record()
            self.notice("记录已保存")

    def remove_history(self):
        ids=[it.data(Qt.UserRole) for it in self.past.selectedItems()]
        if not ids:
            return
        if (self.session and self.session.sid in ids) or self.review_id in ids:
            return self.notice("请先结束当前面试或复盘")
        if QMessageBox.question(self,"删除面试记录",f"确定永久删除选中的 {len(ids)} 场记录？",
                QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes:
            self.db.delete(ids)
            self.history_refresh()

    def export_history(self):
        s=self.selected()
        if not s:
            return self.notice("请先选中记录")
        dest,fmt=QFileDialog.getSaveFileName(self,"导出记录",f"面试记录-{s.date[:10]}",
                                             "Markdown (*.md);;PDF (*.pdf);;Word (*.docx)",
                                             options=QFileDialog.Option.DontUseNativeDialog)
        if dest:
            path=Path(dest)
            ext=fmt.split("*")[-1].rstrip(")")
            if path.suffix.lower() not in [".md",".pdf",".docx"]:
                path=path.with_suffix(ext)
            try:
                export(s,path)
                self.notice("已导出到 "+str(path))
            except Exception:
                self.notice("导出失败，请检查文件是否被占用及目录权限。")
