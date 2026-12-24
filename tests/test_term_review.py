"""Synthetic recognizer scores only. No audio, user data or remote services."""
import unittest
import numpy as np

from copilot import acoustic


def review(first, second, intended, gap=1.):
    text = acoustic.Hypotheses(first)
    text.best = second
    text.alternatives = [{c: (0, 0.), " ": (1, 8.)} for c in second]
    for row, char in zip(text.alternatives, intended):
        row.setdefault(char, (1, 2.))
    symbols = ["<blank>", *dict.fromkeys(first+intended)]
    rows = np.full((len(first), len(symbols)), -45.)
    for row, a, b in zip(rows, first, intended):
        row[symbols.index(b)] = -gap
        row[symbols.index(a)] = 0.
    return acoustic.review_terms(text, None, lambda _: (rows, symbols))


class ReviewTests(unittest.TestCase):
    def test_direction_preserves_grammar_and_requires_topic(self):
        first = "重复时选最又侧元素吗"
        second = "重复时选最右侧的元素吗"
        expected = "重复时选最右侧元素吗"
        result = review(first, second, expected)
        self.assertEqual(acoustic.select(result, recent="数据结构"), expected)
        self.assertEqual(acoustic.select(result), first)
        self.assertEqual(acoustic.select(result, protected=("又侧",), recent="数据结构"), first)

    def test_existing_direction_and_low_confidence(self):
        second = "查找最左边的位置"
        for first, gap in [("查找最右边的位置", 1.), ("查找最走边的位置", 10.)]:
            self.assertEqual(acoustic.select(review(first, second, second, gap)), first)

    def test_storage_needs_preceding_context(self):
        first = "还需要村处空间吗"
        expected = "还需要存储空间吗"
        result = review(first, "还需要村储空间吗", expected)
        self.assertEqual(acoustic.select(result, recent="数据结构"), expected)
        self.assertEqual(acoustic.select(result), first)

    def test_comparison_only_changes_supported_span(self):
        first = "链表元素的纸相瞪就对吗"
        expected = "链表元素的值相等就对吗"
        result = review(first, "链表元素的值相等就兑吗", expected)
        self.assertEqual(acoustic.select(result), expected)

    def test_quantity_negation_and_existing_comparison(self):
        for raw, candidate in (("双片机重启", "单片机重启"),
                               ("两片机重启", "单片机重启"),
                               ("链表的键相等", "链表的值相等"),
                               ("链表的值不同", "链表的值相同")):
            self.assertEqual(acoustic.select(review(raw, candidate, candidate)), raw)

    def test_hardware_requires_context(self):
        first = "电源接上丹片机"
        expected = "电源接上单片机"
        self.assertEqual(acoustic.select(review(first, "电源接上胆片机", expected)), expected)
        self.assertEqual(acoustic.select(review("丹片机", "胆片机", "单片机")), "丹片机")


class ResourceTests(unittest.TestCase):
    def test_resource_limit(self):
        raw = "假如闻件非常大折么加载到缓存"
        expected = "假如文件非常大怎么加载到缓存"
        y = review(raw, "假如文本非常大怎么加载到缓存", expected)
        self.assertEqual(acoustic.select(y), expected)
        self.assertEqual(acoustic.select(y, protected=("闻件",)), raw)

    def test_limit_needs_both_models(self):
        raw = "如果蚊件过多怎么压缩"
        expected = "如果文件过多怎么压缩"
        self.assertEqual(acoustic.select(review(raw, raw, expected)), raw)
        self.assertEqual(acoustic.select(review(raw, expected, expected, gap=9)), raw)

    def test_explicit_nouns_are_protected(self):
        for word in ["附件", "软件", "邮件", "硬件", "条件", "零件"]:
            raw = word + "过多怎么统计"
            other = "文件过多怎么统计"
            self.assertEqual(acoustic.select(review(raw, other, other)), raw)

    def test_memory_requires_capacity_clause(self):
        raw = "排序时内寸也不够"
        other = "排序时内存也不够"
        self.assertEqual(acoustic.select(review(raw, other, other)), other)
        raw = "排序时内层需要检查"
        other = "排序时内存需要检查"
        self.assertEqual(acoustic.select(review(raw, other, other)), raw)


class LockReviewTests(unittest.TestCase):
    def test_step_needs_action_and_support(self):
        first = "对更新的这一部嘉锁"
        second = "对更新的这一步嘉锁"
        expected = "对更新的这一步加锁"
        self.assertEqual(acoustic.select(review(first, second, expected)), expected)
        self.assertEqual(acoustic.select(review(first, second, expected, gap=8)), first)
        for a,b in [("为柜子那一部嘉锁", "为柜子那一步嘉锁"),
                    ("对更新的这一部解锁", "对更新的这一步解锁")]:
            self.assertEqual(acoustic.select(review(a,b,a[:-3]+"步加锁")), a)
