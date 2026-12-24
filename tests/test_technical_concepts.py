"""Offline checks for compact engineering context, source attribution and scope."""
import unittest
from urllib.parse import urlparse

from copilot.engine import automatic_answer_deferred_reason, question_scope
from copilot.reference import SHORT_READ_GUIDE, technical_notes
from copilot.storage import Interview


def spoken(*questions):
    session = Interview()
    for q in questions:
        session.question(q)["origin"] = "语音识别 · 自动问答"
    return session


class TechnicalConcepts(unittest.TestCase):
    def test_protocol_constraints_are_context_not_assumed_transport(self):
        for q in ("HTTP Range 如何标识区间？", "断点续传能不能用弱 ETag？"):
            notes, source = technical_notes(q)
            self.assertIn("强 ETag", notes)
            self.assertIn("rfc9110", source)
        for q in ("FTP 断点续传如何实现？", "你的项目中用过 HTTP Range 吗？", "HTTP 缓存时间如何设置？"):
            self.assertNotIn("HTTP 范围请求语义", technical_notes(q)[1])

    def test_tech_facets_do_not_need_a_specific_sentence(self):
        for q, name in (("如何选择看门狗的刷新周期？", "任务看门狗"),
                        ("低通滤波和采样有什么关系？", "抗混叠"),
                        ("订单重复提交怎么办？", "幂等请求")):
            self.assertIn(name, technical_notes(q)[1])

    def reference(self, question, *expected, prior=""):
        scope = " ".join(filter(None, (question, prior)))
        note, refs = technical_notes(scope, focus=question)
        self.assertTrue(note)
        self.assertLessEqual(len(note), 220)
        for word in expected:
            self.assertIn(word, note)
        for part in note.splitlines():
            self.assertIn(part, refs)
        links = [urlparse(line) for line in refs.splitlines() if line.startswith("https://")]
        self.assertEqual(len(links), len(note.splitlines()))
        for url in links:
            self.assertIn(url.hostname, {
                "www.analog.com", "www.raspberrypi.com", "onlinedocs.microchip.com",
                "www.freertos.org", "github.com", "docs.espressif.com", "docs.zephyrproject.org",
                "docs.arduino.cc", "www.ti.com", "www.st.com", "toshiba.semicon-storage.com",
            })
            if url.hostname == "github.com":
                self.assertTrue(url.path.startswith("/FreeRTOS/"))
        return note

    def test_serial_electrical_timing_and_error_check_are_separate(self):
        wiring = self.reference("两块板的串口怎么接线？", "交叉", "GND", "电平")
        self.assertNotIn("时间片", wiring)
        timing = self.reference("异步串行通信时收发时钟误差大，会怎样？", "采样点", "停止位")
        self.assertNotIn("帧头", timing)
        self.reference("波特率不匹配为什么会乱码？", "一帧", "位宽")
        parity = self.reference("USART 校验位能发现两个位同时翻转吗？", "偶数位翻转会漏检", "奇数位")
        self.assertNotIn("重新找帧头", parity)

    def test_timing_sensitive_output(self):
        self.reference("在中断里调用 printf 会有什么影响？", "格式化", "后台任务", "最坏延迟")
        self.reference("串口日志积压会怎样？", "队列满", "丢弃")

    def test_rtos_ready_inversion_and_progress(self):
        self.reference("FreeRTOS 的时间片调度适用于哪些任务？", "就绪", "同优先级", "阻塞")
        inversion = self.reference("RTOS 怎么避免优先级反转？", "持锁者", "中优先级", "二值信号量")
        self.assertNotIn("节拍轮转", inversion)
        self.reference("系统任务卡住时定时中断还在喂看门狗，会出什么问题？", "进度", "按期", "掩盖")

    def test_analog_filter_and_input_settling(self):
        self.reference("ADC 采样频率与输入带宽有什么关系？", "两倍", "过渡带", "采样前")
        self.reference("给高阻信号源做模数转换，采样时间怎么设？", "采样电容", "延长", "吞吐量")
        self.reference("无源 RC 低通的截止频率怎么求？", "1/(2πRC)", "0.707")

    def test_button_edges_and_driver_tradeoffs(self):
        self.reference("机械按键按一次却触发了好几次，如何解决？", "重新计时", "松开")
        hw = self.reference("开关按键如何用硬件消抖？", "施密特", "RC")
        self.assertNotIn("周期读取", hw)
        self.reference("三极管和 MOS 管的开关驱动有什么不同？", "基极", "栅源电压", "导通电阻")

    def test_focused_followups(self):
        self.reference("那要是两位同时翻转呢？", "漏检", prior="串口为什么有奇偶校验？")
        self.reference("那只用数字滤波行不行？", "重叠", prior="为什么 ADC 前要做抗混叠？")
        self.reference("如果只在定时器中断里喂呢？", "掩盖", prior="看门狗怎么监测多个任务？")
        self.reference("那换成硬件呢？", "施密特", prior="机械按键如何软件消抖？")
        more = self.reference("ADC 的采样时间怎么选？", "源阻抗", prior="串口为什么要共地？")
        self.assertNotIn("UART", more)

    def test_named_objects_displace_old_topics_but_preserve_comparisons(self):
        for prior, current, excluded in (
            ("串口有奇偶校验吗？", "那 SPI 呢？", "字节流分帧"),
            ("说说 UART 接线。", "I2C 怎么接地？", "UART"),
            ("FreeRTOS 如何调度？", "Linux 时间片怎么算？", "FreeRTOS"),
            ("看门狗怎么喂？", "心跳包超时怎么判定？", "看门狗"),
            ("机械按键用什么方式消抖？", "软件工程有哪些阶段？", "按键"),
        ):
            with self.subTest(current=current):
                scope = current + " " + prior
                self.assertNotIn(excluded, technical_notes(scope, focus=current)[1])
        q = "那和 SPI 有什么区别？"
        note, _ = technical_notes(q + " 说说 UART。", focus=q)
        self.assertIn("UART", note)
        self.assertIn("SPI", note)

    def test_live_question_scope_and_personal_boundary(self):
        s = spoken("串口用哪两根线？", "那还要共地吗？")
        scope, _, personal = question_scope(s, 1)
        self.assertFalse(personal)
        self.assertIn("GND", technical_notes(scope, focus=s.turns[-1]["q"])[0])
        self.assertFalse(automatic_answer_deferred_reason(s, 1))
        for q in ("你的项目中 ADC 的实际采样率是多少？", "你在项目里串口的波特率是多少？"):
            with self.subTest(q=q):
                self.assertTrue(automatic_answer_deferred_reason(spoken(q), 0))
                self.assertFalse(technical_notes(q)[0])

    def test_unrelated_domains_and_existing_references(self):
        for q in ("前端按钮怎么防抖？", "相机的防抖功能怎么实现？", "该怎么安排任务优先级？",
                  "CAN 总线波特率不一致会怎样？", "日志服务怎么减少延迟？", "软件怎么设计？",
                  "这次面试的通过率有多高？", "采样调查的样本怎么分配？"):
            with self.subTest(q=q):
                self.assertEqual(technical_notes(q), ("", ""))
        self.assertIn("拼接", technical_notes("串口半包如何分帧？")[0])
        self.assertIn("32 位", technical_notes("FreeRTOS 的队列与任务通知如何选？")[0])
        self.assertIn("SPI", technical_notes("UART 和 SPI 有什么不同？")[0])
        self.assertEqual(technical_notes("接收一条消息为何要分几次才完整？")[0], SHORT_READ_GUIDE)


if __name__ == "__main__":
    unittest.main()
