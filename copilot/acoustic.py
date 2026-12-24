"""可选的本地普通话终稿复核。只在内存里传递候选字，不保留音频。"""
import hashlib
import os
import re
from functools import lru_cache

import numpy as np

from .config import ROOT


DIRECTORY = ROOT / "models" / "asr" / "paraformer"
FILES = {
    "model.int8.onnx": (227330205, "90bc03034ae1bef9575f8cc798cd1519c8be8aa9e8b458a033e32017ff4d584c"),
    "tokens.txt": (75354, "6c0e3b35cece259829e6cb5b8d90d13db88f61ea3a2953d11898e4b2bfd7a2e2"),
}


def verified(path, size, sha):
    try:
        if path.stat().st_size == size:
            with path.open("rb") as f:
                return hashlib.file_digest(f, "sha256").hexdigest() == sha
    except OSError:
        pass
    return False


class FinalPCM(np.ndarray):
    """额外尾音只供复核，主模型、起止时间和片段长度仍用原来的 VAD 输出。"""
    tail = None


def with_tail(pcm, recent, trailing):
    # 只取本次 VAD 已判为停顿的前 320 ms，并与下个起音至少隔开 160 ms。
    # 达到最长发言切段或采集流直接中止时不借用后面的语音。
    final = pcm.view(FinalPCM)
    count = min(5120, trailing - 2560)
    if count > 0 and recent and trailing <= len(recent) * len(recent[0]):
        final.tail = np.concatenate(recent)[-trailing:][:count].copy()
    return final


@lru_cache(maxsize=1)
def _filters():
    # 16 kHz、80 维 Kaldi Mel 滤组。使用固定模型自己的 CMVN 和 LFR 参数。
    def mel(hz):
        return 1127 * np.log1p(hz / 700)
    bins = mel(np.arange(257) * 16000 / 512)[None, :]
    edges = np.linspace(mel(20), mel(8000), 82)[:, None]
    left = (bins - edges[:-2]) / (edges[1:-1] - edges[:-2])
    right = (edges[2:] - bins) / (edges[2:] - edges[1:-1])
    return np.maximum(0, np.minimum(left, right)).astype(np.float32)


def features(samples, mean, scale):
    frames = np.lib.stride_tricks.sliding_window_view(samples * 32768., 400)[::160].copy()
    frames -= frames.mean(axis=1, keepdims=True)
    frames[:, 1:] -= frames[:, :-1] * .97
    frames[:, 0] *= .03
    frames *= np.hamming(400).astype(np.float32)
    power = np.abs(np.fft.rfft(frames, n=512, axis=1)) ** 2
    bank = np.log(np.maximum(power @ _filters().T, np.finfo(np.float32).eps))
    bank = np.pad(bank, ((3, 3), (0, 0)), mode="edge")
    stacked = np.lib.stride_tricks.sliding_window_view(bank, (7, 80))[::6].reshape(-1, 560)
    return (stacked + mean) * scale


@lru_cache(maxsize=1)
def decoder():
    if os.getenv("INTERVIEW_ASR_SECOND_PASS") == "0":
        return None
    if not all(verified(DIRECTORY / name, *info) for name, info in FILES.items()):
        return None
    try:
        import onnxruntime as ort
        options = ort.SessionOptions()
        options.intra_op_num_threads = min(3, os.cpu_count() or 1)
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        session = ort.InferenceSession(str(DIRECTORY / "model.int8.onnx"),
                                       sess_options=options, providers=["CPUExecutionProvider"])
        meta = session.get_modelmeta().custom_metadata_map
        params = [np.fromstring(meta[key], sep=",", dtype=np.float32)
                  for key in ("neg_mean", "inv_stddev")]
        tokens = (DIRECTORY / "tokens.txt").read_text("utf-8").splitlines()
        symbols = [line.split()[0] for line in tokens]
        return session, params, symbols
    except Exception:
        # 可选运行库不完整、内存不足等不能阻断主识别器。
        return None


