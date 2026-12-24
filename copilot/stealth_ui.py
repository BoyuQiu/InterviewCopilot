"""「窗口与伴读」页面：本窗口隐私显示、截图解题、语音播报与本地双机位。"""
import hashlib
import os
import time
import weakref

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPoint, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QFileDialog, QLabel, QLineEdit, QMenu,
    QMessageBox, QPlainTextEdit, QSizePolicy, QSlider, QSpinBox, QSystemTrayIcon, QWidget,
)
from PySide6.QtGui import QAction, QCursor

from . import companion as companion_api
from . import shortcut as shortcut_api
from . import ocr, stealth as stealth_api, tts
from .config import SCENES, ROOT
from .phone_audio import PhoneInput
from .storage import Interview
from .widgets import Stepper, button, card, column, combo, label, page, row

PROMPT_PRESETS = {
    "结论先行（通用）": "先给一句结论，再列 2–3 个要点；用自然口语，像真人思考，不念稿。",
    "简洁口语（电话/视频）": "尽量用短句和口语表达，回答控制在 80–130 字；先说结论，少用术语堆砌和长列表。",
    "技术深入（原理+取舍）": "先给结论，再解释原理、关键取舍和边界条件；必要时给一个简短例子，不编造项目经历。",
    "诚实不会（不编造）": "遇到不熟悉的问题先坦诚说明不会，再给出可以继续分析的思路或相关知识点，不虚构经历和数据。",
    "英文面试": "Use concise, natural English. Give the conclusion first, then 2–3 supporting points; avoid long lists.",
}


def pixmap_png(pixmap):
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.WriteOnly)
    ok = pixmap.save(buffer, "PNG")
    buffer.close()
    if not ok:
        raise ValueError("截图编码失败")
    return bytes(data)


def image_png(image):
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.WriteOnly)
    ok = image.save(buffer, "PNG")
    buffer.close()
    if not ok:
        raise ValueError("图片编码失败")
    return bytes(data)


class RegionCanvas(QWidget):
    """按比例显示截图并允许拖拽选区，source_rect 返回原图像素坐标。"""

    def __init__(self, pixmap, parent=None):
        super().__init__(parent)
        self.pixmap = pixmap
        self.target = QRectF()
        self.origin = None
        self.selection = QRect()
        self.setMinimumSize(640, 360)
        self.setMouseTracking(True)
        self.setCursor(Qt.CrossCursor)

    def _compute_target(self):
        area = QRectF(self.rect()).adjusted(8, 8, -8, -8)
        if self.pixmap.isNull() or area.width() <= 0 or area.height() <= 0:
            self.target = QRectF()
            return
        width = self.pixmap.width()
        height = self.pixmap.height()
        scale = min(area.width() / width, area.height() / height)
        tw, th = width * scale, height * scale
        self.target = QRectF(area.x() + (area.width() - tw) / 2,
                             area.y() + (area.height() - th) / 2, tw, th)

    def _clamp(self, point):
        if self.target.isEmpty():
            return point
        return QPoint(int(max(self.target.left(), min(self.target.right(), point.x()))),
                      int(max(self.target.top(), min(self.target.bottom(), point.y()))))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#0f1118"))
        self._compute_target()
        if self.target.isEmpty():
            return
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.drawPixmap(self.target.toRect(), self.pixmap,
                           QRectF(0, 0, self.pixmap.width(), self.pixmap.height()))
        if not self.selection.isNull():
            painter.fillRect(self.rect(), QColor(0, 0, 0, 100))
            painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
            painter.drawPixmap(self.selection, self.pixmap,
                               self._map_to_source(self.selection))
            painter.setPen(QPen(QColor("#9ca1ff"), 2))
            painter.drawRect(self.selection)
        painter.setPen(QColor("#ffffff"))
        painter.drawText(18, 26, "拖拽框选题目区域，松开后点「识别选中区域」；Esc 取消")

    def _map_to_source(self, rect):
        if self.target.width() <= 0 or self.target.height() <= 0:
            return QRectF()
        sx = self.pixmap.width() / self.target.width()
        sy = self.pixmap.height() / self.target.height()
        return QRectF((rect.x() - self.target.x()) * sx, (rect.y() - self.target.y()) * sy,
                      rect.width() * sx, rect.height() * sy)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.origin = self._clamp(event.position().toPoint())
            self.selection = QRect(self.origin, self.origin)
            self.update()

    def mouseMoveEvent(self, event):
        if self.origin is not None and event.buttons() & Qt.LeftButton:
            point = self._clamp(event.position().toPoint())
            self.selection = QRect(self.origin, point).normalized()
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.origin is not None:
            point = self._clamp(event.position().toPoint())
            self.selection = QRect(self.origin, point).normalized()
            self.origin = None
            self.update()

    def source_rect(self):
        if self.selection.width() < 6 or self.selection.height() < 6:
            return None
        mapped = self._map_to_source(self.selection).toAlignedRect().intersected(self.pixmap.rect())
        return mapped if not mapped.isEmpty() else None


class RegionDialog(QDialog):
    def __init__(self, parent, pixmap):
        super().__init__(parent)
        self.setWindowTitle("框选截图区域")
        self.pixmap = pixmap
        screen = QGuiApplication.primaryScreen()
        area = screen.availableGeometry() if screen else QRect(0, 0, 1280, 800)
        self.resize(min(1240, int(area.width() * .9)), min(820, int(area.height() * .88)))
        layout = column(self, 14, 10)
        layout.addWidget(label("框选后只识别选区；截图只在本机内存中处理，不保存原图。", "muted", True))
        self.canvas = RegionCanvas(pixmap)
        layout.addWidget(self.canvas, 1)
        buttons = row(button("取消", self.reject), None, button("识别选中区域", self.accept, "primary"))
        layout.addLayout(buttons)

    def result_pixmap(self):
        rect = self.canvas.source_rect()
        return self.pixmap.copy(rect) if rect else None


