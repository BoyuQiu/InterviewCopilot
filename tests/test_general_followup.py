"""General spoken follow-ups and local technical eligibility, no external services."""
import unittest

from copilot.engine import Detector, automatic_answer_deferred_reason, prompt_for, question_scope
from copilot.reference import technical_notes
from copilot.storage import Interview


def spoken(*questions):
    session = Interview()
    for question in questions:
        session.question(question)["origin"] = "语音识别 · 自动问答"
    return session


class GeneralFollowup(unittest.TestCase):
    def assert_local(self, session, expected):
        index = len(session.turns) - 1
        query, follow, personal = question_scope(session, index)
        self.assertFalse(personal)
        self.assertEqual(automatic_answer_deferred_reason(session, index), "")
        notes, refs = technical_notes(query, focus=session.turns[index]["q"])
        self.assertIn(expected, notes)
        self.assertTrue(refs)
        prompt, reason = prompt_for(session, index, "short", "简洁", "", notes, False, local_auto=True)
        self.assertFalse(reason)
        self.assertTrue(prompt)
        return query, follow, prompt

    def test_bare_action_stays_with_the_object_but_a_new_question_splits(self):
        d = Detector()
        q = "一个列表里哪种元素重复得最多，怎么找？"
        self.assertEqual(d.feed_many(q, now=1), [q])
        self.assertEqual(len(d.feed_many("什么是队列，如何检测死锁？", now=4)), 2)
        query, follow, _ = self.assert_local(spoken("哪个元素出现次数最多？", "怎么求？"), "频次")
        self.assertTrue(follow)
        self.assertIn("元素", query)

    def test_group_count_variants_match_existing_notes(self):
        for q in ("一组数里面如何求众数？", "列表里哪个元素重复得最多，要怎样找？",
                  "一个无序序列中，重复次数最多的是哪一项？"):
            with self.subTest(q=q):
                self.assert_local(spoken(q), "频次")

    def test_partial_frame_and_pronoun_followup_keep_the_serial_anchor(self):
        session = spoken("串口读取不完整的数据时怎么办？", "剩余的半包怎么保存？")
        query, follow, _ = self.assert_local(session, "拼接")
        self.assertTrue(follow)
        self.assertIn("串口", query)
        session.turns[1]["answer"] = "我会先放进缓冲区。"
        session.question("那应该怎样给它分帧？")["origin"] = "语音识别 · 自动问答"
        query, follow, prompt = self.assert_local(session, "长度字段")
        self.assertTrue(follow)
        self.assertIn("串口", query)
        self.assertIn("缓冲区", prompt)

    def test_candidate_may_anchor_but_generated_answer_cannot(self):
        session = spoken("如何接收消息？", "那你会怎么分帧？")
        session.turns[0]["short"] = "尝试用串口接收"
        self.assertTrue(automatic_answer_deferred_reason(session, 1))
        session.turns[0]["answer"] = "使用串口接收"
        # The prior answer can change after the question has already been classified.
        self.assert_local(session, "长度字段")

    def test_no_anchor_or_unrelated_prior_topic_stays_pending(self):
        for before in ([], ["如何实现线程同步？"], ["请介绍自己。"]):
            session = spoken(*before, "那你会如何给它分帧？")
            self.assertTrue(automatic_answer_deferred_reason(session, len(before)))
            self.assertFalse(question_scope(session, len(before))[1])

    def test_general_clock_and_rtos_questions_have_reference_material(self):
        for question, expected in (("PLL 的输出频率如何推导？", "fout"),
                                   ("锁相环的输入和输出频率关系是什么？", "fout"),
                                   ("FreeRTOS 的消息队列与任务通知有什么不同？", "32 位"),
                                   ("任务通知和队列怎么选？", "定长消息")):
            with self.subTest(q=question):
                self.assert_local(spoken(question), expected)

    def test_project_metrics_and_unknown_clock_source_stay_pending(self):
        for questions in [("你的项目中 PLL 的实际输出频率是多少？",),
                          ("你项目中采用了哪类 PLL？", "那输出频率当时配置了多少？"),
                          ("你在项目里串口的波特率是多少？",),
                          ("FreeRTOS 你实际给队列分配了多大空间？",),
                          ("PLL 的输入时钟来自哪一路？",),
                          ("Modbus 具体的功能码表是什么？",)]:
            with self.subTest(questions=questions):
                self.assertTrue(automatic_answer_deferred_reason(spoken(*questions), len(questions)-1))