class Hypotheses(str):
    """str 本身始终是主模型原文。只有终稿规范化时才按当场词表重排。"""


def review(text, pcm):
    if not isinstance(pcm, FinalPCM) or not re.fullmatch(r"[一-鿿]{3,90}", text):
        return text
    try:
        model = decoder()
        if model is None:
            return text
        session, params, symbols = model
        extra = pcm.tail is not None and len(pcm.tail) >= 1280
        wave = np.concatenate((pcm, pcm.tail)) if extra else np.asarray(pcm)
        x = features(wave, *params)
        logits, lengths = session.run(None, {"speech": x[None],
                                           "speech_lengths": np.array([len(x)], dtype=np.int32)})
        scores = logits[0, :int(lengths[0])]
        if len(scores) and scores[-1].argmax() == 2:  # </s>
            scores = scores[:-1]
        if len(scores) not in (len(text), len(text) + int(extra)):
            return text
        best = "".join(symbols[idx] for idx in scores.argmax(axis=1))
        if not re.fullmatch("[一-鿿]+", best) or len(best) != len(scores):
            return text
        result = Hypotheses(text)
        result.best = best
        result.alternatives = []
        for row in scores:
            top = np.argpartition(row, -20)[-20:]
            top = top[np.argsort(-row[top])]
            result.alternatives.append({symbols[idx]: (i, float(row[top[0]] - row[idx]))
                                        for i, idx in enumerate(top)})
        return result
    except Exception:
        return text


# 只有标准词，没有易错字映射。岗位限定领域，短词还须有相邻术语或两个模型分歧。
_DOMAIN = re.compile(
    r"嵌入式|算法|电子|通信|硬件|电路|单片机|传感器|芯片|红外|信号处理|"
    r"数据结构|软件开发|计算机|编程|数组|排序|整数|数(?:字)?出现|有序表|串口|协议|寄存器|存储器|"
    r"收数据|发送数据|发数据|数据包|读写|板卡|板子|采样|断电|存储区|显示屏|"
    r"数据库|缓存|过期时间|响应时间|服务器|分布式|接口请求|并发量|吞吐量|"
    r"像素|时钟|下游.{0,10}数据|采集终端|数据采集|字节|链表|指针|"
    r"操作系统|线程|进程|并发|死锁|互斥|计数器|原子操作|滑动平均|滤波|温度|测温|标定|"
    r"FPGA|STM32|MCU|ASIC|RTL|DSP|数字设计", re.I)


def topic(text):
    """只返回一个固定分类标记，避免保留原句、数字或名字。"""
    if re.search("线程|进程|并发|死锁|互斥|计数器|原子操作", text):
        return "并发"
    if re.search("传感器|温度|滤波|采样|测温|标定", text):
        return "测温"
    return "工程技术" if _DOMAIN.search(text) else ""


_LEXICON = [
    (re.compile(cue), words.split()) for cue, words in (
        ("总线|数据|传输|信号|协议|时钟|脉冲|握手", "包头信号 包尾信号 帧头信号 帧尾信号 使能信号 复位信号 时钟信号 有效信号"),
        ("串口|总线|接口|接收|发送|收数据|发数据|通信", "串口 波特率 帧头 帧尾 校验位 起始位 停止位 缓冲区 中断"),
        ("缓冲|队列|环形|读写|指针|内存", "缓冲区 指针 下标 读指针 写指针 容量 溢出"),
        ("接口|请求|并发|服务|缓存|查询|过期|失效", "数据库 缓存 一致性 响应时间 失效时间 过期时间 吞吐量 命中率"),
        ("过期时间|超时时间|时长|周期|间隔", "调短 调长"),
        ("配置|保存|写|读取|存储|断电|初始化|固件", "参数 擦写 闪存 寄存器 扇区 地址 保存"),
        ("板子|板卡|读写|寄存器|校验|存储", "读回 写入 读出 复位"),
        ("出现|计数|统计|重复|频率", "次数 频次 频率 计数器"),
        ("排序|排好|下标|遍历|指针|数组|链表|整数", "数组 元素 索引 下标 哈希表 指针 链表"),
        ("屏幕|显示|图像|画面|帧率", "刷新 刷新率 像素 分辨率 对比度 灰度"),
        ("传感器|采集|测量|采样|温度|信号", "终端 读数 标定 采样率 量化 滤波 噪声 温漂"),
        ("温度|测温|湿度|采样|滤波|探头|压力|传感器|滑动", "传感器 过滤 平均 窗口 报警 误报 阈值 中值 校准"),
        ("并发|线程|进程|计数器|互斥|共享|死锁|同步", "线程 进程 变量 互斥量 原子操作 加锁 解锁 易变 死锁 临界区 自旋锁"),
        ("时序|周期|时钟|频率|逻辑", "延迟 约束 同步 异步 亚稳态 触发器 建立时间 保持时间"),
        ("探测器|成像|测温|红外", "黑体 响应率 坏点 焦平面 非均匀性"),
    )
]
_PROTECTED = re.compile(r"[不没无未非勿否多少几零一二两三四五六七八九十百千万亿吗呢么谁哪何]")


