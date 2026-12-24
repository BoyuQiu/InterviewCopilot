"""本地技术简答的正反例，所有输入均为合成文本。"""
import unittest

from copilot.generation import verify_brief
from copilot.reference import technical_notes


class BriefQuality(unittest.TestCase):
    def check_answers(self, title, notes, good, bad):
        self.assertTrue(notes)
        self.assertEqual(verify_brief(title, notes, notes), notes)
        for answer in good:
            with self.subTest(answer=answer):
                self.assertNotEqual(notes, answer)
                self.assertEqual(verify_brief(title, notes, answer), answer)
        for answer in bad:
            with self.subTest(answer=answer):
                self.assertNotEqual(notes, answer)
                self.assertEqual(verify_brief(title, notes, answer), notes)

    def test_timing_tolerance_depends_on_sampling_window(self):
        notes, _ = technical_notes("只差少许呢 UART 波特率不同会怎样", focus="只差少许呢")
        self.assertIn("仍可能正确接收", notes)
        self.check_answers("UART 时钟偏差", notes, [
            "偏差很小，采样点仍在有效窗口内，就可能正常接收。",
            "还有可能正确接收，前提是累积误差没有使采样点偏离有效范围。",
            "误差小到采样点不会超出有效范围时，仍能正常接收。",
        ], [
            "偏差不大，可以正确接收。",
            "偏差使采样点越出窗口后也可能正常接收。",
            "误差使采样点落在有效窗口之外时仍能正常接收。",
            "偏差很小，采样点仍在有效窗口内，也不可能正确接收。",
            "采样点还在有效区间时一定能正确接收，不用考虑偏移。",
            "偏差很小，采样点仍在有效窗口内，就可能正常接收。下一题？我来回答。",
        ])

    def test_parity_requires_both_directions_in_one_group(self):
        notes, _ = technical_notes("串口奇偶校验能否检出位翻转？")
        self.check_answers("奇偶校验", notes, [
            "同一组内奇数个位出错能发现，偶数个位出错则检测不到。",
            "同一校验组里，偶数个比特翻转会漏检，而奇数个比特翻转可以检出。",
        ], [
            "同组内偶数位翻转不会漏检，奇数位翻转能检出。",
            "同组内偶数位翻转会漏检，奇数位翻转不能检出。",
            "同组内偶数位翻转会漏检，奇数位翻转能检出。校验位能纠正这些错误。",
            "同组内偶数位翻转校验位始终不变。奇数位翻转能检测到。",
            "多个不同校验组内一共偶数位翻转会漏检，奇数位翻转能检出。",
        ])

    def test_uncertain_lock_subject_stays_conditional(self):
        notes, _ = technical_notes("拿锁顺序固定行吗 两把锁卡住", focus="拿锁顺序固定行吗")
        self.assertIn("所有路径", notes)
        guard = "如果说的是并发程序里的锁，"
        condition = "以多线程互斥锁为例，"
        valid = "所有线程按统一顺序拿锁可避免循环等待，但持锁过久仍可能阻塞。"
        self.check_answers("锁顺序与等待", guard + notes, [condition + valid], [
            valid,
            "假设不是互斥锁，" + valid,
            condition + "固定顺序可以避免循环等待，但仍可能阻塞。",
            condition + valid.replace("可避免", "无法避免"),
            condition + valid.replace("仍可能阻塞", "不会再阻塞"),
        ])
        self.assertEqual(verify_brief("锁顺序与等待", notes, valid), valid)

    def test_physical_link_and_unrelated_topics(self):
        self.check_answers("单端 UART 接线", "参考", ["两板要共地，TX 接对方 RX。"], [
            "可以不用共地，TX 接 RX。",
            "两块板共地，TX 接 TX，RX 接 RX。",
        ])
        other = "采样偏差需要实测。"
        self.assertEqual(verify_brief("其他", "参考", other), other)


if __name__ == "__main__":
    unittest.main()
