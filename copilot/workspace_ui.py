"""编程笔试单独建档。图像在本机转成可编辑题面，只有显式提交才开始推理。"""
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QScrollArea, QSplitter

from . import ocr
from .config import API_FIRST, CODE_LANGUAGES, CODING_SCENE, LOCAL_ONLY
from .pages import text_box
from .stealth_ui import RegionDialog, image_png
from .storage import Interview
from .widgets import button, card, column, combo, label, page, row


CODE_PAGE = 9  # 保持既有历史、设置等页码不变


class CodingWorkspace:
    def in_coding_session(self):
        return bool(self.session and self.session.scene == CODING_SCENE and not self.mock)

    def on_code_page(self):
        return self.stack.currentIndex() == CODE_PAGE

    def capture_and_solve(self, select_region=False, *, remote=None):
        # 旧版托盘和全局快捷键可能在笔试页仍已注册，不可绕过核对题面。
        if self.on_code_page() or self.in_coding_session():
            if remote is None:
                self.capture_code_problem()
            return
        return super().capture_and_solve(select_region, remote=remote)

    def solve_text(self, text, origin="手动题目"):
        if self.on_code_page() or self.in_coding_session():
            return self.notice("请到编程笔试中核对题面，点击「生成解法」。")
        return super().solve_text(text, origin)

    def toggle_phone(self):
        if self.in_coding_session() or self.on_code_page():
            return self.notice("编程笔试不使用语音输入。")
        return super().toggle_phone()

    def toggle_companion(self):
        if self.in_coding_session() or self.on_code_page():
            return self.notice("请结束笔试后再使用面试伴读。")
        return super().toggle_companion()

    def coding_page(self):
        w, layout = page("编程笔试", "仅用于获准的练习。可直接输入题目，或在本机识别截图后核对。"
                         "笔试不使用简历、知识库或面试对话。")
        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(14)
        left, body = card(16)
        self.code_clear = button("新题", self.clear_code_problem, "link")
        self.code_preview = button("对照原图", self.compare_code_image, "link")
        self.drop_code_image()
        body.addLayout(row(label("题面", "section"), None, self.code_preview, self.code_clear))
        self.code_capture = button("框选截图", self.capture_code_problem, "", "camera")
        self.code_clipboard = button("粘贴截图", self.paste_code_image)
        self.code_file = button("导入图片", self.open_code_image)
        body.addLayout(row(self.code_capture, self.code_clipboard, self.code_file, spacing=6))
        self.code_ocr_status = label("图片仅用于本机识别，不上传原图。", "muted", True)
        body.addWidget(self.code_ocr_status)
        self.code_problem = text_box("粘贴一道题，包括输入、输出、数据范围和样例。\n\n"
                                     "截图识别后，请核对比较符号、下标和换行。")
        self.code_problem.setAccessibleName("可编辑的编程题面")
        self.code_problem.setMinimumHeight(150)
        self.code_problem.setTabChangesFocus(True)
        self.code_problem.textChanged.connect(self.sync_code_panel)
        body.addWidget(self.code_problem, 1)
        self.code_choice = combo(CODE_LANGUAGES, self.conf["code_language"])
        self.code_choice.activated.connect(self.save_code_language)
        self.code_submit = button("生成解法", self.solve_code, "primary", "play")
        body.addLayout(row(label("语言", "subtitle"), self.code_choice, None, self.code_submit))
        self.code_route = label("", "muted", True)
        body.addWidget(self.code_route)
        split.addWidget(left)
        right, body = card(16)
        self.code_stop = button("停止", self.stop_code, "danger")
        self.code_detail = button("详细解法", lambda: self.layer("detail"))
        self.code_short = button("解法", lambda: self.layer("short"))
        for b in (self.code_short, self.code_detail):
            b.setCheckable(True)
        body.addLayout(row(label("参考解法", "section"), None, self.code_short, self.code_detail))
        self.code_result = text_box("这里会显示解题思路、代码、时间与空间复杂度、边界情况和测试样例。", read=True)
        self.code_result.setAccessibleName("编程题参考解法")
        self.code_result.setObjectName("codeResult")
        body.addWidget(self.code_result, 1)
        self.code_status = label("", "muted", True)
        body.addWidget(self.code_status)
        self.code_end = button("结束练习", self.end_session)
        body.addLayout(row(self.code_stop, None, self.code_end))
        split.addWidget(right)
        split.setSizes([410, 560])
        layout.addWidget(split, 1)
        self.code_reading = False
        return w

    def save_code_language(self, *_):
        value = self.code_choice.currentText()
        self.code_language.setCurrentText(value)
        self.pref("code_language", value)

    def enter_code_page(self):
        self.code_choice.setCurrentText(self.conf["code_language"])
        if self.conf["mode"] == API_FIRST:
            note = "API 优先。生成解法或详解时会向所配置的服务发送题面和语言要求。"
        elif self.conf["mode"] == LOCAL_ONLY:
            note = "本地模式。题面在本机处理。"
        else:
            note = "外发前会显示预览，可选择本地处理。"
        self.code_route.setText(note + "  提交 " + self.conf["ask"])
        self.sync_code_panel()
        self.code_problem.setFocus()

    def switch_workspace(self, index):
        if self.on_code_page() and index != CODE_PAGE:
            self.cancel_code_ocr()
            self.drop_code_image()
        if index == CODE_PAGE and not self.on_code_page():
            # 无活动会话时，也可能有旧版图片识别或历史复盘尚未完成。
            self.ocr_epoch = getattr(self, "ocr_epoch", 0) + 1
            if self.review_id:
                self.abort()
            if self.companion:
                self.stop_companion()
        if self.session and ((index == CODE_PAGE and not self.in_coding_session()) or
                             (index in (1, 2) and self.in_coding_session())):
            self._finish_session()
            self.notice("上一场已保存。音源已关闭，未完成的生成已停止。")

    def sync_code_panel(self):
        active = self.in_coding_session()
        busy = active and self.generating
        text = self.code_problem.toPlainText().strip()
        selected = self.current() if active else {}
        same = bool(text and text == selected.get("q"))
        self.code_problem.setReadOnly(busy)
        self.code_submit.setEnabled(bool(text) and not busy and not self.code_reading)
        self.code_submit.setText("重新生成" if same and selected.get("short") else "生成解法")
        self.code_stop.setEnabled(busy or self.code_reading)
        self.code_end.setEnabled(active)
        for control in (self.code_choice, self.code_clear, self.code_capture, self.code_file, self.code_clipboard):
            control.setEnabled(not busy)
        for key, control in (("short", self.code_short), ("detail", self.code_detail)):
            control.setEnabled(same and not busy and not self.code_reading)
            control.setChecked(same and self.layer_name == key)
        answer = ""
        if same:
            answer = selected.get(self.layer_name, "")
            if self.preview and self.preview[0] is selected and self.preview[1] == self.layer_name:
                answer = self.preview[2]
        if self.code_result.toPlainText() != answer:
            scroll = self.code_result.verticalScrollBar()
            pos = scroll.value()
            self.code_result.setPlainText(answer)
            scroll.setValue(pos)
        status = self.action_status.text() if same else "生成内容请用样例验证，软件不会执行代码。"
        if busy and status == "正在检索本地资料…":
            status = "正在准备解法…"
        self.code_status.setText(status)

    def solve_code(self):
        if not self.on_code_page() or self.generating or self.code_reading:
            return
        question = self.code_problem.toPlainText().strip()
        if not question:
            return self.notice("请先输入或识别题面。")
        if not self.session:
            self.begin(Interview(scene=CODING_SCENE, record_name="编程笔试"))
        if not self.in_coding_session():
            return
        if question == self.current().get("q"):
            self.layer("short", False)
            self.generate("short", force=True)
        else:
            self.ask(question, auto=False, origin="编程笔试 · 已核对题面")
        self.sync_code_panel()

    def clear_code_problem(self):
        self.cancel_code_ocr()
        self.drop_code_image()
        self.code_problem.clear()
        self.code_ocr_status.setText("可以输入新题，已提交的题目保存在本机。")
        self.code_problem.setFocus()

    def drop_code_image(self):
        self.code_original = None
        self.code_preview.hide()

    def compare_code_image(self):
        if self.code_original is None or self.generating or self.code_reading:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("对照原图核对题面")
        area = self.screen().availableGeometry()
        dialog.resize(min(1050, int(area.width()*.9)), min(800, int(area.height()*.9)))
        body = column(dialog, 16)
        body.addWidget(label("检查样例数字间的空格、负号、上下标和换行。下方可直接修改题面。", "subtitle", True))
        view = QScrollArea()
        source = label()
        source.setPixmap(QPixmap.fromImage(self.code_original))
        source.adjustSize()
        view.setWidget(source)
        body.addWidget(view, 3)
        edit = text_box("")
        edit.setPlainText(self.code_problem.toPlainText())
        body.addWidget(edit, 2)
        body.addLayout(row(label("仅修改题面，不会自动提交。", "muted"), None,
                           button("取消", dialog.reject), button("应用修改", dialog.accept, "primary")))
        try:
            if dialog.exec() == QDialog.Accepted and self.on_code_page():
                self.code_problem.selectAll()
                self.code_problem.insertPlainText(edit.toPlainText())
                self.code_ocr_status.setText("已更新题面。点击生成解法后才会提交。")
        finally:
            dialog.deleteLater()

    def cancel_code_ocr(self):
        self.ocr_epoch = getattr(self, "ocr_epoch", 0) + 1
        if self.code_reading:
            self.code_reading = False
            self.code_ocr_status.setText("已取消本次识别，原题面保留。")
            self.sync_code_panel()

    def stop_code(self):
        self.cancel_code_ocr()
        if self.in_coding_session() and self.generating:
            self.abort()
        self.sync_code_panel()

    def capture_code_problem(self):
        if not self.on_code_page() or self.generating:
            return
        screen = self.screen()
        shot = screen.grabWindow(0) if screen else None
        if not shot or shot.isNull():
            return self.notice("截图不可用，可选择图片或直接粘贴题面。")
        dialog = RegionDialog(self, shot)
        try:
            if dialog.exec() != QDialog.Accepted:
                return
            cropped = dialog.result_pixmap()
            if not cropped or cropped.isNull():
                return self.notice("请选中有效的题目区域。")
            self.read_code_image(cropped.toImage())
        finally:
            dialog.deleteLater()

    def paste_code_image(self):
        self.read_code_image(QApplication.clipboard().image())

    def open_code_image(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择题目图片", "",
                                               "图片 (*.png *.jpg *.jpeg *.webp *.bmp)",
                                               options=QFileDialog.Option.DontUseNativeDialog)
        if path:
            def read_image():
                from pathlib import Path
                with Path(path).open("rb") as f:
                    return f.read()
            self.read_code_ocr(read_image)

    def read_code_image(self, image):
        if image is None or image.isNull():
            return self.notice("未找到图片，请粘贴截图或导入图片文件。")
        self.read_code_ocr(lambda: image_png(image))

    def read_code_ocr(self, load_bytes):
        if not self.on_code_page() or self.generating:
            return
        self.cancel_code_ocr()
        epoch = self.ocr_epoch
        session = self.session
        revision = self.code_problem.document().revision()
        self.code_reading = True
        self.code_ocr_status.setText("正在本机识别，暂不发送题面…")
        self.sync_code_panel()

        def read():
            data = load_bytes()
            text = ocr.extract_text(data)
            return text, QImage.fromData(data)

        def done(result):
            if (self.closing or self.ocr_epoch != epoch or self.session is not session
                    or not self.on_code_page()):
                return
            text, image = result
            self.code_reading = False
            self.drop_code_image()
            if not image.isNull():
                self.code_original = image
                self.code_preview.show()
            if self.code_problem.document().revision() != revision:
                note = "题面已被编辑，保留手动输入。可重新识别。"
            elif not text.strip():
                note = "未识别到清晰题面，可放大后重试或直接输入。"
            else:
                self.code_problem.selectAll()
                self.code_problem.insertPlainText(text.strip())
                self.code_problem.verticalScrollBar().setValue(0)
                note = "请对照原图核对样例空格、负号和上下标。可按 Ctrl+Z 撤销替换。"
            self.code_ocr_status.setText(note)
            self.sync_code_panel()

        self.background(read, done, lambda _: done(("", QImage())))
