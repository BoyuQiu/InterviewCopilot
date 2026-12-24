"""No devices, models or network."""
import unittest

from copilot.reference import technical_notes


class TransportScope(unittest.TestCase):
    def test_unknown_interface_is_conditional(self):
        for q in ("一条消息为什么要读好几次才完整？", "数据要分批接收，如何组装？", "接收数据时每次只能收到一部分，该怎么处理？"):
            notes, source = technical_notes(q, focus=q)
            self.assertIn("如果提供的是字节流", notes)
            self.assertIn("缓存", notes)
            self.assertIn("read.html", source)
            self.assertNotRegex(notes, r"串口|网卡|分片|硬件")

    def test_explicit_protocol_or_unrelated_question_does_not_use_fallback(self):
        for term in ("UDP", "TCP", "Modbus", "CAN", "指定协议", "蓝牙", "消息队列", "数据报", "UART", "串口"):
            notes, _ = technical_notes(term + "消息为什么要分几次读取？")
            self.assertNotIn("如果提供的是字节流", notes)
        self.assertFalse(technical_notes("多次处理数据如何去重？")[0])
        self.assertFalse(technical_notes("为什么要多次读取寄存器数据？")[0])
