"""Synthetic Mandarin fragments exercise real segmentation and retrieval scope."""
import unittest

from copilot.engine import Detector, automatic_answer_deferred_reason, prompt_for, question_scope
from copilot.storage import Interview


def replay(*fragments):
    detector = Detector()
    session = Interview()
    for i, text in enumerate(fragments):
        session.record("system", text)
        for question in detector.feed_many(text, now=1 + i):
            session.question(question).update(origin="语音识别 · 自动问答", transcript_rows=[i])
    return session


class TurnFlowTests(unittest.TestCase):
    def test_contiguous_technical_premise_and_question(self):
        for head, tail in [
            ("两个线程同时修改同一块内存。", "会发生什么问题？"),
            ("应用日志里的敏感字段。", "怎么脱敏？"),
            ("交换机端口的工作速率不一样。", "会出现什么情况？"),
            ("那我先用互斥锁保护共享变量。", "可不可以。"),
            ("数据库的索引。", "它是怎么起作用的？"),
        ]:
            with self.subTest(head=head):
                self.assertFalse(replay(head).turns)
                s = replay(head, tail)
                self.assertEqual(len(s.turns), 1)
                self.assertIn(head[:-1], s.turns[0]["q"])
                self.assertIn(tail[:-1], s.turns[0]["q"])
                self.assertFalse(automatic_answer_deferred_reason(s, 0))

    def test_unrelated_subject_speaker_change_and_timeout_discard_fragment(self):
        old = "共享内存。"
        new = "为什么数据库需要索引？"
        self.assertEqual(replay(old, new).turns[0]["q"], new)
        for elapsed, other_speaker in [(12, False), (1, True)]:
            d = Detector()
            self.assertFalse(d.feed_many(old, now=1))
            if other_speaker:
                d.candidate("这个我需要想一下。", now=1.4)
            self.assertEqual(d.feed_many("会发生什么问题？", now=1 + elapsed), ["会发生什么问题？"])

    def test_topic_introduction_and_comparison_do_not_create_extra_turns(self):
        for head, tail in [
            ("我们再聊聊采样。", "为什么要加低通滤波器？"),
            ("TCP。", "和 UDP 有什么区别？"),
        ]:
            with self.subTest(head=head):
                s = replay(head, tail)
                self.assertEqual(len(s.turns), 1)
                self.assertIn(head[:-1], s.turns[0]["q"])
                self.assertIn(tail, s.turns[0]["q"])

    def test_new_constraint_on_a_group_keeps_the_original_scope(self):
        s = replay("两张表的记录重复怎么找出来？", "每组只保留最早一项怎么实现？", "如果时间戳也相同呢？")
        self.assertEqual(len(s.turns), 3)
        self.assertIn("记录重复", question_scope(s, 2)[0])
        for index in range(3):
            self.assertFalse(automatic_answer_deferred_reason(s, index))

    def test_condition_then_ellipsis_keeps_subject_without_model_history(self):
        s = replay("缓存容量不足会发生什么？", "如果只少一点呢？", "还能保证命中率吗？")
        self.assertEqual(len(s.turns), 3)
        s.turns[0]["short"] = "MODEL_SUGGESTION"
        scope, follows, personal = question_scope(s, 2)
        self.assertTrue(follows)
        self.assertFalse(personal)
        self.assertIn("缓存容量", scope)
        self.assertNotIn("MODEL_SUGGESTION", scope)
        self.assertFalse(automatic_answer_deferred_reason(s, 2))

    def test_fresh_subject_starts_a_new_chain_and_limits_prompt_history(self):
        s = replay("如何判断数据库索引失效？", "那网络延迟呢？", "那还能降低吗？")
        self.assertEqual(len(s.turns), 3)
        self.assertFalse(question_scope(s, 1)[1])
        scope, follows, _ = question_scope(s, 2)
        self.assertTrue(follows)
        self.assertIn("网络延迟", scope)
        self.assertNotIn("数据库", scope)
        prompt, error = prompt_for(s, 2, "short", "简洁", "", "", False, local_auto=True)
        self.assertFalse(error)
        self.assertNotIn("数据库", prompt)

    def test_alternative_method_retains_the_technical_constraint(self):
        for first, challenge in [
            ("多线程更新共享状态为什么要加锁？", "那用信号量代替可以吗？"),
            ("什么时候需要验证数据包的完整性？", "那能不能最后再用 CRC 校验？"),
        ]:
            with self.subTest(question=challenge):
                s = replay(first, challenge)
                scope, follows, personal = question_scope(s, 1)
                self.assertTrue(follows)
                self.assertFalse(personal)
                self.assertIn(first, scope)
                self.assertFalse(automatic_answer_deferred_reason(s, 1))

    def test_comparison_split_before_predicate_keeps_the_subject(self):
        s = replay("缓存的命中率代表什么？", "它越高。", "延迟会怎么变？")
        self.assertEqual(len(s.turns), 2)
        self.assertIn("它越高", s.turns[1]["q"])
        self.assertIn("命中率", question_scope(s, 1)[0])

    def test_spoken_boundary_without_punctuation_or_its_own_question(self):
        s = replay("缓存能提高性能吗换个问题什么叫死锁？")
        self.assertEqual(len(s.turns), 2)
        self.assertNotIn("缓存", s.turns[1]["q"])
        s = replay("怎么降低网络延迟？", "我们换一个话题。", "那还能减少吗？")
        self.assertEqual(len(s.turns), 2)
        self.assertFalse(question_scope(s, 1)[1])
        self.assertTrue(automatic_answer_deferred_reason(s, 1))

    def test_unrelated_personal_question_is_not_rewritten_as_technical(self):
        question = "你在毕业设计里做了哪些工作？"
        s = replay("如果缓存容量不足。", question)
        self.assertEqual(s.turns[0]["q"], question)
        self.assertTrue(question_scope(s, 0)[2])

    def test_no_unfounded_technical_answer_for_isolated_fragments(self):
        self.assertFalse(replay("行不行。").turns)
        self.assertFalse(replay("我们再聊聊其他方向。").turns)
        self.assertTrue(automatic_answer_deferred_reason(replay("那还能继续吗？"), 0))
