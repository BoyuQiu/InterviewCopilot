"""No downloads or device access."""
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import download_models as models


class OptionalModels(unittest.TestCase):
    def test_asr_only(self):
        with patch("download_asr.main") as speech, patch("download_models.install_llm") as llm:
            models.install_selected(["asr"], lambda message: None)
            speech.assert_called_once()
            llm.assert_not_called()

    def test_language_models_share_runtime(self):
        with patch("download_asr.main") as speech, patch("download_models.install_llm") as llm:
            models.install_selected(["small", "large"], lambda message: None)
            speech.assert_not_called()
            self.assertEqual([(c.args[0], c.kwargs["include_runtime"]) for c in llm.call_args_list],
                             [(True, True), (False, False)])

    def test_failed_source_does_not_block_another(self):
        with patch("download_asr.main", side_effect=OSError("private")), \
             patch("download_models.install_llm") as llm:
            with self.assertRaises(RuntimeError) as error:
                models.install_selected(["asr", "small"], lambda message: None)
            self.assertNotIn("private", str(error.exception))
            llm.assert_called_once()

    def test_review_requires_asr(self):
        with patch("copilot.asr.ready", return_value=False), patch("download_paraformer.install") as review:
            with self.assertRaisesRegex(RuntimeError, "先安装转写"):
                models.install_selected(["review"], lambda message: None)
            review.assert_not_called()

    def test_unknown_option_never_installs_everything(self):
        for choices in ([], ["other"]):
            with self.assertRaises(ValueError):
                models.install_selected(choices, lambda message: None)

    def test_optional_vulkan_failure_does_not_block_cpu_download(self):
        updates = []
        with TemporaryDirectory() as tmp, patch.object(models, "ROOT", Path(tmp)), \
                patch.object(models.shutil, "disk_usage", return_value=SimpleNamespace(free=10**10)), \
                patch.object(models, "runtime", side_effect=[None, OSError("offline")]) as runtime, \
                patch.object(models, "fetch") as download, patch("builtins.print"):
            models.install_llm(small=True, progress=updates.append)
        self.assertEqual([call.args[0] for call in runtime.call_args_list], ["cpu", "vulkan"])
        download.assert_called_once()
        self.assertTrue(any("CPU" in event for event in updates))
