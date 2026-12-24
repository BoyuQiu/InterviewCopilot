"""Windows 桌面入口。--self-test 使用独立临时库，无需真实录音。"""
import logging
import sys
import traceback


def main():
    from PySide6.QtCore import QLockFile
    from PySide6.QtWidgets import QApplication, QMessageBox
    from copilot.config import DATA, ROOT, enable_log
    from copilot.window import Window

    app = QApplication(sys.argv)
    app.setApplicationName("Interview Copilot")
    app.setOrganizationName("InterviewCopilot")
    if "--self-test" in sys.argv:
        if "--full" in sys.argv:
            from copilot.portable_check import run
            return run(app, "--with-models" in sys.argv)
        from copilot.diagnostics import verify
        return verify(app)
    enable_log(DATA)
    lock = QLockFile(str(DATA / "app.lock"))
    if not lock.tryLock(50):
        QMessageBox.information(None, "Interview Copilot", "已有一个窗口在运行，请切换到该窗口。")
        return 0

    def report(kind, exc, tb):
        frames = [(x.name, x.lineno) for x in traceback.extract_tb(tb)]
        logging.error("窗口异常 %s 位置 %s", kind.__name__, frames)
        if sys.stderr:
            sys.__excepthook__(kind, exc, tb)
        QMessageBox.warning(None, "Interview Copilot", "当前操作失败，请检查数据目录或重新启动。错误类型为 " + kind.__name__)

    sys.excepthook = report
    w = Window(DATA)
    w.show()
    result = app.exec()
    lock.unlock()
    return result


if __name__ == "__main__":
    sys.exit(main())
