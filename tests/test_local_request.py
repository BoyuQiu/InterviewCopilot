"""Offline routing checks. Synthetic interviews, no GUI, devices, models or network."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from copilot import config, generation
from copilot.engine import Cache
from copilot.library import Library
from copilot.local import DEFAULT_MODEL, SMALL_MODEL
from copilot.storage import Interview


class LocalRequestTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.library = Library(Path(tmp.name))
        self.cache = Cache()
        self.provider = MagicMock(active_model=SMALL_MODEL)
        self.provider.list_models.return_value = [SMALL_MODEL]
        self.provider.stream.return_value = ["本地模拟回答"]
        self.api = self.replace(generation.api_provider, "stream", ["接口模拟回答"])
        self.preview = self.replace(generation, "edit_text", "external preview")
        self.codex = self.replace(generation.cloud, "generate", ["外部模拟回答"])
        self.search = self.replace(generation.web_search, "search", [])

    def replace(self, module, name, value):
        mock = patch.object(module, name, return_value=value)
        self.addCleanup(mock.stop)
        return mock.start()

    def run_question(self, *, mode=config.API_FIRST, automatic=False,
                     pinned=True, query="", kind="short", selected=SMALL_MODEL, question=None):
        ui = MagicMock()
        ui.session = Interview()
        turn = ui.session.question(question or "为什么数据库加了索引反而会让写入变慢？")
        turn["origin"] = "语音识别 · 自动问答" if automatic else "手动提问"
        ui.questions.currentRow.return_value = 0
        ui.current.return_value = turn
        ui.answer_queue = []
        ui.mock = ui.paused = False
        ui.conf = dict(config.DEFAULTS, mode=mode, model=selected, auto=True,
                       api_auto_consent=True, api_base="https://example.invalid", api_key="dummy")
        ui.voice_route.return_value = 2
        ui.library, ui.cache, ui.provider = self.library, self.cache, self.provider
        ui.post = lambda callback: callback()
        ui.background = lambda work, **kwargs: work()
        before = ui.conf.copy()
        generation.Generation.generate(ui, kind, automatic=automatic, local_request=pinned,
                                       web_query=query)
        self.assertEqual(ui.conf, before)
        return turn

    def test_pinned_request_ignores_all_external_routes(self):
        for mode, kind, automatic, query in (
            (config.API_FIRST, "short", False, ""),
            (config.API_FIRST, "short", True, ""),
            (config.API_FIRST, "detail", False, "sample"),
            (config.MIXED, "short", False, ""),
            (config.CODEX_MANUAL, "detail", False, ""),
            (config.LOCAL_ONLY, "short", True, "sample"),
        ):
            with self.subTest(mode=mode, kind=kind, automatic=automatic, query=query):
                for remote in (self.api, self.preview, self.codex, self.search):
                    remote.reset_mock()
                turn = self.run_question(mode=mode, kind=kind, automatic=automatic, query=query)
                self.assertEqual(turn[kind], "本地模拟回答")
                for remote in (self.api, self.preview, self.codex, self.search):
                    self.assertFalse(remote.called)

    def test_automatic_api_does_not_replace_output_with_notes(self):
        self.api.return_value = ["合成的独立接口答复"]
        turn = self.run_question(automatic=True, pinned=False, question="串口的奇偶校验能检测所有错误吗？")
        self.assertEqual(turn["short"], "合成的独立接口答复")
        self.assertIn("内置技术参考", turn["source"])
        self.assertTrue(turn["model"].startswith("API · "))
        self.provider.stream.assert_not_called()
        self.api.return_value = ["请确认 具体讨论的接口名称"]
        turn = self.run_question(automatic=True, pinned=False, question="什么是流水线？")
        self.assertIn("需核对题意", turn["model"])

    def test_regular_api_remains_enabled_after_pinned_request(self):
        self.run_question()
        self.assertFalse(self.api.called)
        turn = self.run_question(pinned=False)
        self.assertEqual(turn["short"], "接口模拟回答")
        self.api.assert_called_once()

    def test_cache_separates_routes_and_retains_local_fallback_alias(self):
        self.provider.list_models.return_value = [DEFAULT_MODEL, SMALL_MODEL]
        self.provider.stream.side_effect = [["回退结果"], ["本次专用结果"], ["全局本地结果"]]
        self.api.side_effect = generation.api_provider.ApiError("模拟离线")
        with self.assertLogs(level="WARNING"):
            first = self.run_question(pinned=False)
        self.assertEqual(first["short"], "回退结果")
        forced = self.run_question(selected=DEFAULT_MODEL)
        self.assertEqual(forced["short"], "本次专用结果")
        for model in (DEFAULT_MODEL, SMALL_MODEL):
            cached = self.run_question(selected=model)
            self.assertIn("本地缓存", cached["model"])
            self.assertEqual(cached["short"], forced["short"])
        ordinary = self.run_question(mode=config.LOCAL_ONLY, pinned=False)
        self.assertEqual(ordinary["short"], "全局本地结果")
        self.assertEqual(self.provider.stream.call_count, 3)
        self.api.assert_called_once()

    def test_echoed_payload_is_rejected_but_json_results_are_allowed(self):
        self.assertTrue(generation.echoed_request('```json\n{"面试场景":"通用面试","资料":"参考","问题":"题目"}\n```'))
        self.assertFalse(generation.echoed_request('{"count": 2}'))
        self.assertFalse(generation.echoed_request('可以使用哈希表累计频次。'))

    def test_small_model_short_prompt_keeps_only_quoted_inputs(self):
        prompt = generation.short_technical_prompt("怎么分帧？", "使用长度字段。", "串口读取", "我使用接收缓冲。")
        self.assertIn("串口读取", prompt)
        self.assertIn("接收缓冲", prompt)
        self.assertIn("怎么分帧", prompt)
        self.assertEqual(prompt.count("长度字段"), 1)
        self.assertNotIn("面试场景", prompt)

    def test_spoken_result_drops_only_known_envelope(self):
        from copilot.precise_answers import spoken_only
        text = '{"关键词":"关系","简答":"需要先检查连接。"}'
        self.assertEqual(spoken_only(text, "先做什么？"), "需要先检查连接。")
        self.assertEqual(spoken_only(text, "请输出 JSON"), text)
        for other in ('{"id":2}', '{"问题":"开始","答案":"处理"}', '{"简答": 19}', '{"回答": "未结束'):
            self.assertEqual(spoken_only(other, "如何检查？"), other)

    def test_ambiguous_transport_preserves_conditions_and_provenance(self):
        question = "接收消息时分几次读才完整，这应该怎么办？"
        turn = self.run_question(mode=config.LOCAL_ONLY, automatic=True, question=question)
        self.assertIn("请核对接口名", turn["model"])
        self.assertIn("如果提供的是字节流", turn["short"])
        self.assertNotIn("网络分片", turn["short"])
        self.provider.stream.assert_not_called()
        self.run_question(mode=config.LOCAL_ONLY, question="串口" + question)
        self.provider.stream.assert_called_once()
