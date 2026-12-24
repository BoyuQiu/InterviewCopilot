"""本机配置与 Windows 当前用户的凭据保护。测试时传入独立目录。"""
import base64
import ctypes
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sys

ROOT = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "InterviewCopilot"
DATA = ROOT / "data"
PROJECT_ROOT = Path(__file__).resolve().parent.parent


def asset_file(name):
    """Locate a bundled data file in source runs and PyInstaller onedir builds."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "assets" / name
    return PROJECT_ROOT / "assets" / name


STYLES = ["自然口语", "简洁", "技术深入", "应届毕业生", "英文面试", "中英双语"]
API_FIRST = "API 优先 · 双本地备用"
LOCAL_ONLY = "本地免费"
MIXED = "混合 · 技术题询问我"
CODEX_MANUAL = "Codex · 手动技术分析"
MODES = [API_FIRST, LOCAL_ONLY, MIXED, CODEX_MANUAL]
API_DEFAULT_BASE = "https://api.deepseek.com"
API_DEFAULT_MODEL = "deepseek-flash"
ROUTING_VERSION = 2
MOCKS = ["技术面试", "HR 面试", "综合面试", "压力面试", "项目深挖", "英文面试"]
CODING_SCENE = "Coding Copilot"
SCENES = ["通用面试", "电话面试", CODING_SCENE, "系统设计"]
CODE_LANGUAGES = ["自动","Python","C","C++","Java","Go","Rust","JavaScript","Verilog"]
KEY_GROUPS = (
    (("ask","提交"),("stop","停止"),("float","固定答案")),
    (("hide","隐藏/显示"),("shot","截图识题"),("speak","播报")),
    (("alpha","透明度"),("prev_q","上一题"),("next_q","下一题")),
    (("page_up","向上翻页"),("page_down","向下翻页"),("reanswer","重答")),
    (("region","框选"),("lock_top","置顶"),("guide","快捷键说明")),
    (("phone_up","手机上翻"),("phone_down","手机下翻"),("phone_top","手机回顶")),
    (("phone_read","手机朗读"),("phone_stop","手机停读")),
)
DEFAULTS = dict(show_keys=False,prev_q="Alt+Up",next_q="Alt+Down",page_up="Alt+PgUp",
                page_down="Alt+PgDown",reanswer="Ctrl+Shift+R",region="Ctrl+Alt+S",
                lock_top="Ctrl+Shift+T",guide="Ctrl+F1",retrieval_limit=6,strict_notes=False,code_language="自动",silence_ms=600,theme="跟随系统", size=14, style=STYLES[0], model="", mode=API_FIRST,
                prompt="", hotwords="", ask="Ctrl+Return", float="Ctrl+Shift+F",
                stop="Ctrl+.", auto=False, detect_questions=True,
                api_auto_consent=False, mic="", system="", warm=True, welcome=False,
                job="", company="", jd="", pin=False, geometry="", scene=SCENES[0],
                mask_titles=False, interview_scene=SCENES[0],
                stealth=False,
                tts_enabled=False, tts_auto=True, voice=-1, tts_rate=0, tts_volume=100,
                float_alpha=0.92, main_alpha=0.88, companion_remote=False, global_keys=False,
                api_base=API_DEFAULT_BASE, api_key="",
                api_model=API_DEFAULT_MODEL, api_routing_version=ROUTING_VERSION,
                api_first_timeout=8, api_total_timeout=90,
                hide="Ctrl+Shift+H", shot="Ctrl+Shift+S", speak="Ctrl+Shift+V",
                alpha="Ctrl+Shift+O", phone_up="Ctrl+Alt+Shift+Up",
                phone_down="Ctrl+Alt+Shift+Down", phone_top="Ctrl+Alt+Shift+Home",
                phone_read="Ctrl+Alt+Shift+R", phone_stop="Ctrl+Alt+Shift+S")


def _dpapi(data: bytes, *, decrypt=False) -> bytes:
    """使用当前 Windows 用户的 DPAPI，失败时不降级为明文存储。"""
    if os.name != "nt":
        raise OSError("本机密钥存储需要 Windows")

    class Blob(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]

    buf = ctypes.create_string_buffer(data)
    src, dst = Blob(len(data), ctypes.addressof(buf)), Blob()
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    func = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    func.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                     ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(Blob)]
    # CRYPTPROTECT_UI_FORBIDDEN。密钥属于当前用户，不使用机器范围的保护。
    if not func(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dst)):
        raise OSError("Windows 无法处理 API 密钥")
    try:
        return ctypes.string_at(dst.data, dst.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(dst.data))


class Settings(dict):
    def __init__(self, directory):
        super().__init__(DEFAULTS)
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / "settings.json"
        if self.path.is_file():
            try:
                values = json.loads(self.path.read_text("utf-8"))
                loaded = {k:v for k,v in values.items()
                          if k in DEFAULTS and type(v) == type(DEFAULTS[k])}
                # 双机位的控制权限仅限本次配对，不沿用旧安装的授权。
                loaded.pop("companion_remote", None)
                migrate = loaded.get("api_routing_version", 0) < ROUTING_VERSION
                rewrite = migrate or bool(loaded.get("api_key"))
                if values.get("api_key_dpapi"):
                    try:
                        raw = base64.b64decode(values["api_key_dpapi"], validate=True)
                        loaded["api_key"] = _dpapi(raw, decrypt=True).decode("utf-8")
                    except (OSError, ValueError, TypeError):
                        loaded.update(api_key="", api_auto_consent=False, auto=False)
                        rewrite = True
                        logging.warning("无法读取本机 API 密钥，请重新配置")
                self.update(loaded)
                self["main_alpha"] = min(1.0, max(0.30, self["main_alpha"]))
                if "alpha" not in loaded:
                    # 旧设置没有主窗半透明快捷键；若默认键已被占用，改用尚未使用的候选键。
                    shortcut_keys = (
                        "ask", "stop", "float", "hide", "shot", "speak",
                        "prev_q", "next_q", "page_up", "page_down", "reanswer",
                        "region", "lock_top", "guide",
                    )
                    used = {self[k] for k in shortcut_keys}
                    if self["alpha"] in used:
                        for candidate in ("Ctrl+Alt+O", "Ctrl+Alt+Shift+O", "Ctrl+Shift+F9",
                                          "Ctrl+Alt+F9", "Ctrl+Alt+Shift+F9", "Ctrl+Alt+Shift+F10"):
                            if candidate not in used:
                                self["alpha"] = candidate
                                break
                    rewrite = True
                # 新增的手机页面控制键在旧设置中不存在；与已有键冲突时自动避让。
                used = {self[k] for k in (
                    "ask", "stop", "float", "hide", "shot", "speak", "alpha",
                    "prev_q", "next_q", "page_up", "page_down", "reanswer",
                    "region", "lock_top", "guide")}
                fallbacks = ["Ctrl+Alt+Shift+F6", "Ctrl+Alt+Shift+F7",
                             "Ctrl+Alt+Shift+F8", "Ctrl+Alt+Shift+F9", "Ctrl+Alt+Shift+F10"]
                phone_defaults = [
                    ("phone_up", "Ctrl+Alt+Shift+Up"),
                    ("phone_down", "Ctrl+Alt+Shift+Down"),
                    ("phone_top", "Ctrl+Alt+Shift+Home"),
                    ("phone_read", "Ctrl+Alt+Shift+R"),
                    ("phone_stop", "Ctrl+Alt+Shift+S"),
                ]
                spare = [f"Ctrl+Alt+Shift+F{number}" for number in range(1, 25)]
                for index, (key, default) in enumerate(phone_defaults):
                    if key not in loaded or self[key] in used:
                        candidates = [default] + fallbacks[index:] + fallbacks[:index] + spare
                        self[key] = next((item for item in candidates if item not in used), "")
                        rewrite = True
                    used.add(self[key])
                if migrate:
                    # 旧版 auto 默认开启，无法推断用户是否同意自动发送。仅此一次切至按需，
                    # 保留用户已选的推理模式和自定义服务，后续启动不再重设这些选项。
                    self.update(auto=False, api_auto_consent=False, detect_questions=True,
                                api_routing_version=ROUTING_VERSION)
                    if (self["api_base"].strip().rstrip("/") in (API_DEFAULT_BASE, API_DEFAULT_BASE + "/v1")
                            and self["api_model"] == "deepseek-reasoner"):
                        self.update(api_base=API_DEFAULT_BASE, api_model=API_DEFAULT_MODEL)
                if rewrite:
                    try:
                        self.save()
                    except OSError:
                        logging.warning("设置迁移保存失败")
            except (OSError, ValueError, AttributeError):
                logging.warning("设置文件读取失败")
        self["size"] = min(20, max(12, self["size"]))
        self["main_alpha"] = min(1.0, max(0.30, self["main_alpha"]))

    def save(self):
        temp = self.path.with_suffix(".tmp")
        values = self.copy()
        values.pop("companion_remote", None)
        key = values.pop("api_key", "")
        if key:
            values["api_key_dpapi"] = base64.b64encode(_dpapi(key.encode("utf-8"))).decode("ascii")
        temp.write_text(json.dumps(values, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(self.path)


def enable_log(directory):
    directory.mkdir(parents=True, exist_ok=True)
    log = RotatingFileHandler(directory/"app.log", maxBytes=400000, backupCount=2, encoding="utf-8")
    logging.basicConfig(handlers=[log], format="%(asctime)s %(levelname)s %(message)s",
                        level=logging.INFO)
    for name in ("urllib3", "requests", "httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.ERROR)
