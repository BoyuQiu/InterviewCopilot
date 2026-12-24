"""Synthetic logits only. No speech files, installed models or external services."""
import unittest
from unittest.mock import Mock, patch

import numpy as np

from copilot import acoustic
from copilot.asr import Terminology


def review(primary, secondary, contenders):
    symbols = list(dict.fromkeys(["<blank>", "<s>", "</s>"] + list(secondary)
                                + [c for _, c, _ in contenders]))
    symbols.extend(["<unused>"] * 24)
    scores = np.full((1, len(secondary), len(symbols)), -30., dtype=np.float32)
    for i, token in enumerate(secondary):
        scores[0, i, symbols.index(token)] = 0
    for i, token, gap in contenders:
        scores[0, i, symbols.index(token)] = -gap
    session = Mock()
    session.run.return_value = (scores, [len(secondary)])
    with patch.object(acoustic, "decoder", return_value=(session, (), symbols)), \
            patch.object(acoustic, "features", return_value=np.zeros((2, 560), np.float32)):
        return acoustic.review(primary, np.empty(0, dtype=np.float32).view(acoustic.FinalPCM))


class MixedAcousticReview(unittest.TestCase):
    def test_acoustic_support_required_for_each_character(self):
        primary = "串 Q发送消息会阻塞吗"
        other = "换q发送消息会阻塞吗"
        entries = [(0, "串", 1.), (1, "口", 1.5)]
        result = review(primary, other, entries)
        self.assertEqual(str(result), primary)
        self.assertEqual(acoustic.select(result), "串口发送消息会阻塞吗")
        self.assertEqual(acoustic.select(result, protected={"串q"}), primary)
        self.assertIn("自定义", Terminology("Q=自定义").fix(result))
        for weak in (entries[:1], entries[1:], [(0, "串", 1.), (1, "口", 7.)]):
            self.assertEqual(acoustic.select(review(primary, other, weak)), primary)

    def test_alignment_ignores_one_unrelated_token_but_keeps_original_tail(self):
        primary = "缓冲Q接收数据时会溢出吗"
        other = "缓冲q接收数据时会溢出"
        self.assertEqual(acoustic.select(review(primary, other, [(2, "区", 1.)])),
                         "缓冲区接收数据时会溢出吗")
        self.assertEqual(acoustic.select(review(primary, "缓冲q发送数据时会溢出", [(2, "区", 1.)])),
                         primary)

    def test_no_model_call_for_acronyms_variables_or_missing_anchor(self):
        with patch.object(acoustic, "decoder") as decoder:
            for text in ("Q接收数据时会怎样", "Q值怎么测量", "串Q值影响通信吗", "串 Q 通道接收数据",
                         "串QA发送数据", "串Q1接收消息", "I/Q信号怎么处理", "QPSK通信原理", "FPGA串口怎么用"):
                result = acoustic.review(text, np.empty(0, dtype=np.float32).view(acoustic.FinalPCM))
                self.assertEqual(acoustic.select(result), text)
            decoder.assert_not_called()

    def test_second_pass_optional_and_original_chinese_path_preserved(self):
        phrase = "串 Q发送消息会阻塞吗"
        with patch.object(acoustic, "decoder", return_value=None):
            self.assertEqual(acoustic.review(phrase, np.empty(0).view(acoustic.FinalPCM)), phrase)
        text = "串口接收数据时如何处理"
        self.assertEqual(acoustic.select(review(text, text, [])), text)
