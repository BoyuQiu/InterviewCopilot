"""Synthetic projection tests for the OCR postprocessor, without a model download."""

import unittest

import numpy as np

from copilot.ocr import _restore_digit_spaces


def restore(text, gaps, *, score=0.99, dark=False, label_width=0, width=12):
    """Draw one ink column group per glyph. A glyph is 20 pixels high."""
    widths = [width] * (len(gaps) + 1)
    widths[:label_width] = [18] * label_width
    image = np.full((28, 10 + sum(widths) + sum(gaps), 3), 255, dtype=np.uint8)
    x = 5
    for i, glyph_width in enumerate(widths):
        image[4:24, x:x + glyph_width] = 0
        x += glyph_width
        if i < len(gaps):
            x += gaps[i]
    h, w = image.shape[:2]
    box = ((0, 0), (w, 0), (w, h), (0, h))
    return _restore_digit_spaces(255 - image if dark else image, box, text, score)


class DigitSpacingTests(unittest.TestCase):
    def test_groups_keep_leading_zeroes_and_existing_spaces(self):
        for dark in (False, True):
            with self.subTest(dark=dark):
                result = restore("0032 86", [3, 15, 3, 12, 3], dark=dark)
                self.assertEqual(result, "00 32 86")

    def test_labeled_line_requires_a_visible_boundary(self):
        for label in ("样例输入", "输出样例", "Input:", "Output"):
            with self.subTest(label=label):
                gaps = [2] * (len(label) - 1)
                value = label + "1188"
                self.assertEqual(restore(value, gaps + [12, 3, 15, 3], label_width=len(label)),
                                 label + " 11 88")
                self.assertEqual(restore(value, gaps + [3, 3, 15, 3], label_width=len(label)), value)

    def test_single_numbers_and_narrow_digits_remain_intact(self):
        self.assertEqual(restore("1234567890", [3] * 9), "1234567890")
        self.assertEqual(restore("111111", [10] * 5, width=5), "111111")

    def test_uncertain_geometry_or_score_keeps_original(self):
        self.assertEqual(restore("1206", [15, 15]), "1206")  # too few glyphs
        self.assertEqual(restore("1206", [3, 15, 3], score=0.73), "1206")
        self.assertEqual(restore("1 206", [3, 15, 3]), "1 206")  # conflicts with OCR
        self.assertEqual(restore("1206", [3, 15, 8]), "1206")  # ambiguous third gap

    def test_signed_decimal_and_other_text_are_not_reformatted(self):
        for value in ("-103", "1.25", "2e10", "v123", "日期2024"):
            with self.subTest(value=value):
                self.assertEqual(restore(value, [14] * (len(value) - 1)), value)


if __name__ == "__main__":
    unittest.main()
