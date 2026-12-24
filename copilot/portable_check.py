"""Local package checks. No microphone, screenshots, external API or user database."""
import ctypes
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time

from .config import ROOT


def _require(ok):
    if not ok:
        raise RuntimeError("Portable component check failed")


def _loaded_runtime():
    if not getattr(sys, "frozen", False):
        return
    from ctypes import wintypes
    core = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = core.GetModuleHandleW
    handle.restype = wintypes.HMODULE
    handle.argtypes = [wintypes.LPCWSTR]
    path = core.GetModuleFileNameW
    path.argtypes = [wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD]
    base = Path(sys._MEIPASS).resolve()
    for name in ("python312.dll", "Qt6Widgets.dll", "Qt6Core.dll", "MSVCP140.dll",
                 "VCRUNTIME140.dll", "VCRUNTIME140_1.dll", "sqlite3.dll"):
        module = handle(name)
        buf = ctypes.create_unicode_buffer(32768)
        _require(module and path(module, buf, len(buf)))
        _require(Path(buf.value).resolve().is_relative_to(base))


def _documents(directory):
    from docx import Document
    import pymupdf
    from .documents import read_document
    word, pdf = directory / "demo.docx", directory / "demo.pdf"
    doc = Document()
    doc.add_paragraph("桌面练习 123")
    doc.save(str(word))
    with pymupdf.open() as report:
        page = report.new_page()
        page.insert_text((36, 72), "Portable sample 321")
        report.save(str(pdf))
    _require("桌面练习 123" in read_document(word))
    _require("Portable sample 321" in read_document(pdf))


def _ocr():
    from PIL import Image, ImageDraw, ImageFont
    from .ocr import extract_text
    from .engine import coding_prompt
    image = Image.new("RGB", (450, 120), "white")
    font = ImageFont.truetype(str(Path(os.environ["WINDIR"]) / "Fonts" / "arial.ttf"), 56)
    ImageDraw.Draw(image).text((32, 20), "123456", fill="black", font=font)
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    text = extract_text(buf.getvalue())
    _require("123456" in text and "123456" in coding_prompt(text, "short", "Python"))


def _api_loopback():
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from .api_provider import stream

    class Stub(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            if self.path != "/v1/chat/completions" or not 0 < length < 16384:
                return self.send_error(400)
            request = json.loads(self.rfile.read(length))
            if request["messages"][-1]["content"] != "local sample":
                return self.send_error(400)
            raw = b'data: {"choices":[{"delta":{"content":"OK"}}]}\n\ndata: [DONE]\n\n'
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    with HTTPServer(("127.0.0.1", 0), Stub) as httpd:
        httpd.timeout = 5
        worker = threading.Thread(target=httpd.handle_request, daemon=True)
        worker.start()
        conf = dict(api_base=f"http://127.0.0.1:{httpd.server_port}/v1",
                    api_model="test", api_key="local-test-only")
        _require("".join(stream("local sample", conf, threading.Event())) == "OK")
        worker.join(5)


def _components():
    import download_models
    import download_asr
    import download_paraformer
    import pyaudiowpatch
    import sherpa_onnx
    import soxr
    from .engine import Detector
    from .widgets import icon
    _require(hasattr(sherpa_onnx, "OfflineRecognizer"))
    _require(not icon("house").pixmap(24, 24).isNull())
    _require(len(download_models.OPTIONS) == 4)
    _require(len(Detector().feed_many("什么是队列？什么是线程？", now=1)) == 2)


def _optional_models():
    import wave
    import numpy as np
    from . import asr
    from .local import LocalProvider
    _require(asr.ready(verify=True))
    with wave.open(str(asr.DIRECTORY / "zh.wav"), "rb") as sample:
        _require(sample.getframerate() == 16000 and sample.getnchannels() == 1)
        pcm = np.frombuffer(sample.readframes(sample.getnframes()), dtype="<i2").astype(np.float32)
    _require("开放时间" in asr.recognize(pcm / 32768))
    scores, tokens = asr._score_frames(pcm / 32768)
    _require(scores.shape[1] == len(tokens) and np.isfinite(scores).all())
    ids = scores.argmax(axis=1)
    path = "".join(tokens[i] for n, i in enumerate(ids) if i and (not n or ids[n - 1] != i))
    _require("开放时间" in path)
    asr._sense_scores.cache_clear()
    provider = LocalProvider(cpu_only=True)
    try:
        answer = "".join(provider.stream("请用一句话说明什么是队列。"))
        _require(len(answer.strip()) > 4)
    finally:
        provider.close()


def run(app, with_models=False):
    from .diagnostics import verify
    report = {"success": False, "frozen": bool(getattr(sys, "frozen", False)),
              "full": True, "with_models": with_models, "passed": []}
    output = ROOT / "diagnostics" / "last-test.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    current = "startup"
    try:
        with tempfile.TemporaryDirectory(prefix="practice-check-") as folder:
            checks = [
                ("desktop", lambda: _require(verify(app) == 0)),
                ("components", _components),
                ("docx_pdf", lambda: _documents(Path(folder))),
                ("ocr", _ocr),
                ("api_loopback", _api_loopback),
                ("runtime", _loaded_runtime),
            ]
            if with_models:
                checks.append(("optional_models", _optional_models))
            for current, check in checks:
                check()
                report["passed"].append(current)
                app.processEvents()
        report["success"] = True
    except Exception as exc:
        report.update(failed=current, error=type(exc).__name__)
        if not report["frozen"]:
            raise
    finally:
        report["seconds"] = round(time.monotonic() - start, 2)
        output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return 0 if report["success"] else 5
