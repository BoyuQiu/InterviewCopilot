"""Model frame selection uses artificial scores. No audio or model files are required."""
from unittest import TestCase
from unittest.mock import patch

import numpy as np

from copilot import acoustic, asr
from copilot.generation import echoed_request, short_technical_prompt
from copilot.precise_answers import spoken_only
from copilot.reference import technical_notes


class FrameScoring(TestCase):
    def frame(self, first="串", delta=1., leader="▁Q", next_token="口"):
        tokens = ["<unk>", "<|zh|>", "▁Q", "口", "串", "发", "送", "信", "号", "的", "吗"]
        sequence = ["<|zh|>", first, first, "<unk>", leader, "发", "送", "信", "号"]
        scores = np.full((len(sequence), len(tokens)), -20., np.float32)
        for i, item in enumerate(sequence):
            scores[i, tokens.index(item)] = 0
        scores[4, tokens.index(next_token)] = -delta
        return scores, tokens

    def test_same_frame_single_character(self):
        slot = acoustic._mixed_slot("串 Q发送信号")
        self.assertEqual(asr._ctc_choice(slot, *self.frame()), "串口发送信号")
        self.assertEqual(asr._ctc_choice(slot, *self.frame(leader="口", next_token="▁Q")), "串口发送信号")
        self.assertIsNone(asr._ctc_choice(slot, *self.frame(first="的")))
        self.assertIsNone(asr._ctc_choice(slot, *self.frame(delta=6.)))
        scores, tokens = self.frame(delta=8.)
        scores[6, tokens.index("口")] = -.1  # different frame
        self.assertIsNone(asr._ctc_choice(slot, scores, tokens))

    def test_default_sensevoice_without_paraformer_or_answer(self):
        scores, tokens = self.frame()
        from unittest.mock import Mock
        session = Mock()
        session.run.return_value = [scores[None]]
        pcm = np.zeros(16000, dtype=np.float32).view(acoustic.FinalPCM)
        with patch.object(asr, "_sense_scores", return_value=(session, (), tokens, {})), \
                patch.object(asr, "recognizer"), patch.object(asr, "_read_stream", return_value="串 Q发送信号"), \
                patch.object(acoustic, "features", return_value=np.zeros((6, 560), "f")), \
                patch.object(acoustic, "decoder", return_value=None):
            self.assertEqual(asr.recognize(np.asarray(pcm)), "串 Q发送信号")
            session.run.assert_not_called()
            result = asr.recognize(pcm)
            self.assertEqual(result, "串口发送信号")
            self.assertIn("自选", asr.Terminology("Q=自选").fix(result))
            session.run.side_effect = MemoryError
            self.assertEqual(asr.recognize(pcm), "串 Q发送信号")

    def test_unrelated_technical_letter_and_control_words(self):
        with patch.object(asr, "_sense_scores") as decode:
            for value in ("谐振电路的 Q 值", "定义 Q 函数", "串 QPS 数据", "Q 接收字符", "串 Q 值怎么求", "串 Q1接收信号"):
                self.assertIsNone(asr._rescore_letter(value, np.zeros(400).view(acoustic.FinalPCM)))
            decode.assert_not_called()

    def test_no_reversal_or_spurious_window(self):
        for raw, best, start, repl in (("滤掉高频信号", "滤掉低频信号", 2, "低"),
                                       ("山口的波特率不同", "窗口的波特率不同", 0, "窗")):
            text = acoustic.Hypotheses(raw)
            text.best = best
            text.alternatives = [{c: (0, 0.)} for c in raw]
            text.alternatives[start][repl] = (0, 0.)
            self.assertEqual(acoustic.select(text), raw)


class LocalTechnicalOutput(TestCase):
    def test_conditional_reference_and_format(self):
        self.assertIn("假设", short_technical_prompt("分析一次异常请求", ""))
        self.assertTrue(echoed_request('{"问题":"…","用户作答":""}'))
        self.assertEqual(spoken_only('{"结论":"阻塞","原因":"缓冲已满"}', "写不进数据怎么办"), "阻塞。缓冲已满")
        self.assertEqual(spoken_only('{"结论":"阻塞"}', "请用 JSON"), '{"结论":"阻塞"}')

    def test_trusted_reference_replaces_reversed_or_missing_conditions(self):
        from copilot.generation import verify_brief
        for title, text in (("奇偶校验", "同一组内两位翻转一定能检出。"),
                            ("奇偶校验", "偶数位翻转时不会漏检，因为奇偶性不变。"),
                            ("优先级反转与继承", "通过二值信号量提高持锁者优先级，减少中优先级任务抢占。"),
                            ("单端 UART 接线", "两个引脚就够了。"),
                            ("谐振与品质因数", "画面更清晰。")):
            self.assertEqual(verify_brief(title, "reference", text), "reference")
            self.assertEqual(verify_brief("other", "reference", text), text)
        text = "持锁任务会临时继承，使中优先级任务无法干扰。二值信号量不支持优先级继承。"
        self.assertEqual(verify_brief("优先级反转与继承", "临时继承", text), text)

    def test_task_health_and_verification_followups(self):
        text, _ = technical_notes("如何监控不同周期线程的存活状态？")
        self.assertIn("截止时间", text)
        self.assertNotIn("喂狗", text)
        context = " UART 波特率不一致会怎样"
        a = technical_notes("如果只差少许呢" + context, focus="如果只差少许呢")[0]
        b = technical_notes("能否验证接收到的内容" + context, focus="能否验证接收到的内容")[0]
        self.assertNotEqual(a, b)
        self.assertIn("误码", b)

    def test_data_queries_keep_the_followup_specific(self):
        notes = technical_notes("并列时如何处理 查询每组最新记录", focus="并列时如何处理")[0]
        self.assertIn("唯一键", notes)
        self.assertNotIn("COUNT(*)", notes)
        self.assertNotIn("ROW_NUMBER", technical_notes("数组重复元素怎么数")[0])
        self.assertNotIn("幂等键", technical_notes("文件如何重复读取")[0])
