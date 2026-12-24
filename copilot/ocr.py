"""本机图片文字识别。图片只在内存中处理，不保存原图、不访问网络。"""
from functools import lru_cache
import importlib.util
import re
from threading import Lock

_engine_lock = Lock()


def available():
    return all(importlib.util.find_spec(name) is not None for name in
               ("rapidocr_onnxruntime", "cv2", "numpy", "yaml", "shapely", "pyclipper"))


@lru_cache(maxsize=1)
def engine():
    if not available():
        raise RuntimeError("截图解题组件缺失，请运行 setup.ps1 安装依赖。")
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR()


def warmup():
    engine()
    return True


def normalize_text(text):
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n").replace("\u3000", " ")
    text = "".join(ch for ch in text if ch in "\n\t" or ord(ch) >= 32)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return "\n".join(line.strip() for line in text.splitlines()).strip()


_OMIT_MARK = "\n…[中间内容因长度省略]…\n"


def clip_question(text: str, limit: int = 1800) -> str:
    """长题保留头尾：开头条件与末尾真正设问都不丢。"""
    value = normalize_text(text)
    if len(value) <= limit:
        return value
    if limit <= len(_OMIT_MARK) + 24:
        return value[:limit]
    head = limit * 3 // 5
    tail = limit - head - len(_OMIT_MARK)
    return value[:head].rstrip() + _OMIT_MARK + value[-tail:].lstrip()


def extract_text(image_bytes, min_score=0.35, max_side=2800):
    """从 PNG/JPEG 等字节流识别文字，返回按视觉顺序排列的纯文本。"""
    if not image_bytes:
        raise ValueError("截图为空")
    if not available():
        raise RuntimeError("截图解题组件缺失，请运行 setup.ps1 安装依赖。")
    import cv2
    import numpy as np

    array = cv2.imdecode(np.frombuffer(image_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
    if array is None:
        raise ValueError("无法读取截图，请使用 PNG、JPEG 或 BMP 图片")
    height, width = array.shape[:2]
    longest = max(height, width)
    if longest > max_side:
        scale = max_side / longest
        array = cv2.resize(array, (max(1, int(width * scale)), max(1, int(height * scale))),
                           interpolation=cv2.INTER_AREA)
    # RapidOCR 进程内单例可能并发调用；多张手机图片串行识别，不互相取消或争用内部缓冲。
    with _engine_lock:
        result, _ = engine()(array)
    lines = []
    for item in result or []:
        if len(item) < 3:
            continue
        text, score = str(item[1]).strip(), float(item[2])
        if text and score >= min_score:
            lines.append(text)
    return normalize_text("\n".join(lines))


def numbered_questions(text):
    """只拆从 1 连续编号、各自有明确问法的题，保留选项和普通步骤。"""
    cleaned = question_text(text, limit=14400)
    starts = list(re.finditer(r"(?m)^(?:第\s*(\d{1,2})\s*题[：:、.．]?|(\d{1,2})[、.．](?!\d))\s*", cleaned))
    if 2 <= len(starts) <= 8 and not cleaned[:starts[0].start()].strip():
        items = []
        for i,m in enumerate(starts):
            if int(m.group(1) or m.group(2)) != i+1:
                break
            end = starts[i+1].start() if i+1<len(starts) else len(cleaned)
            body = cleaned[m.end():end].strip()
            if not re.search(r"[？?]|请|简述|解释|如何|选择|计算|编写|实现|什么|为什么",body):
                break
            items.append(clip_question(body, 1800))
        else:
            return items
    return [clip_question(cleaned, 1800)] if cleaned else []


def question_text(text, limit=1800):
    """整理识别文本作为不可信题目；限制长度，避免把整页无关文字都塞进提示。"""
    cleaned = normalize_text(text)
    # 常见 IDE/网页截图里独立成行的工具栏噪声。
    noise = re.compile(r"^(?:文件|编辑|查看|窗口|帮助|File|Edit|View|Window|Help|"
                       r"运行|调试|终端|输出|问题|搜索|源代码管理|扩展)$", re.I)
    rows = [line for line in cleaned.splitlines() if line and not noise.match(line)]
    return clip_question("\n".join(rows), limit)
