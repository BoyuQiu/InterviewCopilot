"""Offline regression tests. All sessions, fragments and markers are synthetic."""

import json
import unittest

from copilot.engine import Detector, coding_prompt, prompt_for, question_scope
from copilot.reference import checked_conversion, technical_notes, unit_check
from copilot.storage import Interview


class QuestionDetectionTests(unittest.TestCase):
    def test_two_questions_in_one_segment(self):
        questions = Detector().feed_many("什么是中断？什么是队列？", now=1)
        self.assertEqual(questions, ["什么是中断？", "什么是队列？"])

    def test_followup_without_question_particle(self):
        detector = Detector()
        self.assertEqual(len(detector.feed_many("如何减少网络延迟？", now=1)), 1)
        self.assertEqual(detector.feed_many("那换一台服务器。", now=3), [])
        result = detector.feed_many("请求就一定更快。", now=5)
        self.assertEqual(result, ["那换一台服务器，请求就一定更快？"])

    def test_condition_alone_does_not_trigger_an_answer(self):
        detector = Detector()
        self.assertFalse(detector.feed_many("如果写入超时。", now=1))
        result = detector.feed_many("那么如何处理？", now=2)
        self.assertEqual(result, ["如果写入超时，那么如何处理？"])

    def test_missing_object_waits_for_completion(self):
        detector = Detector()
        for time, text in enumerate(("如果工作队列满了。", "你怎么防止？", "收到。"), 1):
            self.assertFalse(detector.feed_many(text, now=time))
        result = detector.feed_many("过期的消息。", now=4)
        self.assertEqual(len(result), 1)
        self.assertIn("工作队列", result[0])
        self.assertIn("防止收到过期的消息", result[0])

    def test_stale_condition_is_not_prepended(self):
        detector = Detector()
        self.assertFalse(detector.feed_many("如果服务超时。", now=1))
        self.assertEqual(detector.feed_many("请介绍内存分页。", now=44), ["请介绍内存分页。"])


class ContextTests(unittest.TestCase):
    def test_technical_followup_uses_candidate_answer_not_model_suggestion(self):
        session = Interview()
        first = session.question("怎么查找数组中的元素？")
        first.update(origin="语音识别", short="MODEL_PLACEHOLDER")
        session.record("system", "INTERVIEWER_PLACEHOLDER")
        session.record("mic", "我会先检查数组长度。")
        session.sync_mic(0)
        session.question("那如果输入为空呢？")["origin"] = "语音识别"
        query, follows, personal = question_scope(session, 1)
        self.assertTrue(follows)
        self.assertFalse(personal)
        self.assertIn(first["q"], query)
        prompt, reason = prompt_for(session, 1, "short", "简洁", "", "", False, local_auto=True)
        self.assertFalse(reason)
        self.assertIn("我会先检查数组长度。", prompt)
        self.assertNotIn("INTERVIEWER_PLACEHOLDER", prompt)
        self.assertNotIn("MODEL_PLACEHOLDER", prompt)

    def test_new_technical_topic_drops_personal_context(self):
        session = Interview(job="PRIVATE_JOB", jd="PRIVATE_DESCRIPTION")
        session.question("请先自我介绍。")["origin"] = "语音识别"
        session.question("那 SPI 呢？")["origin"] = "语音识别"
        self.assertTrue(question_scope(session, 0)[2])
        query, follows, personal = question_scope(session, 1)
        self.assertFalse(follows)
        self.assertFalse(personal)
        self.assertIn("SPI", query)
        self.assertNotIn("自我介绍", query)
        prompt, reason = prompt_for(session, 1, "short", "简洁", "", "", False)
        self.assertFalse(reason)
        self.assertNotIn("PRIVATE_", prompt)


class CodingWorkspaceTests(unittest.TestCase):
    def test_coding_prompt_is_independent_of_interview_state(self):
        session = Interview(company="PRIVATE_COMPANY", job="PRIVATE_JOB",
                            jd="PRIVATE_JD", resume="PRIVATE_RESUME", scene="Coding Copilot")
        session.question("PRIVATE_QUESTION").update(answer="PRIVATE_ANSWER", short="PRIVATE_HINT")
        text = '判断表达式的结果\n    if label == "ok":\n        return x < y'
        session.question(text)
        for kind in ("short", "detail", "more", "supplement"):
            with self.subTest(kind=kind):
                prompt, reason = prompt_for(session, 1, kind, "简洁", "PRIVATE_CUSTOM",
                                            "PRIVATE_CONTEXT", True, web_context="PRIVATE_WEB")
                self.assertFalse(reason)
                self.assertNotIn("PRIVATE_", prompt)
                self.assertEqual(prompt, coding_prompt(text, kind))
                payload = [json.loads(line) for line in prompt.splitlines() if line.startswith("{")]
                self.assertEqual(payload, [{"题面": text}])

    def test_language_and_standard_input_survive_prompt_assembly(self):
        text = "从标准输入读取两个整数，输出它们的和。"
        prompt = coding_prompt(text, "short", "Rust")
        self.assertIn("Rust", prompt)
        self.assertIn(text, prompt)


class TechnicalReferenceTests(unittest.TestCase):
    def test_lookup_by_position_does_not_request_frequency_notes(self):
        self.assertEqual(technical_notes("查找序列中目标元素第一次出现的位置？"), ("", ""))
        note, sources = technical_notes("如何统计整数序列中每个值的出现次数？")
        self.assertIn("频次", note)
        self.assertIn(note, sources)

    def test_focus_beats_unrelated_transport_history(self):
        focus = "环形队列的读写指针如何区分空和满？"
        note, sources = technical_notes(focus + " 串口数据消息怎样按字节分隔？", focus=focus)
        self.assertIn("取模", note)
        self.assertIn("循环队列", sources)
        self.assertNotIn("字节流分帧", sources)

    def test_conversion_corrects_inconsistent_units_without_matching_rates(self):
        check = unit_check("5字节等于多少位？")
        self.assertIsNotNone(check)
        self.assertIn("40 位", checked_conversion(check, "5字节是5位。"))
        self.assertIsNone(unit_check("5字节每秒等于多少位每秒？"))


if __name__ == "__main__":
    unittest.main()
