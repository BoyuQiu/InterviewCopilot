"""离线启动自检。临时数据目录，不开启采集，不调用模型。"""
import tempfile
import time
from pathlib import Path

from PySide6.QtCore import Qt

from .window import Window


def verify(app):
    with tempfile.TemporaryDirectory(prefix="copilot-smoke-") as td:
        w = Window(Path(td), testing=True)
        try:
            w.setAttribute(Qt.WA_DontShowOnScreen)
            w.show()
            for i in range(len(w.pages)):
                w.go(i)
                app.processEvents()
                if w.stack.currentIndex() != i:
                    return 2
            w.go(0)
            if w.conf['api_auto_consent'] or w.conf['api_key'] or w.conf['auto']:
                return 3
            deadline = time.monotonic() + 12
            while not all(b.count() for b in w.devices.values()) and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(0.02)
            return 0
        finally:
            w.close()
            app.processEvents()
