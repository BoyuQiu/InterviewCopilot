"""Synthetic turn scope and prompt only. No provider is called."""
import unittest

from copilot.engine import prompt_for, question_scope
from copilot.storage import Interview


def spoken(*questions):
    s = Interview()
    for q in questions:
        s.question(q)["origin"] = "语音识别 · 自动问答"
    return s


class CountingScope(unittest.TestCase):
    def test_grouping_survives_capacity_and_merge_questions(self):
        for key in ("域名", "字符", "编号"):
            first = f"如何统计每个{key}出现的次数？"
            second = f"如果{key}太多了，计数表存不下怎么办？"
            last = f"那相同的{key}跨分片如何合并？"
            s = spoken(first, second, last)
            for i in (1, 2):
                scope, follow, personal = question_scope(s, i)
                self.assertTrue(follow, scope)
                self.assertFalse(personal)
                self.assertIn(first, scope)
                self.assertIn(second, scope)
                p, reason = prompt_for(s, i, "short", "简洁", "", "", False, prior_api="mock")
                self.assertFalse(reason)
                self.assertIn(first, p)
                self.assertIn("恰好计入一次", p)
                self.assertIn("同键如何汇总", p)

    def test_new_subject_does_not_inherit_the_counting_task(self):
        for first, second in (
            ("如何统计每个字符出现次数？", "如果电机异常发热怎么排查？"),
            ("摄像头画面卡顿怎么检查？", "要是不同的域名太多放不下如何解决？"),
            ("如何统计每个编号出现次数？", "换个话题，数据库怎么设计索引？"),
        ):
            s = spoken(first, second)
            self.assertFalse(question_scope(s, 1)[1])
            p = prompt_for(s, 1, "short", "简洁", "", "", False, prior_api="mock")[0]
            self.assertNotIn("同键如何汇总", p)
