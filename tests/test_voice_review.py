"""Synthetic turn boundaries; no recordings, private profiles, network or GUI."""
from unittest import TestCase
from unittest.mock import MagicMock, patch

from copilot import config, generation
from copilot.engine import Detector, REVIEW_VOICE, automatic_answer_deferred_reason, question_scope
from copilot.reference import technical_notes
from copilot.storage import Interview


def spoken(*segments):
    detector, interview = Detector(), Interview()
    for i, text in enumerate(segments):
        interview.record("system", text)
        for question in detector.feed_many(text, now=i*2 + 1):
            interview.question(question).update(origin="语音识别 · 自动问答", transcript_rows=[i])
    return interview


class VoiceReviewTests(TestCase):
    def test_ambiguous_tail_is_retained_verbatim_for_review(self):
        for text in ("换一个问题，数据库写入冲突了这么确保数据一致。",
                     "要是消息队列满了你准备这么解决。",
                     "如果网卡中断里不能阻塞你会这么处里。"):
            with self.subTest(text=text):
                session = spoken(text)
                self.assertEqual([t["q"] for t in session.turns], [text])
                for local in (True, False):
                    self.assertEqual(automatic_answer_deferred_reason(session, 0, local), REVIEW_VOICE)

    def test_ambiguous_anchor_cannot_authorize_its_own_followup(self):
        session = spoken("要是消息队列满了你准备这么解决。", "那还能恢复吗？", "什么是二叉树？")
        self.assertEqual(len(session.turns), 3)
        for local in (True, False):
            self.assertEqual(automatic_answer_deferred_reason(session, 1, local), REVIEW_VOICE)
            self.assertFalse(automatic_answer_deferred_reason(session, 2, local))

    def test_ordinary_statements_are_not_promoted(self):
        for raw in ("我每次请求超时都这么保证不丢数据。", "数据库写入失败一直是这么处理。",
                    "我在项目中一直这么做。", "如果流量超过限制。", "这么做更快。",
                    "你会这么处理。", "这样可以。", "我以前在公司给数据库做过优化。",
                    "如果不想在学校里等待你会怎么解决？"):
            with self.subTest(raw=raw):
                self.assertFalse(spoken(raw).turns)

    def test_direct_question_does_not_require_review(self):
        q = "如果任务阻塞了，你会怎么解决这个问题？"
        s = spoken(q)
        self.assertEqual(len(s.turns), 1)
        self.assertFalse(automatic_answer_deferred_reason(s, 0))

    def test_alternative_to_waiting_keeps_previous_subject(self):
        s = spoken("机械开关抖动如何检测？", "如果不能在中断里等待，你会怎么解决？")
        self.assertEqual(len(s.turns), 2)
        query, follows, personal = question_scope(s, 1)
        self.assertIn("机械开关", query)
        self.assertTrue(follows)
        self.assertFalse(personal)

    def test_weak_threshold_tail_needs_a_matching_reference(self):
        tail = "那超过配额的部分怎么办？"
        for topic in ("数据库为什么需要索引？", "请介绍你的专业。"):
            s = spoken(topic, tail)
            self.assertFalse(question_scope(s, 1)[1])
            self.assertTrue(automatic_answer_deferred_reason(s, 1))
        s = spoken("接口请求过载如何做限流？", tail, "那反复点击呢？")
        query, follows, personal = question_scope(s, 1)
        self.assertTrue(follows)
        self.assertFalse(personal)
        self.assertTrue(technical_notes(query, focus=tail)[0])
        self.assertFalse(automatic_answer_deferred_reason(s, 1))
        self.assertFalse(automatic_answer_deferred_reason(s, 1, False))

    def test_review_precedes_profile_and_reference_fallbacks(self):
        ui = MagicMock()
        ui.session = spoken("如果缓存失效了你会这么处理。")
        ui.session.resume = "SYNTHETIC"
        turn = ui.session.turns[0]
        ui.mock = ui.paused = False
        ui.conf = dict(config.DEFAULTS, mode=config.API_FIRST, auto=True, api_auto_consent=True,
                       api_base="https://example.invalid", api_key="dummy")
        ui.voice_route.return_value = 2
        ui.questions.currentRow.return_value = 0
        ui.current.return_value = turn
        ui.answer_queue = []
        with patch.object(generation, "analysis_reference", return_value=("synthetic", "test")), \
                patch.object(generation.api_provider, "stream") as api:
            generation.Generation.generate(ui, "short", automatic=True)
            ui.background.assert_not_called()
            api.assert_not_called()
        self.assertEqual(turn.get("auto_skipped"), REVIEW_VOICE)
        self.assertFalse(turn.get("short"))

    def test_state_survives_followups_but_not_a_topic_change(self):
        for chain in [
            ("磁盘缓存不断增长怎么办？", "那修复之后怎么证明有效？", "那应该怎么验证呢？"),
            ("客户端上传到一半连接断开怎么办？", "那怎么知道对方已经存好了？", "如果对方不支持该协议怎么办？"),
        ]:
            s = spoken(*chain, "换个话题，线程为什么要互斥？")
            self.assertTrue(question_scope(s, 2)[1])
            self.assertIn("缓存" if "缓存" in chain[0] else "上传", question_scope(s, 2)[0])
            self.assertFalse(question_scope(s, 3)[1])
        s = spoken("在服务器上如何排查内存泄漏？", "那怎么设计一个数据库索引？")
        self.assertFalse(question_scope(s, 1)[1])

    def test_unclear_letters_do_not_prove_a_status(self):
        from copilot.engine import prompt_for
        q = "如果任务执行到一半变成了 R T 了，怎么判断是否需要重试？"
        s = spoken(q)
        prompt = prompt_for(s, 0, "short", "简洁", "", "", False, prior_api="mock")[0]
        self.assertIn("待核实条件", prompt)
        self.assertIn("R T", s.turns[0]["q"])
        s = spoken("SPI 读数据时要怎么采样？")
        self.assertNotIn("待核实条件", prompt_for(s, 0, "short", "简洁", "", "", False, prior_api="mock")[0])

    def test_split_condition_survives_pause(self):
        s = spoken("两个时钟相差很大。", "怎样把一个控制位送过去？", "那还要送一组计数值呢？")
        self.assertEqual(len(s.turns), 2)
        self.assertIn("时钟", question_scope(s, 1)[0])
        self.assertTrue(question_scope(s, 1)[1])

    def test_technical_continuity_never_inherits_local_or_unclear_replies(self):
        from copilot.engine import prompt_for
        s = spoken("怎样降低图像分辨率？", "如果图上有细线会有什么问题？")
        s.turns[0].update(short="SYNTHETIC_METHOD", model="API · mock")
        def prompt(local=False, api="mock"):
            return prompt_for(s, 1, "short", "简洁", "", "", False, local_auto=local, prior_api=api)[0]
        self.assertIn("SYNTHETIC_METHOD", prompt())
        self.assertNotIn("SYNTHETIC_METHOD", prompt(True))
        self.assertNotIn("SYNTHETIC_METHOD", prompt(api="other"))
        for label in ("本机技术参考", "API · mock · 需核对题意", "待核对"):
            s.turns[0]["model"] = label
            self.assertNotIn("SYNTHETIC_METHOD", prompt())
        s.turns[0].update(answer="CANDIDATE_ACTION", model="API · mock")
        self.assertIn("CANDIDATE_ACTION", prompt())
        self.assertNotIn("SYNTHETIC_METHOD", prompt())
