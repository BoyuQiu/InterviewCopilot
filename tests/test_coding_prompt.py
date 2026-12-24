"""Synthetic code-format requests, no GUI or model dependencies."""
import unittest

from copilot.engine import coding_prompt, prompt_for
from copilot.storage import Interview


class CodeFormatTests(unittest.TestCase):
    def test_explicit_line_wins_over_generic_explanation(self):
        for kind in ("short", "detail"):
            for operation in ("差", "和", "积"):
                text = f"用Python写函数，返回两个整数的{operation}。只输出一行代码。 题号 567270"
                with self.subTest(kind=kind, operation=operation):
                    prompt = coding_prompt(text, kind)
                    self.assertIn("只输出一行", prompt)
                    self.assertIn("def solve(a, b): return", prompt)
                    self.assertNotIn("567270", prompt)
                    self.assertNotIn("复杂度", prompt)
                    self.assertNotIn("JSON", prompt)

    def test_signature_and_stdio(self):
        for instruction, expected in (
            ("只写一行 Python 代码：定义函数 combine(x, y)，返回二者的和。",
             "def combine(x, y): return"),
            ("Python 实现 def f(values):，返回最大值。仅给一行代码。",
             "def f(values): return"),
            ("只给代码。用 Rust 从标准输入读取数字，输出平方。", "从标准输入读取"),
        ):
            with self.subTest(text=instruction):
                prompt = coding_prompt(instruction, "short")
                self.assertIn(expected, prompt)
                self.assertNotIn("def solve", prompt)
                self.assertNotIn("Markdown 分节", prompt)

    def test_program_output_and_reference_to_code_do_not_override_default(self):
        for text in ("程序只输出一行结果。", "请分析以下一行代码的作用。", "找出题号 123 的记录。"):
            prompt = coding_prompt(text, "short")
            self.assertIn("复杂度", prompt)
            self.assertIn(text, prompt)

    def test_code_only_still_uses_only_the_current_problem(self):
        session = Interview(company="PRIVATE_COMPANY", jd="PRIVATE_JD", scene="Coding Copilot")
        session.question("PRIVATE_PREVIOUS").update(answer="PRIVATE_ANSWER")
        question = "用 Python 输出平方。仅给代码。"
        session.question(question)
        prompt, reason = prompt_for(session, 1, "short", "简洁", "PRIVATE_CUSTOM",
                                    "PRIVATE_NOTES", True, web_context="PRIVATE_WEB")
        self.assertFalse(reason)
        self.assertNotIn("PRIVATE_", prompt)
        self.assertEqual(prompt, coding_prompt(question, "short"))
