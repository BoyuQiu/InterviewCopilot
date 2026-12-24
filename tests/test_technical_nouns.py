"""Reuse synthetic posteriors to exercise context gating without loading models."""
import unittest

from copilot import acoustic


def review(first, second, alternatives=(), protected=()):
    text = acoustic.Hypotheses(first)
    text.best = second
    text.alternatives = [{c: (0, 0.)} for c in second]
    for pos, c, rank, gap in alternatives:
        text.alternatives[pos][c] = rank, gap
    return acoustic.select(text, protected=protected)


class TechnicalNouns(unittest.TestCase):
    def test_metric_needs_trend_or_quantity(self):
        self.assertEqual(review("显存暂用持续增加", "显存占用持续增加"), "显存占用持续增加")
        self.assertEqual(review("显存占用持续增加", "内存占用持续增加"), "显存占用持续增加")
        self.assertEqual(review("先申请显存再用指针读", "先申请显存占用指针读"), "先申请显存再用指针读")

    def test_signal_requires_anchor_and_no_conflicting_context(self):
        self.assertEqual(review("参考时中发生漂移", "参考时钟发生漂移"), "参考时钟发生漂移")
        self.assertEqual(review("参考时中发生漂移", "参考时钟发生偏移"), "参考时中发生漂移")
        self.assertEqual(review("时中发生漂移", "时钟发生漂移"), "时中发生漂移")
        self.assertEqual(review("参考时中发生漂移", "参考时钟发生漂移", protected={"时中"}), "参考时中发生漂移")

    def test_image_action_requires_close_candidates_and_disagreement(self):
        extra = [(0, "图", 1, 1.2), (1, "像", 2, 2.1)]
        self.assertEqual(review("途向旋转后如何处理", "涂相旋转后如何处理", extra), "图像旋转后如何处理")
        self.assertEqual(review("途向旋转后如何处理", "涂相旋转后如何处理", extra[:1]), "途向旋转后如何处理")
        self.assertEqual(review("途向旋转后如何处理", "途向旋转后如何处理", extra), "途向旋转后如何处理")
        self.assertEqual(review("一张缩放之后", "涂相缩放之后", extra), "一张缩放之后")

    def test_transfer_needs_acoustic_support_and_protects_real_literature(self):
        self.assertEqual(review("上传文鉴失败", "上传文剑失败", [(3, "件", 1, 2.)]), "上传文件失败")
        self.assertEqual(review("上传文鉴失败", "上传文剑失败"), "上传文鉴失败")
        self.assertEqual(review("上传文献失败", "上传文剑失败", [(3, "件", 1, 2.)]), "上传文献失败")
