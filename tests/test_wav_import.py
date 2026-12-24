"""Offline WAV import. No recording, playback, installed models or network."""
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
import wave

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from copilot import audio, wav_import
from copilot.storage import Interview
from copilot.window import Window


def silent_wav(path, width=2, rate=44100, channels=2):
    with wave.open(str(path), "wb") as f:
        f.setparams((channels, width, rate, 0, "NONE", ""))
        f.writeframes(bytes(rate * width * channels // 2))


class WavReader(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "fixture.wav"

    def read(self, stopped=lambda: False):
        return wav_import.decode_wav(self.file, "", "", .6, stopped)

    def test_cancel_does_not_open_file(self):
        self.assertEqual(self.read(lambda: True), [])

    def test_bad_format_rejected_before_loading_models(self):
        self.file.write_bytes(b"not audio")
        with self.assertRaises(ValueError):
            self.read()
        for params in (dict(width=1), dict(channels=3), dict(rate=4000)):
            silent_wav(self.file, **params)
            with self.assertRaises(ValueError):
                self.read()

    def test_truncated_file_does_not_return_partial_results(self):
        silent_wav(self.file)
        self.file.write_bytes(self.file.read_bytes()[:-1])
        with patch.object(audio, "ready", return_value=True), patch.object(audio, "Channel") as channel:
            channel.return_value.block_frames.return_value = 1102
            channel.return_value.process.return_value = (0, [])
            with self.assertRaisesRegex(ValueError, "不完整"):
                self.read()

    def test_channel_defaults_to_live_gain_but_can_preserve_file_level(self):
        with patch.object(audio, "Segmenter"), patch.object(audio.soxr, "ResampleStream") as factory:
            channel = audio.Channel(16000, 1)
            samples = (1024).to_bytes(2, "little") * 16
            channel.process(samples, 1)
            boosted = factory.return_value.resample_chunk.call_args.args[0]
            channel.process(samples, 2, auto_gain=False)
            unchanged = factory.return_value.resample_chunk.call_args.args[0]
            self.assertAlmostEqual(float(unchanged[0]), 1024 / 32768)
            self.assertGreater(float(boosted[0]), float(unchanged[0]))

    def test_wav_and_live_receive_the_same_frames_and_gain(self):
        import numpy as np
        frames = np.repeat(np.array([130, 380, 31000, 500], dtype="<i2"), 451)
        with wave.open(str(self.file), "wb") as output:
            output.setparams((1, 2, 16000, 0, "NONE", ""))
            output.writeframes(frames.tobytes())
        with patch.object(audio, "ready", return_value=True), patch.object(audio, "Segmenter") as vad:
            vad.return_value.feed.return_value = []
            vad.return_value.finish.return_value = []
            self.read()
            chunks = [call.args[0] for call in vad.return_value.feed.call_args_list]
            vad.reset_mock()
            live = audio.Channel(16000, 1)
            for offset in range(0, len(frames), 400):
                live.process(frames[offset:offset+400].tobytes(), offset / 16000)
            reference = vad.return_value.feed.call_args_list
            self.assertEqual(len(chunks), len(reference))
            for piece, call in zip(chunks, reference):
                np.testing.assert_array_equal(piece, call.args[0])

    def test_final_segment_flush_and_term_correction(self):
        silent_wav(self.file)
        with patch.object(audio, "ready", return_value=True), patch.object(audio, "Segmenter") as vad, \
                patch.object(audio, "recognize", return_value="什么是艾方西") as recognize:
            vad.return_value.feed.return_value = [(None, False)]
            vad.return_value.finish.return_value = [(None, True)]
            result = self.read()
            recognize.assert_called_once()
            self.assertEqual(result[0][0], "什么是I2C？")
            self.assertAlmostEqual(result[0][2], .5, places=3)


class WavWorkspace(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        with patch.object(Window, "scan_devices"), patch.object(Window, "scan_models"):
            self.w = Window(Path(temp.name), testing=True)
        self.addCleanup(self.w.close)
        self.w.setAttribute(Qt.WA_DontShowOnScreen)
        self.w.show()
        self.w.begin(Interview())
        self.enterContext(patch.object(audio, "ready", return_value=True))
        self.enterContext(patch.object(QFileDialog, "getOpenFileName", return_value=("fixture.wav", "")))
        self.confirm = self.enterContext(patch.object(QMessageBox, "question", return_value=QMessageBox.Yes))
        self.decode = self.enterContext(patch.object(wav_import, "decode_wav", return_value=[
            ("什么是线程？什么是队列？", 15, 1.0)]))

    def wait_until(self, ready):
        deadline = time.monotonic() + 5
        while not ready() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(.01)
        self.assertTrue(ready(), self.w.toast.text())

    def test_consent_required(self):
        self.confirm.return_value = QMessageBox.No
        self.w.wav_button.click()
        self.decode.assert_not_called()
        self.assertFalse(self.w.session.transcript)

    def test_inflight_import_cannot_switch_to_api_or_mix_with_phone(self):
        with patch.object(self.w, "background") as schedule:
            for change in ("route", "phone"):
                self.w.wav_button.click()
                work, done, _ = schedule.call_args.args
                result = work()
                if change == "route":
                    self.w.voice_override = 2
                else:
                    self.w.phone_input = object()
                done(result)
                self.assertFalse(self.w.session.transcript)
                self.w.voice_override = None
                self.w.phone_input = None

    def test_pending_mode_records_only_and_keeps_file_name_private(self):
        self.w.wav_button.click()
        self.wait_until(lambda: bool(self.w.session.transcript))
        self.assertEqual(len(self.w.session.turns), 2)
        self.assertTrue(all(not q["short"] for q in self.w.session.turns))
        self.assertTrue(self.w.session.transcript[0]["wav"])
        self.assertNotIn("fixture.wav", repr(self.w.session.transcript))
        self.assertIn("WAV", self.w.texts.item(0).text())

    def test_automatic_local_uses_existing_generation_queue(self):
        self.w.choose_voice_mode(1)
        with patch.object(self.w.provider, "list_models", return_value=["offline-test.gguf"]), \
                patch.object(self.w.provider, "stream", return_value=["离线测试回答。"]) as infer, \
                patch("copilot.api_provider.stream", side_effect=AssertionError) as external:
            self.w.wav_button.click()
            self.wait_until(lambda: len(self.w.session.turns) == 2 and not self.w.generating
                            and all(q.get("short") for q in self.w.session.turns))
            self.assertEqual(infer.call_count, 2)
            external.assert_not_called()
            self.assertEqual([q["short"] for q in self.w.session.turns], ["离线测试回答。"] * 2)

    def test_late_callback_ignored_after_cancel_pause_and_session_change(self):
        for action in ("cancel", "pause", "change", "route"):
            with self.subTest(action=action):
                prior = self.w.session
                with patch.object(self.w, "background") as schedule:
                    self.w.wav_button.click()
                    work, done, _ = schedule.call_args.args
                    result = work()
                    if action == "cancel":
                        self.w.wav_button.click()
                    elif action == "pause":
                        self.w.pause()
                        self.w.pause()
                    elif action == "route":
                        self.w.choose_voice_mode(1)
                    else:
                        self.w._finish_session()
                        self.w.begin(Interview())
                    done(result)
                    self.assertFalse(prior.transcript)
                    self.assertFalse(self.w.session.transcript)
