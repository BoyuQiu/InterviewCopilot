"""共用资料编辑器。原始文件只读，确认前不生成检索索引。"""

from pathlib import Path
import sqlite3
from PySide6.QtCore import Qt, QThreadPool, Signal, Slot
from PySide6.QtWidgets import (
    QWidget, QDialog, QSplitter, QListWidget, QListWidgetItem, QLineEdit,
    QFileDialog, QPlainTextEdit, QCheckBox, QMessageBox, QComboBox,
)

from .documents import FILTER, read_document, sections
from .library import Library, KINDS
from .widgets import button, card, column, combo, label, row


class LibraryPage(QWidget):
    finished = Signal(object, str)
    changed = Signal()

    def __init__(self, library: Library, resume: bool):
        super().__init__()
        self.library, self.resume = library, resume
        self.doc_id = None
        self._dirty = self._busy = self._loading = False
        self._done = None
        self.finished.connect(self._complete)
        title = "简历管理" if resume else "个人知识库"
        description = ("确认后即可使用。面试只会检索当前启用的简历。" if resume else
                       "按岗位整理资料，留空则所有岗位可用。仅检索已确认的正文。")
        page = column(self, 28, 15)
        actions = row(label(title, "title"), None)
        if not resume:
            actions.addWidget(button("检索测试", self.lookup, glyph="magnifying-glass"))
        actions.addWidget(button("新建", self.create, glyph="plus"))
        actions.addWidget(button("导入文件", self.choose_file, "primary", "upload-simple"))
        page.addLayout(actions)
        page.addWidget(label(description, "subtitle", True))

        split = QSplitter(Qt.Horizontal)
        split.setHandleWidth(14)
        split.setChildrenCollapsible(False)
        page.addWidget(split, 1)
        left, left_layout = card(14)
        split.addWidget(left)
        self.total = label("", "section")
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("搜索名称" if resume else "搜索名称或类别")
        self.filter.textChanged.connect(self._filter)
        self.role_filter = combo(["全部岗位"])
        self.role_filter.setAccessibleName("按资料所属岗位筛选")
        self.role_filter.currentIndexChanged.connect(self._filter)
        self.items = QListWidget()
        self.items.setObjectName("reading")
        self.items.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.items.currentItemChanged.connect(self._select)
        left_layout.addWidget(self.total)
        left_layout.addWidget(self.filter)
        left_layout.addWidget(self.role_filter)
        self.role_filter.setVisible(not resume)
        left_layout.addWidget(self.items, 1)

        right, form = card()
        split.addWidget(right)
        split.setSizes([240, 620])
        split.setStretchFactor(1, 1)
        self.state = label("", "tag")
        self.remove = button("删除", self.delete, "danger")
        if resume:
            self.action = button("启用简历", self.activate)
        else:
            self.action = button("重建索引", self.reindex)
        form.addLayout(row(self.state, None, self.action, self.remove))
        self.name = QLineEdit()
        self.name.setAccessibleName("简历名称" if resume else "资料名称")
        self.name.setMaxLength(100)
        self.name.setPlaceholderText("简历名称，如 嵌入式开发版" if resume else "资料名称")
        self.name.textEdited.connect(self._modified)
        form.addWidget(self.name)
        self.kind = combo(KINDS)
        self.kind.setAccessibleName("资料类别")
        self.kind.currentTextChanged.connect(self._modified)
        from .widgets import DropDown
        self.role = DropDown()
        self.role.setAccessibleName("岗位，留空时所有岗位均可使用")
        self.role.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.role.setMinimumContentsLength(8)
        self.role.setEditable(True)
        self.role.setInsertPolicy(QComboBox.NoInsert)
        self.role.lineEdit().setMaxLength(120)
        self.role.lineEdit().setPlaceholderText("输入岗位，留空为通用")
        self.role.currentTextChanged.connect(self._modified)
        self.personal = QCheckBox("这是我的真实经历")
        self.personal.toggled.connect(self._modified)
        if not resume:
            form.addLayout(row(self.kind, self.role))
            form.addWidget(self.personal)
        self.body = QPlainTextEdit()
        self.body.setAccessibleName("简历正文" if resume else "资料正文")
        self.body.setPlaceholderText(
            "可直接粘贴简历，也可导入 PDF、DOCX、TXT、Markdown。\n按「教育经历」「项目经历」等标题分段后，可预览识别结果。"
            if resume else
            "粘贴资料或导入 PDF、DOCX、TXT、Markdown。\n自定义问答可分行填写问题与答案。"
        )
        self.body.textChanged.connect(self._modified)
        form.addWidget(self.body, 1)
        self.status = label("", "muted", True)
        form.addWidget(self.status)
        self.draft = button("存为草稿", lambda: self.save(False))
        self.confirm = button("确认并保存", lambda: self.save(True), "primary", "check")
        footer = row(None, self.draft, self.confirm)
        if resume:
            footer.insertWidget(0, button("分段预览", self.preview, "link"))
        form.addLayout(footer)
        self.refresh()

    def _run(self, task, done, note):
        if self._busy:
            return
        self._done, self._busy = done, True
        self.status.setText(note)
        self.setEnabled(False)

        def execute():
            try:
                result = task()
            except (ValueError, OSError, sqlite3.Error) as exc:
                self.finished.emit(None, str(exc))
            except Exception:
                self.finished.emit(None, "读取或索引失败，请检查文件格式和可用磁盘空间。")
            else:
                self.finished.emit(result, "")

        QThreadPool.globalInstance().start(execute)

    @Slot(object, str)
    def _complete(self, result, error):
        done, self._done = self._done, None
        self._busy = False
        self.setEnabled(True)
        if error:
            self.status.setText("操作未完成，原有资料保持不变。")
            QMessageBox.warning(self, "资料处理失败", error)
            return
        done(result)

    def refresh(self):
        if self._busy or self._dirty:
            return
        records = self.library.list_documents(self.resume)
        self.total.setText(f"{len(records)} 份简历" if self.resume else f"{len(records)} 份资料")
        self._loading = True
        roles = sorted({d["job"] for d in records if d["job"]})
        previous_role = self.role_filter.currentData()
        self.role_filter.clear()
        self.role_filter.addItem("全部岗位", None)
        self.role_filter.addItem("仅通用", "")
        for title in roles:
            self.role_filter.addItem(title, title)
        self.role_filter.setCurrentIndex(max(0, self.role_filter.findData(previous_role)))
        self.role.clear()
        self.role.addItems(["", *roles])
        self.items.clear()
        selected = 0
        for pos, doc in enumerate(records):
            info = "当前使用" if doc["active"] else ("已确认" if doc["confirmed"] else "草稿")
            extra = (doc["updated"][:10] if self.resume else doc["kind"] + " · " + (doc["job"] or "通用"))
            item = QListWidgetItem(f"{doc['name']}\n{info} · {extra}")
            item.setData(Qt.UserRole, doc)
            item.setToolTip(f"{doc['name']}\n{extra}　{doc['count']} 个片段")
            self.items.addItem(item)
            if doc["id"] == self.doc_id:
                selected = pos
        self.items.setCurrentRow(selected)
        self._loading = False
        self._filter(update=False)
        self._open(self.items.currentItem())

    def _filter(self, *_, update=True):
        if self._loading:
            return
        needle = self.filter.text().strip().casefold()
        role = self.role_filter.currentData()
        self._loading = True
        first = None
        for n in range(self.items.count()):
            item = self.items.item(n)
            doc = item.data(Qt.UserRole)
            item.setHidden(needle not in item.text().casefold() or (role is not None and doc["job"] != role))
            if not item.isHidden() and first is None:
                first = item
        current = self.items.currentItem()
        if not self._dirty and (not current or current.isHidden()):
            self.items.setCurrentItem(first)
            if update:
                self._open(first)
        self._loading = False

    def _discard(self):
        return not self._dirty or QMessageBox.question(
            self, "尚未保存", "放弃当前编辑内容？", QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        ) == QMessageBox.Yes

    def _select(self, current, previous):
        if self._loading:
            return
        if not self._discard():
            self._loading = True
            self.items.setCurrentItem(previous)
            self._loading = False
            return
        self._open(current)

    def _open(self, item=None, *, title="", content=""):
        self._loading = True
        doc = item.data(Qt.UserRole) if item else {}
        self.doc_id = doc.get("id")
        self._active = bool(doc.get("active"))
        if self.doc_id:
            content = self.library.get(self.doc_id)["body"]
            title = doc["name"]
        else:
            self.items.setCurrentRow(-1)
        self.name.setText(title)
        self.body.setPlainText(content)
        self.kind.setCurrentText(doc.get("kind", KINDS[0]))
        self.role.setCurrentText(doc.get("job", self.role_filter.currentData() or ""))
        self.personal.setChecked(bool(doc.get("personal")))
        self._update_personal()
        self.remove.setEnabled(bool(doc))
        self.action.setEnabled(bool(doc.get("confirmed")))
        if self.resume:
            self.action.setText("停用简历" if self._active else "启用简历")
        state = "当前使用" if self._active else ("已确认" if doc.get("confirmed") else "草稿")
        self.state.setText(state if doc else ("新简历" if self.resume else "新资料"))
        self._dirty = False
        self._loading = False
        self.draft.setEnabled(bool(doc.get("confirmed")))
        self.confirm.setEnabled(bool(doc and not doc.get("confirmed")))
        if content and not doc:
            self._modified()
        elif doc:
            self.status.setText(f"{len(content)} 字   ·   {doc['count']} 个索引片段   ·   {doc['updated'][:16]}")
        else:
            self.status.setText("仅保存提取的文字。草稿不会用于生成回答。")

    def _update_personal(self):
        enabled = self.kind.currentText() not in ("岗位描述", "公司介绍", "常见面试题")
        self.personal.setEnabled(enabled)
        if not enabled and self.personal.isChecked():
            self.personal.setChecked(False)

    def _modified(self, *_):
        if self._loading:
            return
        self._update_personal()
        self._dirty = True
        self.action.setEnabled(False)
        self.remove.setEnabled(False)
        self.draft.setEnabled(True)
        self.confirm.setEnabled(True)
        self.state.setText("未保存")
        self.status.setText("核对正文后确认保存。改存草稿会从检索中移除该资料。")

    def create(self):
        if self._discard():
            self._open()
            self.name.setFocus()

    def choose_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "导入本地文件", "", FILTER,
                                              options=QFileDialog.Option.DontUseNativeDialog)
        if path and self._discard():
            self._run(lambda: read_document(path),
                      lambda text: self._open(title=Path(path).stem, content=text),
                      "正在提取文字…")

    def _saved(self, doc_id):
        self.doc_id = doc_id
        self._dirty = False
        self._loading = True
        self.filter.clear()
        self.role_filter.setCurrentIndex(0)
        self._loading = False
        self.refresh()
        self.changed.emit()

    def save(self, confirmed):
        data = dict(name=self.name.text(), body=self.body.toPlainText(), doc_id=self.doc_id,
                    kind="简历" if self.resume else self.kind.currentText(), job=self.role.currentText(),
                    personal=self.personal.isChecked(), confirmed=confirmed)
        self._run(lambda: self.library.save(**data), self._saved,
                  "正在保存并更新本地索引…" if confirmed else "正在保存草稿…")

    def activate(self):
        doc_id = None if self._active else self.doc_id
        self._run(lambda: self.library.activate(doc_id), lambda _: self._saved(self.doc_id), "正在切换…")

    def delete(self):
        if QMessageBox.question(self, "删除资料", "删除选中的文字和索引？原文件将保留。",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            doc_id = self.doc_id
            self._run(lambda: self.library.delete(doc_id), lambda _: self._saved(None), "正在删除…")

    def reindex(self):
        doc_id = self.doc_id
        self._run(lambda: self.library.reindex(doc_id), lambda count: self.status.setText(
            f"索引已更新，共 {count} 个片段。"), "正在重建当前资料索引…")

    def preview(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("简历分段预览")
        dialog.resize(640, 490)
        layout = column(dialog, 18)
        layout.addWidget(label("按原文标题归类，未识别的行保留在上一段。可返回调整标题。", "subtitle", True))
        body = QPlainTextEdit()
        body.setReadOnly(True)
        parts = sections(self.body.toPlainText())
        body.setPlainText("\n\n".join(f"【{key}】\n{block}" for key, block in parts) or "请先填写正文。")
        layout.addWidget(body)
        layout.addLayout(row(None, button("返回编辑", dialog.accept)))
        dialog.exec()

    def lookup(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("检索测试")
        dialog.resize(670, 490)
        layout = column(dialog, 18)
        layout.addWidget(label("查找当前简历、通用资料及所选岗位的已确认内容。", "subtitle", True))
        question = QLineEdit()
        question.setPlaceholderText("输入面试问题或关键词")
        role = combo(["仅通用"] + [self.role_filter.itemText(i) for i in range(2, self.role_filter.count())])
        role.setCurrentText(self.role_filter.currentData() or self.role.currentText() or "仅通用")
        output = QPlainTextEdit()
        output.setReadOnly(True)

        def search():
            hits = self.library.search(question.text(), role.currentText() if role.currentIndex() else "")
            output.setPlainText("\n\n".join(
                f"【{hit.source}】\n{hit.text}" for hit in hits) or "未找到相关资料。")

        question.returnPressed.connect(search)
        layout.addLayout(row(question, role, button("检索", search, "primary")))
        layout.addWidget(output, 1)
        layout.addLayout(row(None, button("关闭", dialog.accept)))
        dialog.exec()
