"""Synthetic dialog only. Exercise both early and delayed question boundaries."""
import unittest

from copilot.engine import Detector, automatic_answer_deferred_reason, prompt_for, question_scope
from copilot.review_context import rebuild_turns
from copilot.storage import Interview


def voice(*questions):
    session = Interview()
    for q in questions:
        session.question(q)["origin"] = "语音识别 · 自动问答"
    return session


class TechnicalContinuity(unittest.TestCase):
    def test_changed_requirement_keeps_subject_but_a_new_topic_does_not(self):
        for chain in (
            ("视频帧播放延迟逐渐增加如何排查？", "如果只关心最近的旧的还能扔吗？", "那要求一条也不能少呢？"),
            ("电机启动导致主板复位怎么排查？", "如果怀疑供电问题，怎样测试？", "假如电压下跌要怎么改善？"),
            ("怎样判断两个链表是否共享尾部？", "如果不能用额外的存储空间呢？", "两个元素相同就一定成立吗？"),
        ):
            s = voice(*chain, "什么是数据库事务？")
            for i in (1, 2):
                scope, follow, personal = question_scope(s, i)
                self.assertTrue(follow, scope)
                self.assertFalse(personal)
                self.assertIn(chain[0], scope)
                p, reason = prompt_for(s, i, "short", "简洁", "", "", False, prior_api="mock")
                self.assertFalse(reason)
                self.assertIn(chain[0], p)
                self.assertIn("以本轮为准", p)
            self.assertFalse(question_scope(s, 3)[1])

    def test_short_decision_tail_preserves_answer_and_rows(self):
        d, s = Detector(), Interview()
        first = "两个数组有没有公共元素。"
        s.record("system", first)
        self.assertEqual(d.feed_many(first, now=1), [first])
        t = s.question(first)
        t.update(transcript_rows=[0], short="先排序再比较。")
        s.record("system", "如何判定？")
        self.assertTrue(d.extend_decision(s, 1, now=3))
        self.assertEqual(t["q"], "两个数组有没有公共元素，如何判定？")
        self.assertEqual(t["transcript_rows"], [0, 1])
        self.assertEqual(t["short"], "先排序再比较。")
        self.assertEqual(s.transcript[0]["text"], first)

    def test_do_not_merge_a_new_action_or_a_late_followup(self):
        for delay, tail, short, answer in (
            (9, "怎么判断？", "", ""), (2, "怎么检测内存泄漏？", "", ""),
            (2, "怎么判断？", "有可能。", ""), (2, "怎么判断？", "", "我不确定。"),
        ):
            d, s = Detector(), Interview()
            q = "线程是否阻塞？"
            d.feed_many(q, now=0)
            s.record("system", q)
            s.record("system", tail)
            s.question(q).update(transcript_rows=[0], short=short, answer=answer)
            self.assertFalse(d.extend_decision(s, 1, now=delay))

    def test_replay_and_split_comparison(self):
        s = Interview()
        for i, q in enumerate(("两个数组有没有交集。", "怎样判断？", "两条记录字段一样。", "就一定相同吗？")):
            s.record("system", q)
            s.transcript[-1]["at"] = f"10:00:0{i}"
        rebuild_turns(s, Detector())
        self.assertEqual(len(s.turns), 2)
        self.assertEqual(s.turns[0]["transcript_rows"], [0, 1])
        self.assertIn("字段一样", s.turns[1]["q"])

    def test_interviewer_briefing_is_not_sent_for_auto_answer(self):
        for q in ("我来介绍一下培训安排。", "我先做个自我介绍。", "我给您讲解一下什么是线程池。",
                  "我们先给你介绍一下岗位内容。", "那我向您介绍现在的流程。"):
            self.assertFalse(Detector().feed_many(q, now=1))
            self.assertTrue(automatic_answer_deferred_reason(voice(q), 0, False))
        for q in ("请你介绍一下项目。", "我先介绍一下流程，接着请你介绍一下自己的工作。"):
            self.assertTrue(Detector().feed_many(q, now=1))
