"""Synthetic logits and conversational state only. No devices, audio assets or services."""
from unittest.mock import patch
import unittest

import numpy as np

from copilot import acoustic, asr


RAW = "假如不能让线城去等带您应该折么解觉"
OTHER = "假如不能让线程去等戴您应该折么解决"
EXPECTED = "假如不能让线程去等待您应该怎么解决"


def hypothesis(first=RAW, second=OTHER):
    result = acoustic.Hypotheses(first)
    result.best = second
    result.alternatives = [{char: (0, 0.)} for char in second]
    for i, (a, b) in enumerate(zip(second, EXPECTED)):
        if a != b:
            result.alternatives[i][b] = (1, 2.)
    return result


def frames(pause=True):
    symbols = ["<blank>", *dict.fromkeys(RAW + EXPECTED)]
    rows = []
    for i, c in enumerate(RAW):
        if pause and c == "您":
            for _ in range(7):
                blank = np.full(len(symbols), -20.)
                blank[0] = 0
                rows.append(blank)
        row = np.full(len(symbols), -20.)
        row[symbols.index(c)] = 0.
        if c != EXPECTED[i]:
            row[symbols.index(EXPECTED[i])] = -1.
        rows.append(row)
    return np.array(rows), symbols


def checked(posterior=None):
    with patch.object(asr, "_score_frames", return_value=posterior or frames()), \
            patch("soxr.resample", return_value=np.empty(0)):
        return asr._review_constraint(hypothesis(), np.empty(0))


class ConditionalReview(unittest.TestCase):
    def test_reliable_candidates_and_same_speaker_topic_are_required(self):
        result = checked()
        self.assertEqual(str(result), RAW)
        terms = asr.Terminology()
        terms.fix("多线程通信", source="system", timestamp=2)
        self.assertNotIn(EXPECTED, terms.fix(result, source="mic", timestamp=3))
        self.assertEqual(terms.fix(result, source="system", timestamp=4), EXPECTED + "？")
        self.assertNotIn(EXPECTED, terms.fix(result, source="system", timestamp=25))

    def test_no_context_wrong_topic_and_user_alias_are_preserved(self):
        result = checked()
        selected = RAW.replace("线城", "线程")
        for recent, keys in (("", set()), ("测温", set()), ("并发", {"等带"})):
            self.assertEqual(acoustic._confirmed_constraint(result, selected, recent, keys), selected)

    def test_no_pause_missing_score_or_uncertain_question_retains_original(self):
        self.assertFalse(hasattr(checked(frames(False)), "constraint"))
        scores, symbols = frames()
        scores[:, symbols.index("怎")] = -15
        self.assertFalse(hasattr(checked((scores, symbols)), "constraint"))
        result = hypothesis()
        result.alternatives[RAW.index("折")]["怎"] = (4, 7.)
        self.assertIsNone(acoustic._conditional_candidate(result))

    def test_intact_statements_and_personal_topics_do_not_trigger_redecode(self):
        examples = ["如果不能让线程去等待您应该这么解决", RAW.replace("假如不能让", "假如不能让项目中的"),
                    RAW.replace("等带", "等待"), RAW.replace("解觉", "解决"), RAW.replace("等带", "两次")]
        with patch.object(asr, "_score_frames") as score:
            for raw in examples:
                second = OTHER.replace("假如不能让", "假如不能让项目中的") if "项目" in raw else OTHER
                result = hypothesis(raw, second)
                reviewed = asr._review_constraint(result, np.empty(0))
                self.assertFalse(hasattr(reviewed, "constraint"))
            score.assert_not_called()
