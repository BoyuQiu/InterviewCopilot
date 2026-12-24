"""实时面试与模拟面试共用工作区。"""
from collections import deque
import re
import threading
import time
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QWidget,QFrame,QSplitter,QListWidget,QListWidgetItem,QProgressBar,
    QMessageBox,QApplication,QDialog,QFileDialog,QSizePolicy,QHBoxLayout,QAbstractItemView)
from .widgets import label, row, button, combo, column, card, edit_text
from .pages import text_box
from .config import STYLES, SCENES, CODING_SCENE, API_FIRST
from .workspace_ui import CODE_PAGE
from .storage import Interview, elapsed
from .engine import Detector
from .live_quality import dialect_review
from .spoken_case import resolves_prediction
from . import audio, wav_import, web_search


def _voice_rows(session, prefix, question):
    """逆序消费确实被并入新题的紧邻片段，同一句多次重复时也只认一次。"""
    rows = [len(session.transcript)-1]
    clean = lambda s: re.sub(r"([你您我])\1+", r"\1", re.sub(r"\W", "", s))
    left = clean(prefix)
    if not left or not clean(question).lstrip("嗯啊呃").startswith(left.lstrip("嗯啊呃")):
        return rows
    linked = {r for t in session.turns[-2:] for r in t.get("transcript_rows", [])}
    for i in range(rows[0]-1, max(-1, rows[0]-18), -1):
        old = session.transcript[i]
        part = clean(old["text"])
        if not part.strip("嗯啊呃哦"):
            continue
        if old["who"] != "system" or i in linked or not left.endswith(part):
            break
        rows.insert(0, i)
        left = left[:-len(part)]
        if not left:
            break
    return rows