class StealthUI:
    def stealth_page(self):
        w, layout = page(
            "窗口与伴读",
            "管理本应用窗口的隐私显示、经授权的截图、语音播报和局域网手机伴读。"
            "窗口隐私保护仅作用于本软件。请仅截取已获授权的内容，受保护的画面可能显示为空白。", True)
        frame, body = card(20, 12)
        self.stealth_state = label("未开启", "tag", True)
        body.addLayout(row(label("本窗口隐私", "section"), None, self.stealth_state))
        self.stealth_button = button("开启窗口隐私模式", self.toggle_stealth, "primary", "eye-slash")
        self.stealth_button.setCheckable(True)
        self.stealth_panic_button = button("隐藏/显示", self.toggle_panic)
        body.addLayout(row(self.stealth_button, self.stealth_panic_button, None))
        self.stealth_capture_label = label("", "subtitle", True)
        self.stealth_taskbar_label = label("", "subtitle", True)
        self.stealth_hotkey_label = label("", "muted", True)
        body.addWidget(self.stealth_capture_label)
        body.addWidget(self.stealth_taskbar_label)
        body.addWidget(self.stealth_hotkey_label)
        body.addWidget(label("开启后，主窗会从支持 Windows 显示亲和性的截图/录屏中排除，并尝试隐藏任务栏图标；"
                             "每 2 秒复核一次，窗口重建、切换置顶或新弹出的本应用对话框都会自动恢复保护。"
                             "全局快捷键仍然有效。可在托盘菜单或按隐藏/显示快捷键恢复主窗口。"
                             "不同录屏方式的支持情况可能不同。",
                             "muted", True))
        prompt_frame, prompt_body = card(20, 12)
        prompt_body.addWidget(label("练习提示词", "section"))
        prompt_body.addWidget(label("这里写的是回答表达偏好，会追加到后续生成（最多 350 字）；不会覆盖事实约束、资料确认和禁止编造规则。", "muted", True))
        self.stealth_prompt = QPlainTextEdit()
        self.stealth_prompt.setPlaceholderText("例如：先给结论，再列 3 个要点；口语化，控制在 100 字以内。")
        self.stealth_prompt.setPlainText(self.conf.get("prompt", ""))
        self.stealth_prompt.setMinimumHeight(82)
        self.stealth_prompt.setMaximumHeight(120)
        prompt_body.addWidget(self.stealth_prompt)
        self.stealth_prompt_preset = combo(["选择提示词模板…"] + list(PROMPT_PRESETS), "选择提示词模板…")
        self.stealth_prompt_preset.activated.connect(self.apply_prompt_preset)
        prompt_body.addLayout(row(label("快捷模板"), self.stealth_prompt_preset, None))
        prompt_body.addLayout(row(
            button("保存提示词", self.save_stealth_prompt, "primary"),
            button("生成桌面快捷方式", self.create_desktop_shortcut), None))
        self.stealth_prompt_status = label("提示词尚未修改；保存后对后续回答生效。", "muted", True)
        prompt_body.addWidget(self.stealth_prompt_status)
        prompt_body.addWidget(label(f"授权练习提示：先填岗位/JD并确认简历 → 开启窗口与伴读 → 用系统声音/截图列题 → 按需生成。"
                                    f"快捷键 {self.conf['hide']} 隐藏/显示、{self.conf['shot']} 截图、{self.conf['speak']} 朗读、{self.conf['alpha']} 主窗半透明/恢复（跨应用使用需先在设置启用全局键）。",
                                    "muted", True))
        frame.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        prompt_frame.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        top_row = row(frame, prompt_frame)
        top_row.setStretch(0, 3)
        top_row.setStretch(1, 2)
        layout.addLayout(top_row)

        frame, body = card()
        body.addWidget(label("截图解题", "section"))
        body.addLayout(row(
            button("截图解题", self.capture_and_solve, "primary", "camera"),
            button("框选截图", lambda: self.capture_and_solve(True)),
            button("读取剪贴板图片", self.solve_clipboard),
            button("从图片文件", self.solve_file),
            None,
        ))
        self.shot_status = label("截取当前屏幕后在本机 OCR，再把识别文字作为不可信题目交给本地模型。", "muted", True)
        body.addWidget(self.shot_status)
        body.addWidget(label("截图、剪贴板图片和手机上传图片都只在内存中识别，不保存原图、不调用云端 OCR。"
                             "多栏页面、手写体、图片中的图形题识别率有限，可在生成前用「修正问题」纠正。", "muted", True))
        layout.addWidget(frame)

        frame, body = card()
        body.addWidget(label("语音播报", "section"))
        self.voice_box = combo([], "")
        self.voice_box.addItem("自动（优先中文）", -1)
        self.voice_box.setMinimumWidth(260)
        self.voice_box.currentIndexChanged.connect(self.voice_changed)
        body.addLayout(row(label("系统音色"), self.voice_box,
                           button("刷新音色", lambda: self.refresh_voices(True)), None))
        self.tts_rate = Stepper()
        self.tts_rate.setRange(-10, 10)
        self.tts_rate.setValue(int(self.conf.get("tts_rate", 0)))
        self.tts_rate.valueChanged.connect(lambda value: self.pref("tts_rate", int(value)))
        self.tts_volume = Stepper()
        self.tts_volume.setRange(0, 100)
        self.tts_volume.setSuffix(" %")
        self.tts_volume.setValue(int(self.conf.get("tts_volume", 100)))
        self.tts_volume.valueChanged.connect(lambda value: self.pref("tts_volume", int(value)))
        self.tts_enabled = QCheckBox("启用机器朗读（本机语音播报）")
        self.tts_enabled.setChecked(bool(self.conf.get("tts_enabled", False)))
        self.tts_auto = QCheckBox("回答完成后自动播报简答")
        self.tts_enabled.toggled.connect(self.tts_enabled_changed)
        body.addLayout(row(label("语速"), self.tts_rate, label("音量"), self.tts_volume,
                           self.tts_enabled, None))
        body.addWidget(self.tts_auto)
        self.tts_auto.setChecked(bool(self.conf.get("tts_auto", True)))
        self.tts_auto.toggled.connect(lambda checked: self.pref("tts_auto", bool(checked)))
        self.tts_auto.setEnabled(self.tts_enabled.isChecked())
        body.addLayout(row(button("朗读当前回答", self.speak_current, "primary", "speaker-high"),
                           button("停止播报", self.stop_speaking), None))
        self.tts_status = label(
            "机器朗读已关闭；可在「窗口与伴读 → 语音播报」或「设置」中重新开启。"
            if not self.conf.get("tts_enabled", False)
            else "使用 Windows 本机 SAPI 合成，从默认输出设备播放；建议先连接耳机。",
            "muted", True)
        body.addWidget(self.tts_status)
        body.addWidget(label("机器朗读默认关闭；勾选「启用机器朗读」后，点「朗读当前回答」或按快捷键才会播报。"
                             "同时勾选「回答完成后自动播报简答」时，窗口隐私模式或「电话面试」场景下简答完成后会自动播报。"
                             "关闭总开关会立即停止并禁止自动/手动播报；语音在本机临时合成后立即删除 WAV 文件，不保存音频。",
                             "muted", True))
        layout.addWidget(frame)

        frame, body = card()
        body.addWidget(label("双机位 · 手机伴读", "section"))
        self.companion_toggle = button("开启双机位", self.toggle_companion, "primary")
        self.companion_copy = button("复制配对地址", self.copy_companion_url)
        body.addLayout(row(self.companion_toggle,
                           self.companion_copy,
                           button("刷新地址", self.refresh_companion_url), None))
        self.companion_url = QLineEdit()
        self.companion_url.setReadOnly(True)
        self.companion_url.setPlaceholderText("开启后显示只属于本场面试的局域网配对地址")
        body.addWidget(self.companion_url)
        self.phone_qr=QLabel()
        self.phone_qr.hide()
        body.addWidget(self.phone_qr,0,Qt.AlignHCenter)
        self.phone_role=combo(["手机收音 · 对方提问","手机收音 · 本人作答"])
        self.phone_role.setMinimumWidth(215)
        self.phone_toggle=button("允许本场手机收音",self.toggle_phone,"primary")
        self.phone_status=label("未授权手机收音","muted",True)
        body.addLayout(row(self.phone_role,self.phone_toggle,None))
        body.addWidget(self.phone_status)
        body.addWidget(label("手机收音和双向操作需要 HTTPS。请在 %LOCALAPPDATA%\\InterviewCopilot\\companion-tls 放入 cert.pem 和 key.pem，使用手机信任且与地址匹配的证书。收音须另行授权。","muted",True))
        self.phone_actions = [button(name,lambda action=action:self.phone_command(action))
                    for name,action in [("上翻","up"),("下翻","down"),("回顶部","top"),("朗读","read"),("停止朗读","stop")]]
        body.addLayout(row(label("手机页面"),*self.phone_actions,None))
        body.addWidget(label(
            "手机页面快捷键：" + "、".join(
                f"{title} {self.conf[key]}" for key,title in (
                    ("phone_up","上翻"),("phone_down","下翻"),("phone_top","回顶"),
                    ("phone_read","朗读"),("phone_stop","停读"))) +
            "；开启系统全局快捷键后，切换到面试页面也能发送。", "muted", True))
        self.companion_status = label("", "muted", True)
        body.addWidget(self.companion_status)
        self.companion_remote = QCheckBox("仅本次 HTTPS 配对允许手机切题、固定、请求回答、截图、上传图片和输入题目")
        self.companion_remote.setChecked(False)
        self.companion_remote.toggled.connect(self.companion_remote_changed)
        body.addWidget(self.companion_remote)
        body.addWidget(label("每次配对默认只允许手机查看和朗读。持有链接的人都能看到题目与回答，请勿转发。"
                             "使用 API 时，输入题目或识别出的文字及相关资料可能发给服务商。"
                             "只在可信网络使用，使用后请停止双机位。", "muted", True))
        layout.addWidget(frame)
        layout.addStretch()
        return w

    # ---------- 隐身与全局快捷键 ----------
    def update_stealth_ui(self):
        active = bool(getattr(self, "stealth_active", False))
        try:
            affinity = stealth_api.capture_affinity(int(self.winId())) if active else 0
            hidden = stealth_api.taskbar_hidden(int(self.winId())) if active else False
        except Exception:
            affinity, hidden = -1, False
        if not hasattr(self, "stealth_state"):
            return
        self.stealth_state.setText("已开启" if active else "未开启")
        self.stealth_button.setChecked(active)
        if hasattr(self,"main_protect"):
            self.main_protect.setChecked(active)
            self.main_protect.setText("窗口隐私已开" if active else "窗口隐私模式")
        self.stealth_button.setText("关闭窗口隐私模式" if active else "开启窗口隐私模式")
        if active:
            if affinity == stealth_api.WDA_EXCLUDEFROMCAPTURE:
                capture = "屏幕捕获：已使用 WDA_EXCLUDEFROMCAPTURE 从 Windows 截图/录屏中排除（0x11）"
            elif affinity == stealth_api.WDA_MONITOR:
                capture = "屏幕捕获：已使用 WDA_MONITOR 兼容模式（0x01）；旧版系统/部分采集器可能显示黑块"
            else:
                capture = "屏幕捕获：Windows 未确认显示亲和性（可能不支持或被系统策略阻止）"
            self.stealth_taskbar_label.setText(
                "任务栏/Alt-Tab：" + ("已隐藏（WS_EX_TOOLWINDOW），可用托盘或快捷键恢复" if hidden
                                    else "隐藏未生效；仍可用托盘或快捷键隐藏/显示"))
        else:
            capture = "屏幕捕获：未保护（点击开启后生效）"
            self.stealth_taskbar_label.setText("任务栏/Alt-Tab：正常显示")
        self.stealth_capture_label.setText(capture)
        if hasattr(self,"main_protect"):
            self.main_protect.setToolTip(capture)
        self.stealth_hotkey_label.setText(
            f"快捷键：隐藏/显示 {self.conf['hide']} · 截图 {self.conf['shot']} · 播报 {self.conf['speak']} · 主窗半透明 {self.conf['alpha']}")
        self.update_companion_ui()
        self._update_tts_status(default=False)
    def apply_prompt_preset(self, _index=0):
        name = self.stealth_prompt_preset.currentText()
        if name not in PROMPT_PRESETS:
            return
        self.stealth_prompt.setPlainText(PROMPT_PRESETS[name])
        self.stealth_prompt_status.setText("已套用模板「" + name + "」；点「保存提示词」后用于后续回答。")

    def save_stealth_prompt(self):
        value = self.stealth_prompt.toPlainText().strip()
        if len(value) > 350:
            value = value[:350]
            self.stealth_prompt.setPlainText(value)
        self.conf["prompt"] = value
        try:
            self.conf.save()
        except Exception:
            self.stealth_prompt_status.setText("提示词保存失败，请检查本机应用目录权限。")
            return
        if hasattr(self, "prompt"):
            self.prompt.setPlainText(value)
        self.stealth_prompt_status.setText("提示词已保存（" + str(len(value)) + " 字），将作为表达偏好用于后续回答。")
        self.notice("练习提示词已保存")

    def create_desktop_shortcut(self):
        self.stealth_prompt_status.setText("正在生成桌面快捷方式…")

        def done(path):
            self.stealth_prompt_status.setText("已生成桌面快捷方式：" + str(path))
            self.notice("桌面快捷方式已生成")

        def fail(message):
            self.stealth_prompt_status.setText("桌面快捷方式创建失败：" + str(message)[:140])
            self.notice("桌面快捷方式创建失败")

        try:
            self.background(shortcut_api.create_desktop_shortcut, done, fail)
        except Exception as exc:
            fail(exc)

    def set_stealth(self, enabled, quiet=False):
        enabled = bool(enabled)
        changed = bool(getattr(self, "stealth_active", False)) != enabled or self.conf.get("stealth") != enabled
        if changed:
            previous = self.conf.get("stealth", False)
            self.conf["stealth"] = enabled
            try:
                self.conf.save()
            except Exception as exc:
                self.conf["stealth"] = previous
                self.update_stealth_ui()
                if not quiet:
                    self.notice("窗口隐私设置保存失败，未切换保护状态：" + str(exc)[:80])
                return False
        self.stealth_active = enabled
        self.stealth_capture_ok = False
        if not enabled:
            self._release_stealth_windows()
        try:
            handle = int(self.winId())
            ok = stealth_api.set_capture_protection(handle, enabled)
            self.stealth_capture_ok = bool(enabled and ok and stealth_api.capture_affinity(handle)
                                           in (stealth_api.WDA_MONITOR, stealth_api.WDA_EXCLUDEFROMCAPTURE))
            stealth_api.set_taskbar_hidden(handle, enabled)
        except Exception:
            self.stealth_capture_ok = False
        if enabled:
            self.reassert_stealth()
            self._ensure_tray()
            if hasattr(self, "tray") and self.tray is not None:
                self.tray.show()
        else:
            if hasattr(self, "tray") and self.tray is not None:
                self.tray.hide()
            if getattr(self, "_panicked", False):
                self._panicked = False
                self._panic_restore = None
                self.show()
        self.update_stealth_ui()
        if not quiet and enabled:
            if self.stealth_capture_ok:
                self.notice("窗口隐私模式已开启：窗口已从 Windows 屏幕捕获排除，并保留托盘与全局快捷键。")
            else:
                self.notice("窗口隐私模式已开启，但 Windows 未确认窗口捕获保护；请检查系统版本或安全策略。")
        return True

    def reassert_stealth(self, protect_dialogs=True):
        """周期性恢复主窗保护，并让本进程新弹出的可见窗口同样不进入捕获。"""
        if not getattr(self, "stealth_active", False):
            return False
        try:
            handle = int(self.winId())
            self.stealth_capture_ok = bool(
                stealth_api.set_capture_protection(handle, True)
                and stealth_api.capture_affinity(handle)
                in (stealth_api.WDA_MONITOR, stealth_api.WDA_EXCLUDEFROMCAPTURE))
            stealth_api.set_taskbar_hidden(handle, True)
            if protect_dialogs:
                guarded = getattr(self, "_guarded_windows", None)
                if guarded is None:
                    guarded = {}
                    self._guarded_windows = guarded
                for widget in QApplication.topLevelWidgets():
                    self._guard_top_level_widget(widget, handle)
            return self.stealth_capture_ok
        except Exception:
            self.stealth_capture_ok = False
            return False

    def _guard_top_level_widget(self, widget, main_handle=None):
        """同步保护一个新显示的本进程顶层窗口；由应用事件过滤器在首次绘制前调用。"""
        if (not getattr(self, "stealth_active", False) or widget is self
                or not widget.isWindow() or widget.windowType() in (Qt.Popup, Qt.ToolTip)):
            return False
        guarded = getattr(self, "_guarded_windows", None)
        if guarded is None:
            guarded = {}
            self._guarded_windows = guarded
        try:
            main_handle = int(self.winId()) if main_handle is None else main_handle
            child = int(widget.winId())
            if not child or child == main_handle:
                return False
            record = guarded.get(child)
            # 对话框关闭后句柄可能被同进程的新窗口复用；引用不同则重新记录。
            if record is None or record[0]() is not widget:
                guarded[child] = (
                    weakref.ref(widget),
                    stealth_api.capture_affinity(child),
                    stealth_api.taskbar_hidden(child),
                )
            stealth_api.set_capture_protection(child, True)
            stealth_api.set_taskbar_hidden(child, True)
            return True
        except Exception:
            return False

    def _release_stealth_windows(self):
        guarded = getattr(self, "_guarded_windows", None) or {}
        for handle, (widget_ref, affinity, hidden) in list(guarded.items()):
            widget = widget_ref()
            if widget is None:
                continue
            try:
                if int(widget.winId()) != handle:
                    continue
                stealth_api.set_capture_protection(
                    handle, affinity in (stealth_api.WDA_MONITOR, stealth_api.WDA_EXCLUDEFROMCAPTURE))
                stealth_api.set_taskbar_hidden(handle, bool(hidden))
            except Exception:
                pass
        guarded.clear()

    def toggle_stealth(self):
        self.set_stealth(not bool(getattr(self, "stealth_active", False)))

    def _main_opacity(self):
        return max(0.30, min(1.0, float(self.conf.get("main_alpha", .88))))

    def _set_main_opacity_percent(self, value, save=True):
        percent=max(30,min(100,int(value)))
        alpha=percent/100.0
        self.conf["main_alpha"]=alpha
        if percent<100:
            self._main_alpha_memory=alpha
        slider=getattr(self,"main_alpha_slider",None)
        if slider is not None:
            slider.blockSignals(True)
            slider.setValue(percent)
            slider.blockSignals(False)
            slider.setToolTip(f"拖动调节主窗口不透明度（含侧栏与文字）；{self.conf['alpha']} 切换半透明/恢复")
        if hasattr(self,"main_alpha_label"):
            self.main_alpha_label.setText(f"{percent}%")
        self.setWindowOpacity(alpha)
        if save:
            self.conf.save()

    def main_opacity_changed(self, value):
        self._set_main_opacity_percent(value)

    def toggle_main_alpha(self):
        """在 100% 与上次的实用半透明值之间切换主窗口整体不透明度。"""
        current=self._main_opacity()
        if current<0.999:
            target=100
        else:
            target=round(self._main_alpha_memory*100)
            if target>=100:
                target=88
        self._set_main_opacity_percent(target)
        self.notice("主窗已恢复不透明" if target==100 else f"主窗半透明：不透明度 {target}%")

    def toggle_panic(self):
        if self.isVisible():
            self._ensure_tray()
            if getattr(self, "tray", None) is not None:
                self.tray.show()
            elif not self.testing and not self.hotkey_status.get("hide"):
                self.showMinimized()
                return
            self._panicked = True
            self.hide()
        else:
            self.show_main()

    def show_main(self):
        self._panicked = False
        self.show()
        self.raise_()
        self.activateWindow()
        if getattr(self, "stealth_active", False):
            self.reassert_stealth()
            QTimer.singleShot(0, self.reassert_stealth)

    def _ensure_tray(self):
        if self.testing or not QSystemTrayIcon.isSystemTrayAvailable():
            return
        if getattr(self, "tray", None) is not None:
            return
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.tray.setToolTip("Interview Copilot · 窗口隐私")
        menu = QMenu(self)
        actions = [
            ("显示主窗口", self.show_main),
            ("隐藏 / 显示 (" + self.conf["hide"] + ")", self.toggle_panic),
            ("截图解题 (" + self.conf["shot"] + ")", self.capture_and_solve),
            ("朗读当前回答 (" + self.conf["speak"] + ")", self.speak_current),
            ("主窗半透明/恢复 (" + self.conf["alpha"] + ")", self.toggle_main_alpha),
            (None, None),
            ("退出", self.close),
        ]
        for text, slot in actions:
            if text is None:
                menu.addSeparator()
                continue
            action = QAction(text, self)
            action.triggered.connect(lambda checked=False, fn=slot: fn())
            menu.addAction(action)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_activated)

    def _tray_activated(self, reason):
        if reason == QSystemTrayIcon.Trigger:
            if self.isVisible():
                self.toggle_panic()
            else:
                self.show_main()

    def setup_global_hotkeys(self):
        if self.testing or not stealth_api.IS_WINDOWS:
            return {}
        try:
            # 单独创建一个永不显示的窗口接收 WM_HOTKEY，避免主窗切换窗口标志后句柄变化。
            self._hotkey_window = QWidget()
            self._hotkey_hwnd = int(self._hotkey_window.winId())
            self.hotkeys = stealth_api.GlobalHotkeys()
            QApplication.instance().installNativeEventFilter(self.hotkeys)
            self.rebind_hotkeys()
        except Exception:
            self.hotkeys = None
            self.hotkey_status = {}
        return self.hotkey_status

    def rebind_hotkeys(self):
        if self.hotkeys is None or self.testing:
            return {}
        if not self.conf.get("global_keys",False):
            self.hotkeys.unregister()
            self.hotkey_status={}
            return {}
        self.hotkey_status = self.hotkeys.register({
            "hide": self.conf["hide"], "shot": self.conf["shot"], "speak": self.conf["speak"],
            "alpha": self.conf["alpha"],
            "phone_up": self.conf["phone_up"], "phone_down": self.conf["phone_down"],
            "phone_top": self.conf["phone_top"], "phone_read": self.conf["phone_read"],
            "phone_stop": self.conf["phone_stop"]},
            getattr(self, "_hotkey_hwnd", None))
        self.hotkeys.set_callback("hide", self.toggle_panic)
        self.hotkeys.set_callback("shot", self.capture_and_solve)
        self.hotkeys.set_callback("speak", self.speak_current)
        self.hotkeys.set_callback("alpha", self.toggle_main_alpha)
        for key,action in (("phone_up","up"),("phone_down","down"),("phone_top","top"),
                           ("phone_read","read"),("phone_stop","stop")):
            self.hotkeys.set_callback(key,lambda action=action:self.phone_command(action))
        failed = [name for name, ok in self.hotkey_status.items() if not ok]
        if failed and not self.closing:
            titles = {"hide": "隐藏/显示", "shot": "截图解题", "speak": "语音播报", "alpha": "主窗半透明",
                      "phone_up": "手机上翻", "phone_down": "手机下翻", "phone_top": "手机回顶",
                      "phone_read": "手机朗读", "phone_stop": "手机停读"}
            self.notice("部分全局快捷键被占用或为系统保留：" + "、".join(titles.get(name, name) for name in failed) + "；应用内快捷键仍有效。")
        return self.hotkey_status

    # ---------- 截图解题 ----------
    def grab_current_screen(self):
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        return screen.grabWindow(0) if screen is not None else QPixmap()

    def _capture_for_solve(self, *, remote=None):
        restore = []
        if not getattr(self, "stealth_active", False):
            for widget in (self,):
                if not widget.isVisible():
                    continue
                try:
                    handle = int(widget.winId())
                    before = stealth_api.capture_affinity(handle)
                    if stealth_api.set_capture_protection(handle, True):
                        restore.append((handle, before))
                except Exception:
                    pass
            if restore:
                QApplication.processEvents()
                time.sleep(0.07)
        try:
            if not self._remote_valid(remote):
                return None
            return self.grab_current_screen()
        finally:
            for handle, before in restore:
                try:
                    stealth_api.set_capture_protection(handle, before in (stealth_api.WDA_MONITOR,
                                                                           stealth_api.WDA_EXCLUDEFROMCAPTURE))
                except Exception:
                    pass

    def _set_shot_status(self, text):
        if hasattr(self, "shot_status"):
            self.shot_status.setText(text)
        if hasattr(self,"main_feedback"):
            self.main_feedback.setText(text[:90])

    def capture_and_solve(self, select_region=False, *, remote=None):
        if self.closing or not self._remote_valid(remote):
            return
        pixmap = self._capture_for_solve(remote=remote)
        if not self._remote_valid(remote):
            return
        if pixmap is None or pixmap.isNull():
            self._set_shot_status("无法读取屏幕截图，请检查远程桌面或显示设置。")
            return
        if select_region:
            dialog = RegionDialog(self, pixmap)
            region_guard = []
            try:
                handle = int(dialog.winId())
                before = stealth_api.capture_affinity(handle)
                if stealth_api.set_capture_protection(handle, True):
                    region_guard.append((handle, before))
            except Exception:
                pass
            try:
                accepted = dialog.exec() == QDialog.Accepted
            finally:
                for handle, before in region_guard:
                    try:
                        stealth_api.set_capture_protection(
                            handle, before in (stealth_api.WDA_MONITOR, stealth_api.WDA_EXCLUDEFROMCAPTURE))
                    except Exception:
                        pass
            if not accepted:
                return
            chosen = dialog.result_pixmap()
            if chosen is None or chosen.isNull():
                self._set_shot_status("没有选中有效区域。")
                return
            pixmap = chosen
        try:
            data = pixmap_png(pixmap)
        except Exception:
            self._set_shot_status("截图编码失败，请重试。")
            return
        self._set_shot_status("已截图，正在本机 OCR…")
        self.recognize_image(data,"屏幕截图 · 自动解题",remote=remote)

    def _shot_failed(self, message):
        self._set_shot_status("截图识别失败：" + str(message)[:120])
        if not self.closing:
            self.notice(self.shot_status.text() if hasattr(self, "shot_status") else "截图识别失败")

    def solve_ocr_result(self, text, origin="屏幕截图 · 自动解题"):
        questions = ocr.numbered_questions(text)
        if not questions:
            self._set_shot_status("没有识别到清晰文字，请放大题目或框选关键区域后重试。")
            return
        self._set_shot_status("OCR 完成，正在本地解答…")
        for question in questions:
            self.solve_text(question, origin)

    def solve_clipboard(self):
        image = QApplication.clipboard().image()
        if image is None or image.isNull():
            self._set_shot_status("剪贴板里没有图片。")
            return
        try:
            data = image_png(image)
        except Exception:
            self._set_shot_status("剪贴板图片读取失败。")
            return
        self._set_shot_status("已读取剪贴板图片，正在本机 OCR…")
        self.recognize_image(data,"剪贴板图片 · 自动解题")

    def solve_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择题目图片", "",
                                              "图片 (*.png *.jpg *.jpeg *.webp *.bmp)",
                                              options=QFileDialog.Option.DontUseNativeDialog)
        if not path:
            return
        try:
            data = open(path, "rb").read()
        except OSError:
            self._set_shot_status("图片文件无法读取。")
            return
        self.solve_image_bytes(data, "图片文件 · 自动解题")

    def solve_image_bytes(self, data, origin="图片 · 自动解题", *, remote=None):
        if not self._remote_valid(remote):
            return
        image = QImage.fromData(data)
        if image is None or image.isNull():
            self._set_shot_status("无法读取图片，请使用 PNG、JPEG、WebP 或 BMP。")
            return
        try:
            png = image_png(image)
        except Exception:
            self._set_shot_status("图片编码失败。")
            return
        self._set_shot_status("已收到图片，正在本机 OCR…")
        self.recognize_image(png,origin,remote=remote)

    def recognize_image(self,data,origin,*,remote=None):
        if not self._remote_valid(remote):
            return
        if remote is None:
            # 本地新截图仍采用“最新请求优先”；手机连续上传各自独立完成，避免同批互斥。
            self.ocr_epoch=getattr(self,"ocr_epoch",0)+1
            epoch=self.ocr_epoch
        else:
            epoch=None
        sid=self.session.sid if self.session else None
        def valid():
            return not self.closing and self._remote_valid(remote) and (epoch is None or self.ocr_epoch==epoch) and (
                self.session.sid if self.session else None)==sid
        self.background(lambda:ocr.extract_text(data),
            lambda text:self.solve_ocr_result(text,origin) if valid() else None,
            lambda msg:self._shot_failed(msg) if valid() else None)

    def solve_text(self, text, origin="手动题目"):
        question = ocr.question_text(text)
        if not question:
            self._set_shot_status("题目为空。")
            return
        if getattr(self, "closing", False):
            return
        if not self.session:
            session = Interview(self.conf.get("company", ""), self.conf.get("job", ""),
                                self.conf.get("jd", ""), "实时辅助", self.library.current_resume(),
                                scene=self.conf.get("scene", SCENES[0]))
            self.begin(session)
        if self.mock:
            self.notice("模拟面试中不能同时截图解题；请先结束模拟面试。")
            return
        if self.paused:
            self._set_shot_status("面试已暂停，请先继续面试再解题。")
            return
        self._set_shot_status("已取得题目，正在生成答案…")
        self.ask(question, True, origin)

    # ---------- 语音播报 ----------
    def _update_tts_status(self, default=True, text=""):
        if not hasattr(self, "tts_status"):
            return
        if text:
            self.tts_status.setText(text)
        elif default:
            self.tts_status.setText("使用 Windows 本机 SAPI 合成，从默认输出设备播放；建议先连接耳机。")
        if text and hasattr(self,"main_feedback"):
            self.main_feedback.setText(text[:90])

    def refresh_voices(self, force=False):
        if getattr(self, "_voices_loading", False):
            if force:
                self._voices_force_pending = True
            return
        if getattr(self, "_voices_loaded", False) and not force:
            return
        self._voices_loading = True
        self._voices_force_pending = False
        sequence = getattr(self, "_voices_seq", 0) + 1
        self._voices_seq = sequence
        def done(found):
            if sequence != getattr(self, "_voices_seq", 0):
                return
            self._voices_loading = False
            self._voices_loaded = True
            if getattr(self, "closing", False) or not hasattr(self, "voice_box"):
                return
            box = self.voice_box
            box.blockSignals(True)
            box.clear()
            box.addItem("自动（优先中文）", -1)
            for index, (name, _identifier) in enumerate(found or ()):
                box.addItem(name, index)
            wanted = int(self.conf.get("voice", -1))
            idx = box.findData(wanted)
            box.setCurrentIndex(idx if idx >= 0 else 0)
            box.blockSignals(False)
            if idx < 0:
                self.conf["voice"] = -1
            if getattr(self, "_voices_force_pending", False):
                self._voices_force_pending = False
                QTimer.singleShot(0, lambda: self.refresh_voices(True))
        def fail(_message):
            if sequence != getattr(self, "_voices_seq", 0):
                return
            self._voices_loading = False
            self._voices_loaded = False
            if getattr(self, "_voices_force_pending", False):
                self._voices_force_pending = False
                QTimer.singleShot(0, lambda: self.refresh_voices(True))
        def work():
            if not tts.available():
                return ()
            return tts.refresh_voices() if force else tts.voices()
        try:
            self.background(work, done, fail)
        except Exception:
            self._voices_loading = False

    def voice_changed(self, index):
        value = self.voice_box.itemData(index)
        if value is not None:
            self.pref("voice", int(value))

    def on_stealth_page(self):
        self.refresh_voices(False)
        self.update_stealth_ui()

    def tts_enabled_changed(self, checked):
        enabled = bool(checked)
        self.pref("tts_enabled", enabled)
        for name in ("tts_enabled", "tts_enabled_setting"):
            box = getattr(self, name, None)
            if box is not None and box.isChecked() != enabled:
                box.blockSignals(True)
                box.setChecked(enabled)
                box.blockSignals(False)
        if hasattr(self, "tts_auto"):
            self.tts_auto.setEnabled(enabled)
        if not enabled:
            self.stop_speaking(quiet=True)
            self._update_tts_status(text="机器朗读已关闭；可在「窗口与伴读 → 语音播报」或「设置」中重新开启。")
        else:
            self._update_tts_status(default=True)

    def speak_text(self, text, keyword_line=False):
        if not self.conf.get("tts_enabled", False):
            self._update_tts_status(text="机器朗读已关闭；请先在「窗口与伴读 → 语音播报」或「设置」中勾选「启用机器朗读」。")
            return
        clean = tts.speech_text(text, keyword_line=keyword_line)
        if not clean:
            self._update_tts_status(text="没有可播报的文字。")
            return
        if not tts.available():
            self._update_tts_status(text="当前系统不支持本机 SAPI 语音播报。")
            return
        self.stop_speaking(quiet=True)
        self.tts_id = getattr(self, "tts_id", 0) + 1
        seq = self.tts_id
        self._update_tts_status(text="正在本机合成语音…")
        try:
            voice = int(self.voice_box.currentData()) if hasattr(self, "voice_box") and self.voice_box.currentData() is not None else int(self.conf.get("voice", -1))
        except (TypeError, ValueError):
            voice = -1
        rate, volume = int(self.conf.get("tts_rate", 0)), int(self.conf.get("tts_volume", 100))

        def work():
            return tts.synthesize(clean, voice=voice, rate=rate, volume=volume)

        def done(data):
            if seq != getattr(self, "tts_id", 0) or getattr(self, "closing", False):
                return
            self._last_tts_wav = data
            if not data:
                self._update_tts_status(text="语音合成为空。")
                return
            if self.testing:
                self._update_tts_status(text="语音合成完成（测试模式不播放）。")
                return
            try:
                tts.play(data)
                self._update_tts_status(text="正在播报当前回答…")
            except Exception:
                self._update_tts_status(text="语音播放失败，请检查默认输出设备。")

        def fail(message):
            if seq == getattr(self, "tts_id", 0) and not getattr(self, "closing", False):
                self._update_tts_status(text=str(message)[:140])

        self.background(work, done, fail)

    def speak_current(self):
        if not self.conf.get("tts_enabled", False):
            self.notice("机器朗读已关闭；请先在设置中勾选「启用机器朗读」")
            return
        if not self.session:
            self.notice("还没有面试会话或可播报的回答")
            return
        turn = self.current()
        key = getattr(self, "layer_name", "short") or "short"
        text = turn.get(key, "") if turn else ""
        if key == "more":
            extra = turn.get("extra", "").strip()
            if extra:
                text = (text.rstrip() + "\n" + extra).strip() if text.strip() else extra
        if not text:
            text = turn.get("short", "") if turn else ""
            key = "short"
        if not text:
            self.notice("当前问题还没有回答")
            return
        self.speak_text(text, keyword_line=(key == "short"))

    def stop_speaking(self, quiet=False):
        self.tts_id = getattr(self, "tts_id", 0) + 1
        try:
            tts.stop()
        except Exception:
            pass
        if not quiet:
            self._update_tts_status(text="已停止播报。")

    def answer_committed(self, turn, field, value, source, scene=None):
        if (field == "short" and turn is self.current() and not self.paused and source != "资料不足"
                and self.conf.get("tts_enabled", False) and self.conf.get("tts_auto", True)):
            if scene is None:
                scene = getattr(self.session, "scene", "") if self.session else ""
            if getattr(self, "stealth_active", False) or scene == "电话面试":
                self.speak_text(value, keyword_line=True)
        self.publish_companion()

    # ---------- 双机位 ----------
    def phone_command(self,action):
        if self.companion and not self.companion.secure:
            return self.notice("HTTP 仅供查看，控制手机页面需要 HTTPS")
        if self.companion and getattr(self.companion,"connected",False):
            self.companion.send_command(action)
            title={"up":"上翻","down":"下翻","top":"回顶部","read":"朗读","stop":"停止朗读"}.get(action,action)
            self.notice("已发送至手机："+title)
        else:
            self.notice("请先用手机打开双机位页面")

    def stop_phone(self):
        receiver=getattr(self,"phone_input",None)
        self.phone_input=None
        if receiver:
            receiver.close()
            self.record_badge.setText("●  采集中" if not self.paused and any(x.isChecked() for x in self.inputs.values()) else "")
            if self.companion:
                self.companion.set_receiver(None)
            if self.session:
                local_mic, local_system = self.inputs["mic"].isChecked(), self.inputs["system"].isChecked()
                if not local_mic and not local_system:
                    self.partial.clear()
                    self.mic_turn=None
                    from .engine import Detector
                    self.detector=Detector(domain=getattr(self.session,"job","") if self.session else "",
                                           hotwords=getattr(self.session,"hotwords","") if self.session else "")
                else:
                    # 另一角色本地音源可能正在处理中途；只清理手机接收器独占的状态。
                    if receiver.role=="system" and not local_system:
                        from .engine import Detector
                        self.detector=Detector(domain=getattr(self.session,"job","") if self.session else "",
                                               hotwords=getattr(self.session,"hotwords","") if self.session else "")
                    if receiver.role=="mic" and not local_mic:
                        self.mic_turn=None
                        if not local_system:
                            self.partial.clear()
        self.phone_heard=""
        if hasattr(self,"phone_toggle"):
            self.phone_toggle.setText("允许本场手机收音")
            self.phone_role.setEnabled(True)
            self.phone_status.setText("未授权手机收音")
        self.publish_companion()

    def toggle_phone(self):
        if getattr(self,"phone_input",None):
            self.stop_phone()
            return
        session,server=self.session,self.companion
        if not session or self.paused or not server:
            return self.notice("先进入进行中的面试并开启双机位")
        if not server.secure:
            return self.notice("手机收音需要 HTTPS，请先配置证书后重新开启双机位")
        role="mic" if self.phone_role.currentIndex() else "system"
        if role=="system" and (self.mock or not self.conf["detect_questions"]):
            return self.notice("请在实时辅助开启判题，模拟面试请选本人作答")
        if self.inputs[role].isChecked():
            return self.notice("请先关闭电脑上的同类音源，避免重复转写")
        cloud=role=="system" and self.voice_route()==2
        scope="已选择自动 API，问题及命中资料将发送至服务商。" if cloud else "原始语音仅在电脑本地识别，手动生成和复盘按所选模型设置处理。"
        if QMessageBox.question(self,"本场手机收音",scope+"已取得参与者许可并允许配对设备发送语音吗？",
                QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:
            return
        if self.session is not session or self.companion is not server or self.paused:
            return
        def valid():
            return (not self.closing and self.session is session and self.companion is server
                    and self.phone_input is receiver and not self.paused)
        def deliver(src,text,final,ms,started):
            if not valid():
                return
            self.phone_heard=text[-180:]
            self.phone_status.setText("手机收音 · "+("已识别" if final else "识别中"))
            self.transcribed(src,text,final,ms,started,phone=True)
            self.publish_companion()
        def fail(message):
            if valid():
                self.stop_phone()
                self.notice(message)
        receiver=PhoneInput(role,self.conf["hotwords"],max(250,min(2000,self.conf["silence_ms"]))/1000,
                lambda *a:self.post(lambda:deliver(*a)),lambda err:self.post(lambda:fail(err)))
        self.phone_input=receiver
        self.phone_role.setEnabled(False)
        self.phone_toggle.setText("停止并撤销手机收音")
        self.phone_status.setText("已授权，等待手机端开始")
        self.publish_companion()
        server.set_receiver(receiver)
        self.background(receiver.run,error=fail)

    def companion_state(self):
        turn = self.current() if self.session else {}
        short = turn.get("short", "")
        preview = getattr(self, "preview", None)
        short_busy = bool(self.generating and getattr(self, "generation_kind", "") == "short")
        if preview and preview[0] is turn and preview[1] == "short":
            short = preview[2]
        done = bool(short and not short_busy)
        speech = tts.speech_text(short, keyword_line=True) if done else ""
        speech_key = ""
        if speech:
            speech_key = hashlib.sha1((str(turn.get("at", "")) + "|" + short).encode("utf-8")).hexdigest()[:16]
        return {
            "position": (f"第 {self.questions.currentRow()+1} / {len(self.session.turns)} 题" if turn else "等待题目")
                        + (" · 已固定" if self.hold.isChecked() else "")
                        + (f" · 排队 {len(self.answer_queue)}" if self.answer_queue else ""),
            "route": ["按需回答","自动本地","自动 API"][self.voice_route()],
            "heard": getattr(self,"phone_heard",""),
            "question": turn.get("q", ""), "short": short, "answer": short,
            "detail": turn.get("detail", ""), "more": turn.get("more", ""),
            "extra": turn.get("extra", ""), "origin": turn.get("origin", ""),
            "busy": short_busy, "done": done, "speech": speech, "speech_key": speech_key,
        }

    def publish_companion(self):
        server = getattr(self, "companion", None)
        if server is not None:
            try:
                server.set_state(self.companion_state())
            except Exception:
                pass

    def toggle_companion(self):
        if getattr(self, "companion", None) is not None:
            self.stop_companion()
            return
        try:
            host = companion_api.lan_ip()
            tls_dir=ROOT/"companion-tls"
            tls_dir = tls_dir if tls_dir.exists() else None
            plain_lan = tls_dir is None and not companion_api.is_loopback(host)
            if plain_lan:
                choice = QMessageBox.question(
                    self, "确认启用未加密的局域网伴读",
                    "未配置 HTTPS。配对链接、题目和回答将通过 HTTP 明文传输，可能被网络中的其他人读取。"
                    "本次只支持查看和手机本地朗读，不能远程操作或收音。\n\n"
                    "请勿在公共网络使用。已确认当前网络可信并同意仅本次开启吗？",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
                if choice != QMessageBox.Yes or self.closing or self.companion:
                    self.update_companion_ui()
                    return
            server = companion_api.CompanionServer(host=host, tls_dir=tls_dir,
                                                   allow_plain_lan=plain_lan)
            server.set_state(self.companion_state())
            server.start()
        except Exception as exc:
            self.notice("无法开启双机位：" + str(exc)[:120])
            return
        self.companion = server
        def qr():
            import cv2
            code=cv2.QRCodeEncoder_create().encode(server.url)
            code=cv2.copyMakeBorder(code,4,4,4,4,cv2.BORDER_CONSTANT,value=255)
            return QImage(code.data,code.shape[1],code.shape[0],code.strides[0],QImage.Format_Grayscale8).copy()
        def show_qr(image):
            if self.companion is server:
                self.phone_qr.setPixmap(QPixmap.fromImage(image).scaledToWidth(image.width()*4))
                self.phone_qr.show()
        self.background(qr,show_qr,lambda e:None)
        self._companion_was_connected = False
        self.update_companion_ui()
        self.notice("双机位已开启，手机默认只读。请妥善保管配对地址。")

    def stop_companion(self):
        self.stop_phone()
        self.phone_qr.clear()
        self.phone_qr.hide()
        self.ocr_epoch=getattr(self,"ocr_epoch",0)+1
        server = getattr(self, "companion", None)
        self.companion = None
        if server is not None:
            try:
                server.stop()
            except Exception:
                pass
        if hasattr(self, "companion_url"):
            self.companion_url.clear()
        self.update_companion_ui()

    def copy_companion_url(self):
        server = getattr(self, "companion", None)
        if server is None:
            self.notice("请先开启双机位")
            return
        QApplication.clipboard().setText(server.url)
        self.notice("配对地址已复制；请只在当前局域网内使用。")

    def refresh_companion_url(self):
        if getattr(self, "companion", None) is None:
            self.notice("双机位尚未开启")
            return
        self.notice("当前配对地址：" + self.companion.url)

    def companion_remote_changed(self, checked):
        server = getattr(self, "companion", None)
        if checked and (not server or not server.secure):
            self.update_companion_ui()
            return self.notice("远程操作需要先开启 HTTPS 双机位")
        if not checked:
            # 重新授权不能复活已经撤销的操作，亦不影响本机图片识别。
            self._remote_epoch = getattr(self, "_remote_epoch", 0) + 1
        if server is not None:
            server.set_remote(bool(checked))
        self.update_companion_ui()

    def _remote_valid(self, remote):
        if remote is None:
            return True
        server, epoch = remote
        return (not self.closing and server is self.companion
                and epoch == getattr(self, "_remote_epoch", 0)
                and server.allow_remote)

    def update_companion_ui(self):
        if not hasattr(self, "companion_toggle"):
            return
        server = getattr(self, "companion", None)
        secure = bool(server and server.secure)
        for control in (self.companion_remote, self.phone_toggle, *self.phone_actions):
            control.setEnabled(secure)
        previous = self.companion_remote.blockSignals(True)
        self.companion_remote.setChecked(bool(secure and server.allow_remote))
        self.companion_remote.blockSignals(previous)
        if server is None:
            self.companion_toggle.setChecked(False)
            self.companion_toggle.setText("开启双机位")
            self.companion_url.clear()
            self.companion_status.setText("双机位未开启。开启后仅在本机启动局域网页面，不连接外网。")
            return
        self.companion_toggle.setChecked(True)
        self.companion_toggle.setText("停止双机位")
        if self.companion_url.text() != server.url:
            self.companion_url.setText(server.url)
        local_only = companion_api.is_loopback(server.host)
        connected = "已连接手机" if server.connected else "等待手机打开配对地址"
        sent, ack = getattr(server,"command_no",0), getattr(server,"command_ack",0)
        pending = getattr(server,"commands",[])
        blocked = getattr(server,"command_blocked",None)
        if blocked:
            receipt = " · 手机未执行：" + str(blocked.get("reason") or "未知原因")
        elif pending:
            receipt = f" · 手机控制待回执 {ack}/{sent}"
        elif sent and ack>=sent:
            receipt = " · 手机控制已回执"
        else:
            receipt = ""
        access = "HTTPS · 手机控制已启用" if server.allow_remote else (
            "HTTPS · 手机只读" if secure else "HTTP 未加密 · 手机只读")
        self.companion_status.setText(
            access + (" · 仅本机可访问 · " if local_only else " · 局域网 · ") + connected
            + receipt + " · 停止或退出后立即失效")

    def pump_companion(self):
        server = getattr(self, "companion", None)
        if server is None:
            return
        if not getattr(server, "allow_remote", False):
            # 清掉关闭远程操作前可能已入队但尚未执行的请求。
            server.pull_events(64)
            return
        remote = (server, getattr(self, "_remote_epoch", 0))
        for event in server.pull_events(8):
            if not self._remote_valid(remote):
                return
            kind = event[0] if event else ""
            if kind=="navigate" and self.session and not self.paused and not self.mock:
                action=event[1]
                if action in ("prev","next"):
                    idx=self.questions.currentRow()+(1 if action=="next" else -1)
                    if 0<=idx<self.questions.count():
                        self.questions.setCurrentRow(idx)
                elif action=="hold":
                    self.hold.click()
                elif action=="local" and not self.generating and self.current() and not self.current()["short"]:
                    self.generate("short",automatic=True,local_request=True)
                self.publish_companion()
            elif kind == "capture":
                self.capture_and_solve(False, remote=remote)
            elif kind == "upload" and len(event) >= 2:
                self.solve_image_bytes(event[1], "手机上传图片 · 自动解题", remote=remote)
            elif kind == "ask" and len(event) >= 2:
                self.solve_text(event[1], "手机输入 · 远程解题")

    def refresh_companion_badge(self):
        server = getattr(self, "companion", None)
        if server is None:
            return
        receiver=getattr(self,"phone_input",None)
        if receiver:
            self.record_badge.setText("●  手机收音中" if receiver.active else "手机已授权")
        connected = bool(server.connected)
        if connected != getattr(self, "_companion_was_connected", False):
            self._companion_was_connected = connected
            self.update_companion_ui()
        blocked = getattr(server,"command_blocked",None) or {}
        receipt = (
            getattr(server,"command_no",0),
            getattr(server,"command_ack",0),
            tuple(tuple(item) for item in getattr(server,"commands",[])),
            blocked.get("number"), blocked.get("reason"),
        )
        if receipt != getattr(self,"_companion_receipt",None):
            self._companion_receipt = receipt
            self.update_companion_ui()

    def cleanup_stealth(self):
        try:
            self._release_stealth_windows()
            handle = int(self.winId())
            stealth_api.set_capture_protection(handle, False)
            stealth_api.set_taskbar_hidden(handle, False)
        except Exception:
            pass
        try:
            self.stop_companion()
        except Exception:
            pass
        try:
            self.stop_speaking(quiet=True)
        except Exception:
            pass
        hotkeys = getattr(self, "hotkeys", None)
        if hotkeys is not None:
            try:
                hotkeys.unregister()
                QApplication.instance().removeNativeEventFilter(hotkeys)
            except Exception:
                pass
            self.hotkeys = None
        hotkey_window = getattr(self, "_hotkey_window", None)
        if hotkey_window is not None:
            try:
                hotkey_window.deleteLater()
            except Exception:
                pass
            self._hotkey_window = None
        tray = getattr(self, "tray", None)
        if tray is not None:
            try:
                tray.hide()
            except Exception:
                pass
