"""Windows 本窗口隐私显示与全局快捷键。只在显式开启时生效，不修改系统安全设置。"""
import ctypes
from ctypes import wintypes
import sys

IS_WINDOWS = sys.platform == "win32"
WDA_NONE = 0
WDA_MONITOR = 1
WDA_EXCLUDEFROMCAPTURE = 0x11
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
WS_EX_NOACTIVATE = 0x08000000
WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000


def _user32():
    if not IS_WINDOWS:
        return None
    library = ctypes.windll.user32
    library.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
    library.SetWindowDisplayAffinity.restype = wintypes.BOOL
    library.GetWindowDisplayAffinity.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    library.GetWindowDisplayAffinity.restype = wintypes.BOOL
    library.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    library.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    library.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    library.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    library.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, wintypes.UINT]
    library.SetWindowPos.restype = wintypes.BOOL
    library.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    library.RegisterHotKey.restype = wintypes.BOOL
    library.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    library.UnregisterHotKey.restype = wintypes.BOOL
    return library


def set_capture_protection(hwnd, enabled):
    """让窗口不出现在屏幕捕获中。Win10 2004+ 使用 WDA_EXCLUDEFROMCAPTURE，旧版退到黑屏。"""
    if not IS_WINDOWS or not hwnd:
        return False
    user32 = _user32()
    handle = wintypes.HWND(int(hwnd))
    if not enabled:
        return bool(user32.SetWindowDisplayAffinity(handle, WDA_NONE))
    if user32.SetWindowDisplayAffinity(handle, WDA_EXCLUDEFROMCAPTURE):
        return True
    # Windows 10 2004 之前不认识 0x11；WDA_MONITOR 会在支持它的捕获 API 中显示黑块。
    return bool(user32.SetWindowDisplayAffinity(handle, WDA_MONITOR))


def capture_affinity(hwnd):
    """返回当前窗口的显示亲和性；失败时返回 -1。用于诊断，不用于判断是否安全。"""
    if not IS_WINDOWS or not hwnd:
        return -1
    value = wintypes.DWORD(0)
    if _user32().GetWindowDisplayAffinity(wintypes.HWND(int(hwnd)), ctypes.byref(value)):
        return int(value.value)
    return -1


def set_taskbar_hidden(hwnd, hidden):
    """通过 WS_EX_TOOLWINDOW 让主窗不出现在任务栏/Alt-Tab（不终止进程）。"""
    if not IS_WINDOWS or not hwnd:
        return False
    user32 = _user32()
    handle = wintypes.HWND(int(hwnd))
    style = int(user32.GetWindowLongPtrW(handle, GWL_EXSTYLE))
    if hidden:
        style = (style | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW
    else:
        style = (style | WS_EX_APPWINDOW) & ~WS_EX_TOOLWINDOW
    previous = user32.SetWindowLongPtrW(handle, GWL_EXSTYLE, style)
    # SWP_FRAMECHANGED | SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE
    ok = user32.SetWindowPos(handle, None, 0, 0, 0, 0, 0x0020 | 0x0002 | 0x0001 | 0x0004 | 0x0010)
    return bool(ok) and (previous != 0 or not hidden)


def taskbar_hidden(hwnd):
    if not IS_WINDOWS or not hwnd:
        return False
    style = int(_user32().GetWindowLongPtrW(wintypes.HWND(int(hwnd)), GWL_EXSTYLE))
    return bool(style & WS_EX_TOOLWINDOW) and not bool(style & WS_EX_APPWINDOW)


_VK_NAMES = {
    "SPACE": 0x20, "ESC": 0x1B, "ESCAPE": 0x1B, "TAB": 0x09, "BACKTAB": 0x09,
    "RETURN": 0x0D, "ENTER": 0x0D, "BACKSPACE": 0x08, "INSERT": 0x2D, "DELETE": 0x2E,
    "INS": 0x2D, "DEL": 0x2E, "HOME": 0x24, "END": 0x23,
    "PAGEUP": 0x21, "PGUP": 0x21, "PAGEDOWN": 0x22, "PGDN": 0x22, "PGDOWN": 0x22,
    "LEFT": 0x25, "UP": 0x26, "RIGHT": 0x27, "DOWN": 0x28,
    "PRINT": 0x2C, "PAUSE": 0x13, "CAPSLOCK": 0x14,
}


def parse_hotkey(text):
    """把 'Ctrl+Shift+H' 转为 Win32 RegisterHotKey 的 (modifiers, virtual-key)。"""
    parts = [part.strip() for part in str(text).split("+") if part.strip()]
    if len(parts) < 2:
        raise ValueError("全局快捷键至少需要一个修饰键和一个主键")
    key = parts[-1].upper()
    modifiers = MOD_NOREPEAT
    aliases = {"CTRL": MOD_CONTROL, "CONTROL": MOD_CONTROL, "SHIFT": MOD_SHIFT,
               "ALT": MOD_ALT, "META": MOD_WIN, "WIN": MOD_WIN, "WINDOWS": MOD_WIN}
    for name in parts[:-1]:
        alias = aliases.get(name.upper())
        if alias is None:
            raise ValueError("不支持的修饰键：" + name)
        modifiers |= alias
    if len(key) == 1 and ("A" <= key <= "Z" or "0" <= key <= "9"):
        virtual = ord(key)
    elif key.startswith("F") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        virtual = 0x70 + int(key[1:]) - 1
    elif key in _VK_NAMES:
        virtual = _VK_NAMES[key]
    else:
        raise ValueError("不支持的全局快捷键：" + text)
    return modifiers, virtual


if IS_WINDOWS:
    from PySide6.QtCore import QAbstractNativeEventFilter

    class GlobalHotkeys(QAbstractNativeEventFilter):
        """通过 RegisterHotKey 注册进程外也有效的快捷键；回调在主线程触发。"""

        def __init__(self):
            super().__init__()
            self.callbacks = {}
            self.ids = {}
            self._next = 0x4F00
            self.hwnd = None

        def nativeEventFilter(self, event_type, message):
            if event_type in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
                msg = ctypes.wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY:
                    callback = self.callbacks.get(int(msg.wParam))
                    if callback is not None:
                        callback()
                        return True, 0
            return False, 0

        def unregister(self):
            if IS_WINDOWS:
                for hotkey_id in list(self.ids):
                    _user32().UnregisterHotKey(self.hwnd, hotkey_id)
            self.callbacks.clear()
            self.ids.clear()

        def register(self, bindings, hwnd=None):
            """bindings: {名称: 快捷键文本}；hwnd 是接收 WM_HOTKEY 的窗口，返回每个名称是否成功。"""
            self.unregister()
            self.hwnd = hwnd
            result = {}
            for name, text in bindings.items():
                try:
                    modifiers, virtual = parse_hotkey(text)
                except ValueError:
                    result[name] = False
                    continue
                hotkey_id = self._next
                self._next += 1
                ok = bool(_user32().RegisterHotKey(self.hwnd, hotkey_id, modifiers, virtual)) if IS_WINDOWS else False
                result[name] = ok
                if ok:
                    self.ids[hotkey_id] = name
            return result

        def set_callback(self, name, callback):
            for hotkey_id, label in list(self.ids.items()):
                if label == name:
                    self.callbacks[hotkey_id] = callback

else:
    class GlobalHotkeys:
        def __init__(self):
            self.ids = {}

        def nativeEventFilter(self, event_type, message):
            return False, 0

        def unregister(self):
            self.ids.clear()

        def register(self, bindings, hwnd=None):
            self.ids.clear()
            return {name: False for name in bindings}

        def set_callback(self, name, callback):
            pass