class Live:
    def live_page(self):
        w=QWidget()
        l=column(w,16,10)
        self.session_title=label("","section")
        self.session_title.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.style_live=combo(STYLES,self.conf["style"])
        self.style_live.currentTextChanged.connect(self.style_changed)
        self.scene_live=combo(SCENES,self.conf.get("scene",SCENES[0]))
        self.scene_live.setToolTip("选择 Coding Copilot 将结束并保存面试、关闭音源，另开编程笔试。")
        self.scene_live.setMinimumWidth(132)
        self.scene_live.currentTextChanged.connect(self.scene_changed)
        self.compact=button("紧凑",self.toggle_compact)
        self.compact.setCheckable(True)
        self.switch_live=button("保存并切到实时辅助",self.switch_mock_to_live,"primary")
        self.switch_live.setToolTip("保存并结束模拟面试，关闭音源。沿用公司、岗位和简历新开一场实时辅助。")
        self.switch_live.hide()
        l.addLayout(row(self.session_title,self.switch_live,self.scene_live,self.style_live,self.compact))
        self.split=QSplitter()
        self.split.setHandleWidth(9)
        self.split.setChildrenCollapsible(False)
        left,b=card(13)
        self.hold=button("固定答案")
        self.hold.setCheckable(True)
        self.hold.setToolTip("固定期间保留新问题，取消固定后继续排队回答。")
        self.hold.toggled.connect(self.hold_changed)
        b.addLayout(row(label("问题列表","section"),None,self.hold))
        self.voice_mode=combo(["按需回答","自动 · 本地","自动 · API"])
        self.voice_mode.activated.connect(self.choose_voice_mode)
        self.voice_mode.setToolTip(
            "仅本场生效。自动 · API 会发送语音问题、相关上下文和命中资料。"
            "自动 · 本地可根据本场已说内容整理口述草稿，或显示标明为示例的练习说法。"
            "题意不清或缺少必要依据时会显示“需核对”。")
        b.addWidget(self.voice_mode)
        self.pending_btn=button("回答待答题",self.answer_pending,"primary")
        b.addWidget(self.pending_btn)
        self.questions=QListWidget()
        self.questions.setWordWrap(True)
        self.questions.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.questions.setObjectName("reading")
        self.questions.currentRowChanged.connect(self.render_turn)
        b.addWidget(self.questions)
        self.split.addWidget(left)
        middle,b=card(15)
        self.edit_q=button("修正问题",self.rewrite,"link")
        self.search_button=button("联网回答",self.search_answer,"link")
        self.search_button.setToolTip("使用输入框中的新题或当前问题，预览检索词后查找公开资料并生成简答")
        b.addLayout(row(label("当前问题","subtitle"),None,self.search_button,self.edit_q))
        self.head=text_box("手动输入问题，或经允许后开启系统声音。",76,True)
        self.head.setObjectName("reading")
        b.addWidget(self.head)
        self.switches={}
        controls=QHBoxLayout()
        for k,v in (("short","核心与简答"),("detail","完整回答"),("more","延伸追问")):
            bt=button(v,lambda key=k:self.layer(key))
            bt.setCheckable(True)
            self.switches[k]=bt
            controls.addWidget(bt)
        b.addLayout(controls)
        self.hint=label("","tag",True)
        b.addWidget(self.hint)
        self.reply=text_box("参考回答会在这里逐字显示。",read=True)
        self.reply.setObjectName("reading")
        b.addWidget(self.reply,1)
        self.action_status=label("","muted",True)
        b.addWidget(self.action_status)
        self.again=button("重新生成",self.regenerate)
        self.addition=button("补充",lambda:self.generate("supplement"))
        self.cancel_button=button("停止",self.abort,"danger")
        b.addLayout(row(self.again,self.addition,button("依据",self.sources,"link"),None,self.cancel_button,spacing=5))
        self.split.addWidget(middle)
        right,b=card(13)
        self.wav_button = button("导入 WAV", self.import_wav, "link")
        self.wav_button.setToolTip("导入已授权的面试官问题。"+wav_import.FORMAT_HINT)
        b.addLayout(row(label("实时转写","section"), None, self.wav_button))
        self.capture_state=label("音源已关闭","muted",True)
        b.addWidget(self.capture_state)
        self.volume={}
        for k,t in (("mic","我"),("system","对方")):
            v=QProgressBar()
            v.setRange(0,100)
            v.setTextVisible(False)
            v.setFixedHeight(6)
            self.volume[k]=v
            b.addLayout(row(label(t,"muted"),v))
        self.texts=QListWidget()
        self.texts.setObjectName("reading")
        self.texts.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.texts.setToolTip("面试官的问题被拆成几段时，按住 Ctrl 或 Shift 选择多段，再点击下方按钮合并并核对。")
        self.texts.setWordWrap(True)
        self.texts.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.texts.itemDoubleClicked.connect(self.edit_transcript)
        b.addWidget(self.texts)
        self.partial=label("","subtitle",True)
        b.addWidget(self.partial)
        b.addWidget(label("双击修改。系统声音可能包含其他应用。","muted",True))
        self.use_transcript=button("将选中内容作为问题",self.from_text)
        self.texts.itemSelectionChanged.connect(self.update_transcript_action)
        b.addWidget(self.use_transcript)
        self.engine_hint=label("","muted",True)
        b.addWidget(self.engine_hint)
        self.split.addWidget(right)
        self.split.setSizes([220,530,250])
        l.addWidget(self.split,1)
        self.entry=text_box("",64)
        self.submit_button=button("提问",self.submit,"primary","paper-plane-right")
        self.as_answer=button("记为作答",self.note_answer)
        self.next_button=button("下一题",lambda:self.generate("mock"))
        l.addLayout(row(self.entry,self.as_answer,self.next_button,self.submit_button))
        self.clock=label("00:00:00","positive")
        self.pause_button=button("暂停",self.pause)
        self.quick_model=combo([])
        self.quick_model.setMinimumWidth(195)
        self.quick_model.setMaximumWidth(213)
        self.quick_model.currentIndexChanged.connect(self.quick_change)
        self.inputs={}
        for k,t in (("mic","麦克风"),("system","系统声音")):
            btn=button(t,lambda key=k:self.toggle_audio(key))
            btn.setCheckable(True)
            self.inputs[k]=btn
        l.addLayout(row(self.clock,self.pause_button,self.quick_model,None,*self.inputs.values(),
                        button("结束面试",self.end_session,"danger"),spacing=7))
        return w

    def toggle_compact(self):
        compact=self.compact.isChecked()
        for i in (0,2):
            self.split.widget(i).setVisible(not compact)
        self.rail.setVisible(not compact)
        self.compact.setText("展开" if compact else "紧凑")

    def voice_route(self):
        if self.in_coding_session():
            return 0
        override=getattr(self,"voice_override",None)
        if override is not None:
            return override
        if not self.conf["auto"]:
            return 0
        return 2 if self.conf["mode"]==API_FIRST and self.conf["api_auto_consent"] else 1

    def reset_voice_mode(self):
        self.cancel_wav_import()
        if getattr(self,"phone_input",None):
            self.stop_phone()
        self.voice_override=None
        if self.session and self.answer_queue:
            self.answer_queue[:]=[v for v in self.answer_queue if not v[1] or self.session.turns[v[0]].get("origin")!="语音识别 · 自动问答"]
            self.update_question_states()
        self.voice_mode.setCurrentIndex(self.voice_route())
        self.voice_mode.setEnabled(self.conf["detect_questions"])

    def choose_voice_mode(self,index):
        old=self.voice_route()
        if index==2:
            from . import api_provider
            if self.conf["mode"]!=API_FIRST or not api_provider.configured(self.conf):
                self.voice_mode.setCurrentIndex(old)
                return self.notice("请在模型管理中选择 API 优先并配置可用接口")
            if QMessageBox.question(self,"本场自动回答",
                    "请确认已获许可。本场后续系统语音问题、相关对话和命中资料将自动发送到已配置的 API。是否允许？",
                    QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:
                self.voice_mode.setCurrentIndex(old)
                return
        self.voice_override=index
        self.voice_mode.setCurrentIndex(index)
        if index!=old:
            self.cancel_wav_import()
            if getattr(self,"phone_input",None):
                self.stop_phone()
            self.answer_queue[:]=[v for v in self.answer_queue if not v[1] or self.session.turns[v[0]].get("origin")!="语音识别 · 自动问答"]
            self.update_question_states()

    def hold_changed(self,checked):
        self.hold.setText("取消固定" if checked else "固定答案")
        if checked and self.session and self.current():
            self.turn_timeline.append((audio.clock(), self.questions.currentRow()))
        self.publish_companion()
        if not checked and self.session and not self.mock:
            self.next_queued_answer()

    def update_question_states(self):
        if not self.session:
            return
        queued={v[0] for v in self.answer_queue}
        pending=0
        for i,t in enumerate(self.session.turns):
            item=self.questions.item(i)
            if item is None:
                continue
            if self.preview and self.preview[0] is t:
                state="回答中"
            elif i in queued:
                state="排队中"
            elif t.get("auto_skipped") and not t["short"]:
                state="需核对"
            elif t.get("model")=="资料不足":
                state="需资料"
            elif t["short"] and "练习示例" in t.get("provenance",{}).get("short",{}).get("model",""):
                state="练习示例"
            elif t["short"]:
                state="已回答"
            else:
                state="待回答"
                pending+=1
            text=t["at"]+"  "+state+"\n"+t["q"][:88]
            if item.text()!=text:
                item.setText(text)
        self.pending_btn.setText(f"回答待答题（{pending}）")
        self.pending_btn.setToolTip("优先回答选中题，否则回答最早的待答题。手动回答按当前模型设置发送。")
        self.pending_btn.setEnabled(bool(pending) and not self.generating)
        if self.in_coding_session():
            self.sync_code_panel()

    def answer_pending(self):
        if not self.session or self.paused or self.generating or self.mock:
            return
        idx=self.questions.currentRow()
        queued={v[0] for v in self.answer_queue}
        pending=[i for i,t in enumerate(self.session.turns) if not t["short"] and i not in queued]
        if not pending:
            return self.notice("暂无待回答问题")
        self.questions.setCurrentRow(idx if idx in pending else pending[0])
        self.generate("short")

    def refresh_session_title(self):
        s=self.session
        mode=f"模拟面试 · {s.mode}" if self.mock else s.mode
        title="" if self.conf["mask_titles"] or s.title==s.mode else s.title
        self.session_title.setText(f"{mode}    {title}")

    def begin(self,s,restored=False):
        """开始一场面试；restored=True 时接续上次退出前未结束的记录。"""
        if self.session:
            self.go(CODE_PAGE if self.in_coding_session() else 2 if self.mock else 1)
            return
        if self.review_id:
            self.abort()
        self.cancel_code_ocr()
        self.mic_turn=None
        self.turn_timeline=deque(maxlen=256)
        self.session=s
        self.mock=s.mode!="实时辅助"
        coding=self.in_coding_session()
        if coding:
            if not restored:
                s.company=s.job=s.jd=s.resume=s.hotwords=""
                s.record_name=s.record_name or "编程笔试"
            self.code_problem.setPlainText(s.turns[-1]["q"] if restored and s.turns else self.code_problem.toPlainText())
        else:
            if s.scene==CODING_SCENE:
                s.scene=SCENES[0]
            self.conf["interview_scene"]=s.scene
            s.hotwords=self.conf.get("hotwords","")
        self.answer_queue.clear()
        self.scene_live.blockSignals(True)
        self.scene_live.setCurrentText(getattr(s,"scene","") or SCENES[0])
        self.scene_live.blockSignals(False)
        self.conf["scene"]=self.scene_live.currentText()
        self.paused=False
        self.started=time.monotonic()
        self.duration=s.seconds if restored else 0
        self.detector=Detector(domain=getattr(s,"job","") if s else "", hotwords=getattr(s,"hotwords","") if s else "")
        self.reset_voice_mode()
        self.hold.setChecked(False)
        for control in (self.search_button,self.hold,self.voice_mode,self.pending_btn):
            control.setVisible(not self.mock)
        self.wav_button.setVisible(not self.mock and not coding)
        self.switch_live.setVisible(self.mock)
        self.refresh_session_title()
        self.questions.clear()
        self.texts.clear()
        self.entry.clear()
        self.action_status.clear()
        self.pause_button.setText("暂停")
        self.submit_button.setText("作答并追问" if self.mock else "提问 / 回答")
        self.next_button.setVisible(self.mock)
        self.as_answer.setVisible(not self.mock)
        self.entry.setPlaceholderText("输入你的回答，或开启麦克风作答后点「下一题」" if self.mock else
                                      "输入面试问题，或记录自己的回答   ·   "+self.conf["ask"]+" 提交")
        self.clock.setText(elapsed(self.duration))
        if restored:
            # 恢复历史问题与转写，不重新触发题目或回答的生成。
            self.questions.blockSignals(True)
            for t in s.turns:
                self.questions.addItem(t["at"]+"\n"+t["q"][:88])
            self.questions.blockSignals(False)
            for r in s.transcript:
                self.insert_text(r)
            if s.turns:
                self.questions.setCurrentRow(len(s.turns)-1)
        self.db.save(s)
        self.go(CODE_PAGE if coding else 2 if self.mock else 1)
        self.render_turn()
        self.update_question_states()
        self.publish_companion()
        if self.mock:
            self.notice("模拟面试由 AI 提问。要识别对方的问题，请点击「保存并切到实时辅助」。")
            if not restored:
                self.generate("mock")
        elif not coding:
            self.entry.setFocus()

    def pause(self):
        if not self.session:
            return
        self.stop_speaking(quiet=True)
        if not self.paused:
            self.stop_phone()
            self.duration+=time.monotonic()-self.started
            self.pause_button.setText("继续")
            self.paused=True
            self.abort()
        else:
            self.started=time.monotonic()
            self.pause_button.setText("暂停")
            self.paused=False
        self.capture()
        self.publish_companion()

    def _finish_session(self):
        s=self.session
        coding=self.in_coding_session()
        if coding:
            self.cancel_code_ocr()
        self.ocr_epoch=getattr(self,"ocr_epoch",0)+1
        self.stop_companion()
        self.abort()
        self.shutdown_audio()
        if self.compact.isChecked():
            self.compact.click()
        s.ended=True
        s.seconds=int(self.duration+(0 if self.paused else time.monotonic()-self.started))
        self.db.save(s)
        self.session=None
        if coding:
            self.conf["scene"]=self.conf["interview_scene"]
            self.code_problem.clear()
            self.code_ocr_status.setText("图片仅用于本机识别，不上传原图。")
            self.sync_code_panel()
        self.paused=False
        self.stop_speaking(quiet=True)
        self.publish_companion()
        self.find.clear()
        return s

    def switch_mock_to_live(self):
        if not self.session or not self.mock:
            return
        draft = self.entry.toPlainText()
        previous = self._finish_session()
        self.begin(Interview(company=previous.company, job=previous.job, jd=previous.jd,
                             resume=previous.resume, scene=previous.scene))
        self.entry.setPlainText(draft)
        if self.conf["detect_questions"]:
            self.notice("模拟记录已保存。实时辅助已就绪，获许可后请重新开启系统声音。")
        else:
            self.notice("模拟记录已保存。要识别对方问题，请先在设置中开启自动判题，再按许可开启系统声音。")

    def end_session(self):
        if not self.session:
            return
        s=self._finish_session()
        self.go(5)
        self.history_refresh(s.sid)
        if self.mock and any(t["answer"] for t in s.turns):
            self.review_record()

    def current(self):
        i=self.questions.currentRow()
        return self.session.turns[i] if self.session and 0<=i<len(self.session.turns) else {}

    def _mark_turn(self, row, voice_time=None):
        # 迟到的系统终稿可以早于手动选择。按采集时刻插入，不覆盖后续操作。
        at = audio.clock() if voice_time is None else voice_time
        self.turn_timeline.append((at,row))
        if len(self.turn_timeline)>1 and self.turn_timeline[-2][0] > at:
            self.turn_timeline = deque(sorted(self.turn_timeline, key=lambda item:item[0]),maxlen=256)

    def ask(self,q,auto=False,origin="",*,defer=False,web_query="",transcript_rows=None,voice_time=None):
        if not self.session or self.paused or not q.strip():
            return
        last = self.session.turns[-1] if self.session.turns else {}
        if (auto and transcript_rows and not (self.generating and self.current() is last) and last.get("origin")==origin
                and resolves_prediction(last, q)):
            t = last
            t["q"] = q
            t.pop("auto_skipped", None)
            t["model"] = ""
            t.setdefault("transcript_rows", []).extend(transcript_rows)
            self.answer_queue[:] = [entry for entry in self.answer_queue if entry[0] != len(self.session.turns)-1]
            if self.current() is t:
                self.render_turn()
        else:
            t=self.session.question(q)
            t["origin"]="模拟面试 · AI 提问" if self.mock and auto and not origin else origin
            if transcript_rows is not None:
                t["transcript_rows"]=transcript_rows
            self.questions.addItem(t["at"]+"\n"+q[:88])
        index=len(self.session.turns)-1
        if auto and transcript_rows:
            for row in transcript_rows:
                self.session.transcript[row]["turn"] = index
        self.db.save(self.session)
        if not self.mock and (self.generating or (self.hold.isChecked() and self.current())):
            if auto and transcript_rows and not self.hold.isChecked():
                # 语音问答已换题，界面可能还在流式显示前一题。
                self._mark_turn(index,voice_time)
            if not defer:
                self.answer_queue.append((index,auto,web_query))
                self.notice(f"问题已排队，等待回答 {len(self.answer_queue)} 题")
            self.update_question_states()
            self.publish_companion()
            return
        self._selecting_voice_at = voice_time
        try:
            self.questions.setCurrentRow(index)
        finally:
            self._selecting_voice_at = None
        self.update_question_states()
        if not self.mock and not defer:
            self.generate("short",automatic=auto,web_query=web_query)
        self.publish_companion()

    def next_queued_answer(self):
        if self.hold.isChecked():
            return
        while self.answer_queue and self.session and not self.paused and not self.generating:
            index,automatic,query=self.answer_queue.pop(0)
            if index>=len(self.session.turns) or self.session.turns[index]["short"]:
                continue
            if automatic and self.session.turns[index].get("origin")=="语音识别 · 自动问答" and not self.voice_route():
                continue
            self._showing_queued_voice = automatic and bool(self.session.turns[index].get("transcript_rows"))
            try:
                self.questions.setCurrentRow(index)
            finally:
                self._showing_queued_voice = False
            self.generate("short",automatic=automatic,web_query=query)
            return

    def search_answer(self):
        session=self.session
        if not session or self.mock or self.paused:
            return
        entered=self.entry.toPlainText().strip()
        turn=self.current()
        q=entered or turn.get("q","")
        if not q:
            return self.notice("先输入新题或选择列表中的问题")
        if not entered and self.generating:
            return self.notice("请先停止当前生成，或等待回答完成")
        query=edit_text(self,"确认本次联网检索",web_search.suggest_query(q),
            "仅将下方检索词发给 Microsoft Learn、MDN 和中英文维基百科。请删除姓名、联系方式和项目隐私，限 160 字。"
            "网页摘要会交给本次回答模型。API 优先时该服务还会收到原题和相关资料。")
        if not query or self.session is not session or self.paused:
            return
        try:
            query=web_search.validate_query(query)
        except web_search.WebSearchError as exc:
            return self.notice(str(exc))
        if entered:
            self.entry.clear()
            self.ask(entered,origin="手动提问 · 联网",web_query=query)
        elif self.current() is turn and not self.generating:
            self.generate("short",force=True,web_query=query)
        else:
            self.notice("当前问题已变化，请重新选择")

    def note_answer(self):
        t=self.current()
        text=self.entry.toPlainText().strip()
        if not t or self.paused:
            return self.notice("请先选择面试问题并继续面试")
        if text:
            self.session.record("mic",text)
            i=self.questions.currentRow()
            self.session.transcript[-1]["turn"]=i
            self.session.sync_mic(i)
            self.insert_text(self.session.transcript[-1])
            self.entry.clear()
            self.db.save(self.session)
            self.action_status.setText("作答已记入当前问题")

    def submit(self):
        if self.on_code_page():
            return self.solve_code()
        if not self.session or self.stack.currentWidget()!=self.live:
            return
        if self.paused:
            return self.notice("面试已暂停")
        q=self.entry.toPlainText().strip()
        if self.mock:
            if not self.current():
                return self.generate("mock")
            if q:
                self.note_answer()
                if self.questions.currentRow()!=self.questions.count()-1:
                    return self.notice("已保存到所选问题。请选择最后一题继续追问。")
            if self.questions.currentRow()!=self.questions.count()-1:
                return self.notice("请先选择最后一题")
            if self.session.turns[-1]["answer"]:
                self.generate("mock")
            else:
                self.notice("请先作答，或点「下一题」跳过")
        elif q:
            self.entry.clear()
            self.ask(q)
        elif self.generating:
            self.notice("正在回答，请稍候")
        elif self.current() and not self.current().get("short"):
            self.generate("short")
        elif any(not t["short"] for t in self.session.turns):
            self.answer_pending()
        else:
            self.notice("请输入问题，或从右侧转写中选择内容作为问题")

    def render_turn(self,*args):
        if self.session:
            row=self.questions.currentRow()
            if not self.turn_timeline or row!=self.turn_timeline[-1][1]:
                # 与 audio.py 的起音使用同一个高分辨率时钟；Windows 的
                # time.monotonic() 粒度约 15.6 ms，快速切题会撞在同一刻度。
                if not getattr(self, "_showing_queued_voice", False) or not self.turn_timeline or row > self.turn_timeline[-1][1]:
                    self._mark_turn(row,getattr(self,"_selecting_voice_at",None))
                self.stop_speaking(quiet=True)
        t=self.current()
        self.head.setPlainText(t.get("q",""))
        self.layer("short",False)
        if self.mock and t and not t["short"]:
            self.reply.setPlaceholderText("请先独立作答。需要示范时，点击「核心与简答」。")
        else:
            self.reply.setPlaceholderText(("按 "+self.conf["ask"]+" 回答当前题，或选择左侧的自动回答模式。") if t else "参考回答会在这里逐字显示。")
        self.publish_companion()

    def layer(self,key,trigger=True):
        self.layer_name=key
        for k,b in self.switches.items():
            b.setChecked(k==key)
        self.render_answer()
        self.show_answer_source()
        if trigger and self.current() and not self.current().get(key) and not self.generating:
            self.generate(key)

    def layer_meta(self):
        turn=self.current()
        entries=turn.get("provenance",{})
        if turn.get("auto_skipped") and not turn.get("short"):
            return []
        if not entries:
            return [turn]
        fields=("more","extra") if self.layer_name=="more" else (self.layer_name,)
        return [entries[k] for k in fields if k in entries]

    def show_answer_source(self):
        models=[m.get("model","") for m in self.layer_meta() if m.get("model")]
        self.action_status.setText(" / ".join(dict.fromkeys(models)))
        self.again.setText("重新生成" if self.current().get(self.layer_name) else "生成"+{
            "short":"简答","more":"延伸","detail":"完整回答"}.get(self.layer_name,"回答"))
        if self.current() and not models and not self.generating and not self.mock:
            skipped=self.current().get("auto_skipped")
            self.action_status.setText(("已暂缓自动回答："+skipped+"。可修正问题后手动生成") if skipped
                                       else "已识别问题，点击生成或联网回答")

    def render_answer(self):
        t=self.current()
        if self.preview and self.preview[0] is t:
            t={**t,self.preview[1]:self.preview[2]}
        text=t.get(self.layer_name,"")
        if self.layer_name=="more":
            extra=t.get("extra","").strip()
            if extra:
                text=(text.rstrip()+"\n\n—— 补充 ——\n"+extra) if text.strip() else extra
        first,_,body=text.partition("\n")
        keyword=bool(first and body.strip() and self.layer_name=="short" and len(first)<80 and ("·" in first or "、" in first or "|" in first))
        self.hint.setVisible(keyword)
        self.hint.setText(first.replace("**","") if keyword else "")
        bar=self.reply.verticalScrollBar()
        pos=bar.value()
        reason = t.get("auto_skipped","") if self.layer_name=="short" and not text else ""
        self.reply.setPlaceholderText(("待核对\n"+reason) if reason else "")
        self.reply.setPlainText(body.strip() if keyword else text)
        bar.setValue(pos)
        if self.in_coding_session():
            self.sync_code_panel()

    def scene_changed(self,value):
        if not value:
            return
        if value==CODING_SCENE and not self.in_coding_session():
            self.go(CODE_PAGE)
            self.begin(Interview(scene=CODING_SCENE,record_name="编程笔试"))
            return
        if self.in_coding_session():
            return
        self.pref("scene",value)
        if self.session:
            self.session.scene=value
            self.db.save(self.session)
        self.notice("场景已切换为「"+value+"」，对下一次生成的回答生效")

    def sources(self):
        text="\n\n".join(dict.fromkeys(m.get("source","") for m in self.layer_meta() if m.get("source")))
        d=QDialog(self)
        d.setWindowTitle("本层回答依据")
        d.resize(670,470)
        layout=column(d,16)
        box=text_box("",read=True)
        box.setPlainText(text or "本层尚无检索资料。")
        layout.addWidget(box)
        layout.addWidget(button("关闭",d.accept))
        d.exec()

    def regenerate(self):
        if self.mock and not self.current():
            self.generate("mock")
        elif self.current():
            self.generate(self.layer_name,force=True)

    def rewrite(self):
        t=self.current()
        if t:
            q=edit_text(self,"修正问题",t["q"])
            if q and q!=t["q"]:
                if self.current() is not t:
                    return self.notice("当前问题已变化，请重新选择")
                self.stop_speaking(quiet=True)
                self.abort(clear_queue=False)
                self.answer_queue[:]=[item for item in self.answer_queue if item[0]!=self.questions.currentRow()]
                t.update(q=q,short="",detail="",more="",extra="",source="",model="",provenance={})
                t.pop("auto_skipped",None)
                self.questions.currentItem().setText(t["at"]+"\n"+q[:88])
                self.render_turn()
                self.db.save(self.session)
                if not self.mock:
                    self.generate("short")

    def insert_text(self,r):
        who=("手机 · " if r.get("phone") else "WAV · " if r.get("wav") else "")+("我" if r["who"]=="mic" else "对方")
        flag = " · 普通话转写待核对" if dialect_review(r["text"]) else ""
        item=QListWidgetItem(f"{who}{flag}  {r['at']}\n{r['text']}")
        self.texts.addItem(item)
        self.texts.scrollToBottom()

    def edit_transcript(self,item):
        idx=self.texts.row(item)
        r=self.session.transcript[idx]
        value=edit_text(self,"修改转写",r["text"])
        if value:
            r["text"]=value
            if r["who"] == "system":
                r["edited"] = True
            who = ("手机 · " if r.get("phone") else "WAV · " if r.get("wav") else "") + ("我" if r["who"] == "mic" else "对方")
            flag = " · 普通话转写待核对" if dialect_review(value) else ""
            item.setText(f"{who}{flag}  {r['at']}\n{value}")
            if r["who"]=="mic":
                self.session.sync_mic(r["turn"])
            self.db.save(self.session)

    def update_transcript_action(self):
        selected = self.texts.selectedItems()
        title = "将选中内容作为问题"
        if self.session and len(selected) == 1:
            index = self.texts.row(selected[0])
            if 0 <= index < len(self.session.transcript):
                who = self.session.transcript[index]["who"]
                title = "用本人的话提问" if who == "mic" else "用对方的话提问"
        elif len(selected) > 1:
            title = "合并对方转写并核对"
        self.use_transcript.setText(title)

    def from_text(self):
        session = self.session
        rows = sorted(self.texts.row(item) for item in self.texts.selectedItems())
        if not session or not rows:
            return
        if len(rows) > 1:
            records = [session.transcript[row] for row in rows]
            if any(record["who"] != "system" for record in records):
                return self.notice("合并问题时请只选择对方的转写。")
            initial = " ".join(record["text"].strip() for record in records)
            question = edit_text(self, "合并并核对面试官的问题", initial)
            if not question or self.session is not session or self.paused:
                return
            for index, turn in enumerate(session.turns):
                if turn.get("transcript_rows") == rows and turn["q"] == question.strip():
                    self.questions.setCurrentRow(index)
                    if not turn.get("short") and not self.generating:
                        self.generate("short")
                    return
            self.ask(question, origin="手动合并转写", transcript_rows=rows)
            return
        i = rows[0]
        if self.session and i>=0:
            record = self.session.transcript[i]
            linked = [idx for idx, t in enumerate(self.session.turns) if i in t.get("transcript_rows", [])]
            if record.get("edited") or record["who"] == "mic":
                linked = [idx for idx in linked if self.session.turns[idx]["q"].strip() == record["text"].strip()]
            if linked:
                idx = next((idx for idx in linked if not self.session.turns[idx]["short"]), linked[0])
                self.questions.setCurrentRow(idx)
                if not self.current().get("short") and not self.generating and not self.paused:
                    self.generate("short")
                return
            index = record.get("turn", -1)
            if 0 <= index < len(self.session.turns):
                turn = self.session.turns[index]
                if turn["q"].strip() == record["text"].strip():
                    self.questions.setCurrentRow(index)
                    if not turn.get("short") and not self.generating and not self.paused:
                        self.generate("short")
                    return
            self.ask(record["text"],False,"手动选取转写",transcript_rows=rows)

    def cancel_wav_import(self):
        token = getattr(self, "_wav_token", None)
        if token is not None:
            token.set()
            self._wav_token = None
            self.wav_button.setText("导入 WAV")
            self.capture_state.setText("音源已关闭")

    def import_wav(self):
        if getattr(self, "_wav_token", None) is not None:
            self.cancel_wav_import()
            return self.notice("已取消 WAV 导入")
        if not self.session or self.paused or self.mock or self.in_coding_session():
            return self.notice("请先进入进行中的实时面试。")
        if not self.conf["detect_questions"]:
            return self.notice("请先在设置中开启语音问题识别。")
        session, seq, route = self.session, self.audio_id, self.voice_route()

        def available():
            return (not self.closing and self.session is session and seq == self.audio_id
                    and not self.paused and not self.mock and not self.in_coding_session()
                    and self.conf["detect_questions"] and self.voice_route() == route
                    and not getattr(self, "phone_input", None)
                    and not any(btn.isChecked() for btn in self.inputs.values()))

        if not available():
            return self.notice("请先关闭麦克风、系统声音和手机收音，再导入 WAV。")
        if not audio.ready():
            return self.notice("请先在模型管理中下载语音转写模型。")
        filename, _ = QFileDialog.getOpenFileName(self, "导入已获授权的面试官问题", "", "WAV 音频 (*.wav)")
        if not filename or not available():
            return
        scope = ("识别出的问题将进入待答列表。", "识别出的问题将自动在本机回答。",
                 "问题、相关上下文和命中资料将自动发送到已配置的 API。")[route]
        if QMessageBox.question(self, "授权导入 WAV",
                "仅导入已获授权的面试官提问。所有语音均按对方发言处理，不区分说话人。\n"
                "音频仅在本机识别，不复制或上传原文件。转写会保存在面试记录中。\n"
                + scope + "手动生成及复盘按当前模型设置处理。\n\n确认已获得许可并继续吗？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes or not available():
            return

        token = self._wav_token = threading.Event()
        self.wav_button.setText("取消导入")
        self.capture_state.setText("正在本机识别 WAV…")
        options = (self.conf["hotwords"], session.job, max(250, min(2000, self.conf["silence_ms"])) / 1000)

        def work():
            return wav_import.decode_wav(filename, *options, stopped=lambda: (
                token.is_set() or self.closing or self.audio_id != seq))

        def finish(results, error=""):
            if self._wav_token is not token:
                return
            self.cancel_wav_import()
            if not available():
                return self.notice("会话、音源或回答设置已变化，已放弃本次导入。")
            if error or not results:
                return self.notice(error or "未识别到语音。请检查音量或选择其他 WAV。")
            # 独立文件不拼接上一音源的残句。保留文件内的停顿和完整分题链路。
            self.detector = Detector(domain=session.job, hotwords=session.hotwords)
            start = audio.clock() - results[-1][2]
            before = len(session.turns)
            for text, ms, offset in results:
                if not available():
                    return
                self.transcribed("system", text, True, ms, start + offset, wav=True)
            count = len(session.turns) - before
            self.notice(f"已导入 {len(results)} 段 WAV 转写，新增 {count} 道问题。"
                        + ("" if count else "可选中转写，手动作为问题。"))

        self.background(work, finish, lambda msg: finish([], msg))

    def toggle_audio(self,k):
        btn=self.inputs[k]
        if not self.session or self.in_coding_session():
            btn.setChecked(False)
            return
        if btn.isChecked():
            if getattr(self,"phone_input",None) and self.phone_input.role==k:
                btn.setChecked(False)
                return self.notice("请先撤销同类手机音源")
            if self.devices[k].currentData() is None or not audio.ready():
                btn.setChecked(False)
                return self.notice("未发现设备或语音模型。请在设置、模型管理中检查。")
            if self.mock and k=="system":
                # 模拟面试中系统声音不会触发自动判题，这是最容易被误当成实时辅助的入口。
                if QMessageBox.question(self,"模拟面试不会自动答题",
                        "模拟面试由 AI 提问。开启系统声音只会记录对方转写，不会自动识别问题或生成回答。\n\n"
                        "要进入实时辅助，请取消后点击顶部「保存并切到实时辅助」。\n\n"
                        "确认已获得参与者许可，继续在模拟面试中仅转写系统声音吗？",
                        QMessageBox.Yes|QMessageBox.Cancel,QMessageBox.Cancel)!=QMessageBox.Yes:
                    btn.setChecked(False)
                    return
            else:
                scope=("已允许自动语音题发送至 API，可能包含相关对话、岗位和资料。" if self.conf["mode"]==API_FIRST
                       and self.voice_route()==2 else "自动识别的语音题仅在本机处理。")
                if QMessageBox.question(self,"开启"+btn.text(),
                        "请确认已获得参与者许可。转写保存在本机，不保存原始录音。"+scope+
                        "手动请求、模拟及复盘按所选模型设置发送上下文。继续吗？",
                        QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:
                    btn.setChecked(False)
                    return
        self.capture()

    def shutdown_audio(self):
        for btn in self.inputs.values():
            btn.setChecked(False)
        self.capture()

    def capture(self):
        self.cancel_wav_import()
        self.audio_id+=1
        self.mic_turn=None
        self.detector=Detector(domain=getattr(self.session,"job","") if self.session else "",
                               hotwords=getattr(self.session,"hotwords","") if self.session else "")
        seq=self.audio_id
        selected=[self.devices[k].currentData() if self.inputs[k].isChecked() and not self.paused else None
                  for k in ("mic","system")]
        self.partial.clear()
        for w in self.volume.values():
            w.setValue(0)
        words=self.conf["hotwords"]
        silence=max(250,min(2000,self.conf["silence_ms"]))/1000
        name=" + ".join(self.inputs[k].text() for k in self.inputs if self.inputs[k].isChecked())
        self.capture_state.setText(("●  正在开启 "+name if name else "音源已关闭") if not self.paused else "已暂停")
        self.record_badge.setText("●  采集中" if name and not self.paused else "")
        def io():
            with self.audio_lock:
                if seq!=self.audio_id:
                    return
                if self.audio_engine:
                    self.audio_engine.stop()
                    self.audio_engine=None
                if seq!=self.audio_id or selected==[None,None]:
                    return
                def event(fn,*args):
                    self.post(lambda:fn(*args) if seq==self.audio_id else None)
                self.audio_engine=audio.AudioEngine(lambda *a:event(self.transcribed,*a),
                    lambda k,v:event(self.volume[k].setValue,int(v*100)),lambda e:event(self.audio_failed,e),words,
                    domain=getattr(self.session,"job","") if self.session else "")
                self.audio_engine.silence=silence
                self.audio_engine.on_timed_text=lambda *a:event(self.transcribed,*a)
                self.audio_engine.cancelled=lambda:seq!=self.audio_id or self.closing
                self.audio_engine.start(*selected)
                event(self.capture_state.setText,"●  采集中 · "+name)
        self.background(io,error=lambda msg:self.audio_failed(msg) if seq==self.audio_id else None)

    def audio_failed(self,msg):
        self.shutdown_audio()
        self.notice(msg)

    def transcribed(self,source,text,final,ms,started=None,phone=False,wav=False):
        if not self.session or self.paused or self.in_coding_session():
            return
        # 本机两路按同一采集时钟归题。暂定口述可能比上一句系统终稿先到，
        # 因此等本人终稿再查起音所在的题，不回写任何已存口述。
        event_at = None if phone else getattr(started,"ended",started)
        if (source=="mic" and text.strip() and getattr(self,"mic_turn",None) is None
                and (final or event_at is None)):
            # 发言按起音时的题目归属。手动选择与固定继续优先于队列的显示切换。
            if started is None and self.hold.isChecked():
                self.mic_turn = self.questions.currentRow()
            else:
                self.mic_turn = next((row for when,row in reversed(self.turn_timeline)
                                      if started is None or when <= started), -1)
        self.stats[4].setText(f"{ms:.0f} ms")
        self.partial.setText("" if final else ("我 · " if source=="mic" else "对方 · ")+text[-90:])
        if source=="mic" and final and not text.strip():
            self.mic_turn=None
        if final and text.strip():
            self.session.record(source,text)
            if phone:
                self.session.transcript[-1]["phone"]=True
            if wav:
                self.session.transcript[-1]["wav"]=True
            if source=="mic":
                self.session.transcript[-1]["turn"]=self.mic_turn
                self.mic_turn=None
            self.insert_text(self.session.transcript[-1])
            if source=="mic":
                if event_at is None:
                    self.detector.candidate(text)
                else:
                    self.detector.candidate(text,now=event_at)
                self.session.sync_mic(self.session.transcript[-1]["turn"])
            elif source=="system" and not self.mock and self.conf["detect_questions"]:
                before=time.perf_counter()
                # 跨终稿的项目引导句和技术条件也属于本题。只挂接本轮真正使用的片段。
                prefix = getattr(self.detector, "pending", "")
                if self.detector.extend_decision(self.session, len(self.session.transcript)-1, event_at):
                    questions = []
                    self.session.transcript[-1]["turn"] = len(self.session.turns)-1
                    if self.current() is self.session.turns[-1]:
                        self.head.setPlainText(self.current()["q"])
                    self.update_question_states()
                    self.publish_companion()
                else:
                    questions=(self.detector.feed_many(text) if event_at is None
                               else self.detector.feed_many(text,now=event_at))
                self.stats[7].setText(f"{(time.perf_counter()-before)*1000:.2f} ms")
                auto=bool(self.voice_route())
                for q in questions:
                    rows = _voice_rows(self.session, prefix, q)
                    self.ask(q,True,"语音识别 · 自动问答" if auto else "语音识别 · 待回答",
                             defer=not auto, transcript_rows=rows,
                             **({"voice_time":event_at} if event_at is not None else {}))
            self.db.save(self.session)
