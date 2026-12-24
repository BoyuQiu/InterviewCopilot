"""Synthetic classifier scores. No recordings or runtime models."""
from unittest.mock import patch
import unittest

import numpy as np

from copilot import acoustic, asr


def scores_for(tokens):
    alphabet = ["_", *dict.fromkeys(tokens), *(f"pad{i}" for i in range(20))]
    scores = np.full((len(tokens), len(alphabet)), -30., np.float32)
    for i, word in enumerate(tokens):
        scores[i, alphabet.index(word)] = 0.
    return scores, alphabet


class SecondaryReview(unittest.TestCase):
    def test_technical_subject_needs_both_models_and_precise_alignment(self):
        value = acoustic.Hypotheses("请问采杨")
        value.best = "请问彩样"
        value.alternatives = [{c: (0, 0.)} for c in value.best]
        value.alternatives[2]["采"] = (1, 1.)
        scores, alphabet = scores_for(str(value))
        alphabet.append("样")
        scores = np.pad(scores, ((0, 0), (0, 1)), constant_values=-30)
        with patch.object(asr, "_score_frames", return_value=(scores, alphabet)):
            self.assertEqual(acoustic.select(asr._rescore_subject(value, None)), "请问采杨")
            scores[-1, -1] = -1.
            result = asr._rescore_subject(value, None)
            self.assertEqual(acoustic.select(result), "请问采样")
            self.assertEqual(acoustic.select(result, protected={"采杨"}), "请问采杨")

    def test_no_extra_inference_for_unrelated_or_unambiguous_text(self):
        with patch.object(asr, "_score_frames") as frame:
            for phrase in ("请问怎么沟通？", "今天的天气", "讨论Q值", "现在换个问题"):
                self.assertEqual(asr._rescore_subject(phrase, None), phrase)
            frame.assert_not_called()

    def test_compound_must_match_both_ends_and_direction(self):
        raw = "如何配置高 X 玻器"
        compact = raw.replace(" ", "")
        slots = tuple(acoustic._compound_slots(compact))
        self.assertTrue(slots)
        for result in ("如何配置低通滤波器", "如何配置高通滤波器", "如何配置高通滤波机"):
            scores, alphabet = scores_for(result)
            reviewed = acoustic._mixed_review(raw, compact, slots, scores, alphabet)
            expected = result if result == "如何配置高通滤波器" else raw
            self.assertEqual(acoustic.select(reviewed), expected)

    def test_acronym_tokens_and_question_confidence(self):
        primary = "请问 A B 这么连接"
        compact = primary.replace(" ", "")
        scores, alphabet = scores_for(["请", "问", "a@@", "b", "怎", "么", "连", "接"])
        review = lambda: acoustic.select(acoustic._mixed_review(primary, compact, (), scores, alphabet))
        self.assertEqual(review(), "请问 A B 怎么连接")
        scores[4, 0] = -1.0
        self.assertEqual(review(), primary)
        scores[4, 0] = -10.
        alphabet[alphabet.index("b")] = "c"
        self.assertEqual(review(), primary)