def select(text, domain="", protected=(), recent=""):
    if not isinstance(text, Hypotheses):
        return text
    raw, other, choices = str(text), text.best, text.alternatives
    if any(word in raw for word in protected):
        return raw
    if len(other) != len(raw):
        # 只采纳有真实尾音、前文逐字相同、解码器首选且明显领先的末尾问词。
        if (other == raw + "吗" and not raw.endswith(("吗", "嘛", "呢", "么"))
                and min((gap for rank, gap in choices[-1].values() if rank), default=0.) >= .8):
            return other
        return raw
    if not recent and not _DOMAIN.search(domain + " " + raw):
        return raw
    if sum(x != y for x, y in zip(raw, other)) > max(2, len(raw) // 3):
        return raw
    possible = []
    for cue, words in _LEXICON:
        for word in words:
            if word in raw:
                continue
            for start in range(len(raw) - len(word) + 1):
                end = start + len(word)
                heard = raw[start:end]
                if _PROTECTED.search(heard + other[start:end]):
                    continue
                local = cue.search(raw[max(0, start - 16):end + 16]) or cue.search(recent)
                # 时间调节的方向不能靠词表猜，要求第二模型逐字给出，且不能反转原意。
                if word in ("调短", "调长") and (
                        not local or word != other[start:end] or heard[-1] != word[-1]):
                    continue
                if not local and heard == other[start:end]:
                    continue
                candidates = [choices[start + j].get(ch) for j, ch in enumerate(word)]
                if not all(candidates):
                    continue
                ranks, gaps = zip(*candidates)
                # 领域偏置只在候选足够接近时参与。无局部语境时，至少一个字必须
                # 进入前两名，另一字进入前十，且两个模型本就有分歧。
                if not local and (min(ranks) > 1 or max(ranks) >= 10):
                    continue
                limit = 6 if local and max(ranks) < 10 else 3
                if (max(gaps) > 11.5 or sum(gaps) > 15 or min(ranks) > limit
                        or (heard == other[start:end] and max(ranks) > 3)):
                    continue
                # 同音候选竞争时，让本句已有的领域信息参与评分。
                cost = sum(gaps) / len(word) + (0. if local else 1.)
                possible.append((cost, start, end, word, max(ranks)))
    if not possible:
        return raw
    possible.sort()
    # 只在候选位置重叠时比较分差。同一句有多个独立的术语时，后续词要求
    # 每字都在前两位，不以已经修过的文字为依据再改第三处以外的词。
    chosen = []
    for cost, start, end, word, rank in possible:
        if chosen and (rank > 1 or len(chosen) >= 3):
            continue
        if any(a < end and b > start and (a, b, w) != (start, end, word) and c < cost + .5
               for c, a, b, w, _ in possible):
            continue
        chosen.append((start, end, word))
    for start, end, word in chosen:
        raw = raw[:start] + word + raw[end:]
    return raw
