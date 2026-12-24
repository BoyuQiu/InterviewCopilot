"""Synthetic scores, no model assets or user audio required."""
import unittest

from copilot import acoustic, audio, wav_import


def hypothesis(text, word, rank=2, gap=3.0):
    value = acoustic.Hypotheses(text)
    value.best = text
    value.alternatives = [{char: (0, 0.)} for char in text]
    for row, expected in zip(value.alternatives[-len(word):], word):
        row.setdefault(expected, (rank, gap))
    return value


def transcribe(*entries, words=""):
    rows = [(item, 10, when) for item, when in entries]
    return [item[0] for item in wav_import._finish(
        rows, audio.Terminology(words), audio.EchoFilter(), lambda: False)]


class TopicTests(unittest.TestCase):
    def test_future_domain_can_support_an_acoustic_candidate(self):
        speech = hypothesis("哪些地方需要家锁", "加锁")
        rows = transcribe((speech, 1), ("进程共享内存", 6))
        self.assertEqual(rows[0], "哪些地方需要加锁？")

    def test_no_candidate_no_replacement(self):
        rows = transcribe(("哪些地方需要家锁", 1), ("进程共享内存", 6))
        self.assertEqual(rows[0], "哪些地方需要家锁？")

    def test_no_cross_topic_borrowing(self):
        for extras in [
            [("进程通信", 16)],
            [("换个话题", 3), ("进程通信", 6)],
            [("数据库", 3), ("进程通信", 6)],
        ]:
            with self.subTest(extras=extras):
                speech = hypothesis("哪些地方需要家锁", "加锁")
                self.assertEqual(transcribe((speech, 1), *extras)[0], "哪些地方需要家锁？")

    def test_grammar_and_protected_words(self):
        topic = ("数据库设计", 5)
        for phrase, words, result in [
            ("需要维护索音", "", "需要维护索引。"),
            ("需要维护索音", "索音", "需要维护索音。"),
            ("他决定索性", "", "他决定索性。"),
        ]:
            with self.subTest(phrase=phrase, words=words):
                speech = hypothesis(phrase, "索引", rank=5, gap=7.)
                self.assertEqual(transcribe((speech, 1), topic, words=words)[0], result)
