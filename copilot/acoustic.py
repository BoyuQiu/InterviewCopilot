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


def _mixed_slot(text):
    """只复核单个字母恰好占据已知中文术语末字的终稿。"""
    match = re.fullmatch(r"([一-鿿]+) *([A-Za-z]) *([一-鿿]{3,})", text)
    if not match:
        return None
    head, letter, tail = match.groups()
    # 字母作变量、物理量、信号名或通道名时不得补词；多字母缩写根本不进入此路径。
    if re.match(r"值|因数|因子|通道|分量|轴|参数|变量|信号|端|脚|输入|输出|矩阵|格式|函数|系数|位|接口|线", tail):
        return None
    words = {word for cue, group in _LEXICON if cue.search(tail[:10]) for word in group
             if len(word) >= 2 and head.endswith(word[:-1]) and not _PROTECTED.search(word)}
    if len(words) != 1:
        return None
    return head, letter.lower(), tail, words.pop()


def _mixed_choice(slot, best, choices):
    """两模型只在该词局部对齐。相差一帧字符时允许词外错位，绝不拷贝副模型的其他字。"""
    head, letter, tail, word = slot
    prefix = head[:len(head) - len(word) + 1]
    anchor = prefix[-2:]
    positions = [i for i in range(max(0, len(prefix) - 1), len(prefix) + 2)
                 if i >= len(anchor) and best[i-len(anchor):i] == anchor
                 and best[i+len(word):i+len(word)+3] == tail[:3]]
    if len(positions) != 1:
        return None
    rows = choices[positions[0]:positions[0]+len(word)]
    # 主模型已听到的汉字在副模型也要有支持；末位的字母与目标汉字必须同在前两位。
    if any(row.get(char, (99, 99))[0] >= 4 or row.get(char, (99, 99))[1] > 2.5
           for row, char in zip(rows[:-1], word[:-1])):
        return None
    for char in (word[-1], letter):
        rank, gap = rows[-1].get(char, (99, 99))
        if rank > 1 or gap > 4.0:
            return None
    return prefix + word + tail


def _compound_slots(text):
    """一个字母夹在中文长术语内、疑似缺一音节时才尝试复核。"""
    for _, words in _LEXICON:
        for word in words:
            if len(word) < 5 or _PROTECTED.search(word):
                continue
            for start in range(len(text) - len(word) + 2):
                end = start + len(word) - 1
                heard = text[start:end]
                if (heard[0] == word[0] and heard[-1] == word[-1]
                        and re.search("[a-zA-Z]", heard) and not _PROTECTED.search(heard)):
                    yield start, end, word


def _mixed_review(text, compact, slots, scores, symbols):
    """边界、长度和候选共同约束。保留字母、数值和人称，除非整个长术语强匹配。"""
    top = [symbols[i] for i in scores.argmax(axis=1)]
    edits = set()
    if slots and len(top) == len(compact) + 1:
        for start, end, word in slots:
            best = top[start:end+1]
            if best[0] != word[0] or best[-1] != word[-1]:
                continue
            diff = [k for k, c in enumerate(word) if best[k] != c]
            if len(diff) > 1 or any(token.isascii() for token in best):
                continue
            if diff:
                i = diff[0]
                row = scores[start+i]
                if not any(symbols[j] == word[i] and row.max()-row[j] <= 2.
                           for j in np.argpartition(row, -10)[-10:]):
                    continue
            edits.add(compact[:start] + word + compact[end:])
    elif len(top) == len(compact) and re.search(r"问|话题|再聊", text):
        # 连写的缩写可能是按字母拆开的 BPE。只借用字母以外的问词，保持原大小写和空格。
        top = [t.removesuffix("@@") if re.fullmatch("[a-zA-Z]@@", t) else t for t in top]
        diff = [i for i, c in enumerate(compact) if top[i].lower() != c.lower()]
        if len(diff) == 1:
            k = diff[0]
            pair = "".join(top[k:k+2])
            if (pair in ("怎么", "怎样", "什么", "如何", "为何") and not compact[k].isascii()
                    and not _PROTECTED.search(compact[k]) and k + 2 < len(top)):
                row = scores[k]
                hi = np.partition(row, -2)
                if hi[-1] - hi[-2] >= 4.:
                    pos = [i for i,c in enumerate(text) if c != " "][k]
                    edits.add(text[:pos]+top[k]+text[pos+1:])
    if len(edits) != 1:
        return text
    result = Hypotheses(text)
    result.best, result.alternatives, result.mixed = "".join(top), [], edits.pop()
    return result


def review(text, pcm):
    if not isinstance(pcm, FinalPCM) or not 3 <= len(text) <= 90:
        return text
    slot = None
    compact = text
    probe = False
    slots = ()
    if not re.fullmatch(r"[一-鿿]+", text):
        slot = _mixed_slot(text)
        if slot is None:
            # 一处字母变量不应屏蔽句中其他汉字。仅在有明确工程语境且
            # 字母被两侧汉字包围时复核汉字，变量和空格保留原样。
            if not (re.fullmatch(r"[一-鿿]+ *[a-zA-Z] *[一-鿿]+", text)
                    and re.search(r"电路|振荡|滤波|信号处理|处理器|数字逻辑", text)):
                if not re.fullmatch(r"[一-鿿]+(?: *[A-Za-z]){1,4} *[一-鿿]+", text):
                    return text
                compact = text.replace(" ", "")
                if len(re.findall("[a-zA-Z]", compact)) == 1:
                    slots = tuple(_compound_slots(compact))
                if not slots and not re.search(r"问|话题|再聊", text):
                    return text
                probe = True
            compact = text.replace(" ", "")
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
        if probe:
            return _mixed_review(text, compact, slots, scores, symbols)
        if slot:
            if abs(len(scores) - len(text.replace(" ", ""))) > 1:
                return text
        elif len(scores) not in (len(compact), len(compact) + int(extra and compact == text)):
            return text
        best = "".join(symbols[idx] for idx in scores.argmax(axis=1))
        if len(best) != len(scores) or not re.fullmatch("[一-鿿A-Za-z]+" if slot or compact != text else "[一-鿿]+", best):
            return text
        result = Hypotheses(text)
        result.best = best
        result.alternatives = []
        for row in scores:
            top = np.argpartition(row, -20)[-20:]
            top = top[np.argsort(-row[top])]
            result.alternatives.append({symbols[idx]: (i, float(row[top[0]] - row[idx]))
                                        for i, idx in enumerate(top)})
        if compact != text:
            j = next(i for i, ch in enumerate(compact) if ch.isascii())
            if best[j].lower() != compact[j].lower() or any(c.isascii() for i, c in enumerate(best) if i != j):
                return text
            aligned = iter(zip(best, result.alternatives))
            cells = [(" ", {}) if ch == " " else next(aligned) for ch in text]
            result.best = "".join(c for c, _ in cells)
            result.alternatives = [row for _, row in cells]
        if slot:
            result.mixed = _mixed_choice(slot, best, result.alternatives)
            if not result.mixed:
                return text
        return result
    except Exception:
        return text


# 只有标准词，没有易错字映射。岗位限定领域，短词还须有相邻术语或两个模型分歧。
_ALGORITHM = re.compile(r"数据结构|数组|链表|哈希表|遍历|下标|排序|查找|排好.{0,4}(?:数据|元素|整数|数列)|排好序.{0,12}(?:搜|找|查)")
_SQL = re.compile(r"数据库|索引|主键|外键|查询|数据表|(?:每一?|某一?|多)列|表.{0,4}(?:写入|更新|插入|删除)")
_DOMAIN = re.compile(
    r"嵌入式|算法|电子|通信|硬件|电路|单片机|传感器|芯片|红外|信号处理|波特率|校验|接收线|"
    r"定时器|按下|按键|按.{0,14}触发|滤掉|低通|高通|带通|总线|串行|任务调度|"
    r"数据结构|软件开发|计算机|编程|数组|排序|整数|数(?:字)?出现|有序表|串口|协议|寄存器|存储器|"
    r"收数据|发送数据|发数据|数据包|读写|板卡|板子|采样|断电|存储区|显示屏|"
    r"数据库|缓存|过期时间|响应时间|服务器|分布式|接口请求|并发量|吞吐量|"
    r"像素|时钟|下游.{0,10}数据|采集终端|数据采集|字节|链表|指针|"
    r"操作系统|线程|进程|并发|死锁|互斥|计数器|原子操作|滑动平均|滤波|温度|测温|标定|"
    r"FPGA|STM32|MCU|ASIC|RTL|DSP|数字设计", re.I)


def topic(text):
    """只返回一个固定分类标记，避免保留原句、数字或名字。"""
    if re.search("按键|按.{0,14}触发|消抖|去抖", text):
        return "按键"
    if re.search("串口|波特率|发送线|接收线|收发器", text):
        return "通信"
    if re.search("线程|进程|并发|死锁|互斥|计数器|原子操作", text):
        return "并发"
    if _SQL.search(text):
        return "数据库"
    if _ALGORITHM.search(text):
        return "数据结构"
    if re.search("传感器|温度|滤波|采样|测温|标定", text):
        return "测温"
    return "工程技术" if _DOMAIN.search(text) else ""


_LEXICON = [
    (re.compile(cue), words.split()) for cue, words in (
        ("总线|数据|传输|信号|协议|时钟|脉冲|握手", "包头信号 包尾信号 帧头信号 帧尾信号 使能信号 复位信号 时钟信号 有效信号"),
        ("串口|总线|接口|接收|发送|收数据|发数据|通信|波特率|校验|串行", "串口 端口 波特率 帧头 帧尾 校验位 起始位 停止位 缓冲区 中断 奇偶校验"),
        ("引脚|板子|通信|接收线|发送线|电压|电平", "接收线 发送线 时钟线 信号线 地电位 上拉电阻 下拉电阻"),
        ("电路|带宽|频率|振荡|滤波|电容|电感", "谐振 谐振频率 中心频率 品质因数 放大器 截止频率"),
        ("采样|通带|滤波|滤掉|频率|低通|高通|带通", "低通滤波器 高通滤波器 带通滤波器 混叠 高频 低频 采样率"),
        ("触发|中断|消抖|去抖|按下|松开|引脚", "按键 触点 抖动 边沿 上升沿 下降沿"),
        ("任务|看门狗|定时器|调度|处理器|按键", "中断 优先级 互斥锁 信号量 看门狗 定时器"),
        ("缓冲|队列|环形|读写|指针|内存", "缓冲区 指针 下标 读指针 写指针 容量 溢出"),
        ("接口|请求|并发|服务|缓存|查询|过期|失效", "数据库 缓存 一致性 响应时间 失效时间 过期时间 吞吐量 命中率"),
        ("过期时间|超时时间|时长|周期|间隔", "调短 调长"),
        ("配置|保存|写|读取|存储|断电|初始化|固件", "参数 擦写 闪存 寄存器 扇区 地址 保存"),
        ("板子|板卡|读写|寄存器|校验|存储", "读回 写入 读出 复位"),
        ("出现|计数|统计|重复|频率", "次数 频次 频率 计数器"),
        ("数据结构|排序|排好|下标|遍历|查找|指针|数组|链表|整数", "数组 元素 索引 下标 哈希表 指针 链表 排好序"),
        ("数据库|查询|索引|主键|外键|写入|插入|列", "索引 主键 外键 字段 事务 锁表 回滚 缓存"),
        ("读写|写入|更新|请求|访问|调用|插入|删除|切换|查询|操作", "频繁"),
        ("并发|同步|互斥|计数器|死锁|线程|进程|变量", "保护 共享 同步"),
        ("屏幕|显示|图像|画面|帧率", "刷新 刷新率 像素 分辨率 对比度 灰度"),
        ("传感器|采集|测量|采样|温度|信号", "终端 读数 标定 采样率 量化 滤波 噪声 温漂"),
        ("温度|测温|湿度|采样|滤波|探头|压力|传感器|滑动", "传感器 过滤 平均 窗口 报警 误报 阈值 中值 校准"),
        ("并发|线程|进程|计数器|互斥|共享|死锁|同步", "线程 进程 变量 互斥量 原子操作 加锁 解锁 易变 死锁 临界区 自旋锁"),
        ("时序|周期|时钟|频率|逻辑", "延迟 约束 同步 异步 亚稳态 触发器 建立时间 保持时间"),
        ("探测器|成像|测温|红外", "黑体 响应率 坏点 焦平面 非均匀性"),
    )
]
_PROTECTED = re.compile(r"[不没无未非勿否多少几零一二两三四五六七八九十百千万亿吗呢么谁哪何]")


_SUBJECT = re.compile(r"(?:聊聊|介绍|谈谈|说回|说说|主题|提问|问题|请问|话题|转到)([一-鿿]{2,6}?)(?=为什么|怎么|如何|怎样|是什么|有哪些|$)")
_SUBJECT_TERMS = frozenset(word for _, group in _LEXICON for word in group) | frozenset(
    w for w in _DOMAIN.pattern.split("|") if re.fullmatch("[一-鿿]{2,6}", w))


def topic_probe(result):
    """仅对有问句边界、两模型对名词有分歧且至少共享一个字的情况触发帧复核。"""
    if not isinstance(result, Hypotheses) or not result.alternatives or len(result.best) != len(result):
        return None
    m = _SUBJECT.search(result)
    if not m:
        return None
    start, end = m.span(1)
    heard, alt = m[1], result.best[start:end]
    if (heard == alt or heard in _SUBJECT_TERMS or _PROTECTED.search(heard+alt)
            or not re.fullmatch("[一-鿿]+", alt)):
        return None
    terms = []
    for word in _SUBJECT_TERMS:
        if len(word) != len(heard) or _PROTECTED.search(word):
            continue
        if not any(a == b or a == c for a,b,c in zip(word,heard,alt)):
            continue
        support = sum(result.alternatives[start+j].get(ch, (99,))[0] < 7
                      for j, ch in enumerate(word))
        if support >= max(2, len(word)-1):
            terms.append(word)
    if terms:
        return start, end, terms


_FILES = re.compile(r"下载|上传|断网|断点|续传|分段|分块|传输文件|文件传输")
_RESOURCE = re.compile(r"内存占用|显存占用|资源占用|带宽占用|磁盘占用|内存泄漏|资源泄漏")
_CLOCK = re.compile(r"(?:个|路|组|主|从|参考|系统|外部|内部|输入|输出)(?P<term>时钟|电平|脉冲|频率|周期)")
_IMAGE_OP = re.compile(r"缩小|放大|缩放|重采样|拉伸|裁剪|下采样|上采样|旋转|插值")


def _noun_in_context(raw, other, choices):
    """只重排有明确语法位置的名词。复用已有分数，不进行额外解码。"""
    if len(raw) != len(other) or raw == other or len(choices) != len(raw):
        return raw
    edits = set()

    def offer(start, word, max_rank=0, max_gap=0.):
        end = start + len(word)
        before = raw[start:end]
        if (not re.fullmatch("[一-鿿]+", before) or before == word
                or _RESOURCE.fullmatch(before) or _PROTECTED.search(before)
                or sum(a != b for a, b in zip(before, word)) != 1):
            return
        for row, char in zip(choices[start:end], word):
            rank, gap = row.get(char, (99, 99.))
            if rank > max_rank or gap > max_gap:
                return
        edits.add(raw[:start] + word + raw[end:])

    # 仅在出现负载、趋势或数值描述时使用指标名，不改写操作步骤中的动词。
    for m in _RESOURCE.finditer(other):
        if re.match(r"率|量|大小|过[高低大小]|升|降|偏|增|减少|越来越|持续|变|达到|多少|异常|严重|问题", raw[m.end():]):
            offer(m.start(), m.group())
    for m in _CLOCK.finditer(other):
        start = m.start("term")
        if raw[:start] == other[:start] and raw[m.end():] == other[m.end():]:
            offer(start, m["term"])
    if _FILES.search(raw):
        for m in re.finditer("文件|上传|下载|续传|断点|分块|分段", other):
            if m.group() != "文件" or not re.search("文献|文章|论文|学术|期刊|书籍|资料库|参考", raw):
                offer(m.start(), m.group())
        # 文件名词要求已存在首字，且传输语境明确。文献检索等保持主模型原文。
        if not re.search("文献|文章|论文|学术|期刊|书籍|资料库|参考", raw):
            for m in re.finditer("文", raw):
                i = m.start()
                if (i + 1 < len(raw) and raw[i+1] != other[i+1]
                        and re.search("下载|上传|传输|发送|接收|保存|解压|复制", raw[max(0, i-8):i])):
                    offer(i, "文件", 1, 3.)
    # 图像术语位于句首操作对象位置。两个识别器结果相同或有数量词时不改。
    visual_nouns = ("图像", "图片", "图标", "照片", "像素", "画面")
    if (raw[:2] not in visual_nouns and _IMAGE_OP.match(raw, 2) and raw[2:] == other[2:]
            and all(a != b for a,b in zip(raw[:2], other[:2]))
            and re.fullmatch("[一-鿿]{2}", raw[:2]) and not _PROTECTED.search(raw[:2])):
        for noun in visual_nouns:
            values = [row.get(char, (99, 99.)) for row, char in zip(choices[:2], noun)]
            if all(rank <= 2 and gap <= 5.5 for rank, gap in values) and sum(v[1] for v in values) <= 10.:
                edits.add(noun + raw[2:])
    return edits.pop() if len(edits) == 1 else raw


# 从通用问句的三个语法位置找候选。只在原动作和结尾都未识别成功时才额外解码。
_CONDITIONAL = re.compile(
    r"^(?:那)?(?:如果|假如|要是)(?:不想|不能|不允许|不希望|禁止|避免)"
    r".{1,16}?(?P<method>[一-鿿]{2})(?P<speaker>(?:你们?|您|大家)(?:会|可以|应该|要|打算|能|一般|通常)*)"
    r"(?P<question>[一-鿿]{2})(?P<action>[一-鿿]{2})$")
_WAIT_ACTIONS = ("等待", "阻塞", "延时", "轮询", "忙等", "休眠", "挂起")
_ASK_ACTIONS = ("处理", "实现", "解决", "替代", "改进")


def _conditional_candidate(result):
    """只考虑两模型在技术对象、条件动作、结尾动作上均有分歧的破碎终稿。"""
    if not isinstance(result, Hypotheses) or not result.alternatives or getattr(result, "mixed", None):
        return None
    raw, best, choices = str(result), result.best, result.alternatives
    m = _CONDITIONAL.fullmatch(raw)
    if not m or len(best) != len(raw) or len(choices) != len(raw):
        return None
    start, who, ask = m.start("method"), m.start("speaker"), m.start("question")
    if (m["method"] in _WAIT_ACTIONS or m["action"] in _ASK_ACTIONS
            or best[-2:] not in _ASK_ACTIONS or m["speaker"] != best[who:ask]
            or m["method"] == best[start:who] or raw[ask:ask+2] != best[ask:ask+2]
            or _PROTECTED.search(raw[start:who] + raw[-2:] + best[start:who] + best[-2:])):
        return None
    # 只允许副模型首选中的一个技术词校正，已有否定、数值、问词等保留。
    differences = [i for i in range(start) if raw[i] != best[i]]
    if len(differences) != 1 or _PROTECTED.search(raw[differences[0]] + best[differences[0]]):
        return None
    if not any(best[:start].find(word) <= differences[0] < best[:start].find(word)+len(word)
               for _, words in _LEXICON for word in words if word in best[:start]):
        return None
    methods = []
    for method in _WAIT_ACTIONS:
        ranks = [choices[start+j].get(ch, (99, 99.)) for j, ch in enumerate(method)]
        if min(i for i, _ in ranks) == 0 and max(i for i, _ in ranks) <= 5 and sum(g for _, g in ranks) <= 9.:
            methods.append(method)
    if len(methods) != 1:
        return None
    questions = []
    for question in ("怎么", "如何", "怎样"):
        if (sum(a != b for a, b in zip(m["question"], question)) == 1
                and all(choices[ask+j].get(ch, (99, 99.))[0] <= 1 for j, ch in enumerate(question))
                and not any(a != b and _PROTECTED.search(a) for a, b in zip(m["question"], question))):
            questions.append(question)
    if len(questions) != 1:
        return None
    proposed = best[:start] + methods[0] + m["speaker"] + questions[0] + best[-2:]
    # 与判题器采用同一约束，不为个人经历或意向恢复问句。
    from .engine import _method_constraint
    if not _method_constraint(proposed):
        return None
    return proposed, start, who, ask


def _confirmed_constraint(result, selected, recent, protected):
    evidence = getattr(result, "constraint", None)
    if not evidence or not recent or any(w in result for w in protected):
        return selected
    proposed, start = evidence
    # 原有术语重排与副模型独立认同情境，且同一声道的上文给出了相关主题。
    if selected[:start] != proposed[:start] or selected[start:] != result[start:]:
        return selected
    if not any(cue.search(recent) and any(word in selected[:start] for word in words)
               for cue, words in _LEXICON):
        return selected
    return proposed



def _term_proposals(raw, other, choices):
    """只提出可对齐的短术语，改动的每个字还要经过主模型发射帧复核。"""
    # 比较顺序位置时，副模型有时会多读结构助词。仅允许这一处插入，
    # 不能把原文已有的方向词反转，不能用词表补出任何方向。
    for match in re.finditer("最([左右前后])(?:边|侧|端|面)", other):
        k, end = match.start(1), match.end()
        aligned = other
        if len(other) == len(raw) + 1 and other[end:end+1] == "的":
            aligned = other[:end] + other[end+1:]
        if (len(aligned) == len(raw) and raw[k] not in "左右前后上下两内外东南西北旁"
                and raw[:k] == aligned[:k] and raw[k+1:] == aligned[k+1:]
                and re.search("相同|重复|相等|下标|索引|位置|查找", raw)
                and min((g for r,g in choices[k].values() if r), default=0) >= 4.):
            yield aligned, True, 2, 2.
    if len(raw) != len(other):
        return
    # 容量受限的对象须有明确语法位置，不把“条件”“附件”等改成文件。
    actions = r"(?:读|写|载入|加载|统计|计数|压缩|解析|分块|分片|排序|查找)"
    for m in re.finditer(r"(?:^|如果|假如|要是|当|这个|那个)([一-鿿]件)"
                         r"(?:过大|太大|很大|非常大|太长|太多|过多)", raw):
        k, end = m.start(1), m.end()
        if (m[1][0] in "文条附事软硬原零快邮信器配组部案证元固物稿" or raw[k:k+2] == other[k:k+2]
                or not re.search(actions, raw[end:])):
            continue
        if (choices[k].get("文", (99,99))[0] > 1 or choices[k].get("文", (99,99))[1] > 6.
                or choices[k+1].get("件", (99,99))[0] > 2 or choices[k+1].get("件", (99,99))[1] > 2.):
            continue
        candidate = raw[:k] + "文件" + raw[k+2:]
        # 同一容量条件后的方法问句。“么”须一致，两个模型均有紧邻的问词候选。
        if (re.match(r".么" + actions, raw[end:])
                and raw[end+1:end+4] == other[end+1:end+4]
                and choices[end].get("怎", (99,99))[0] <= 1 and choices[end].get("怎", (99,99))[1] <= 6.):
            candidate = candidate[:end] + "怎" + candidate[end+1:]
        yield candidate, False, 1, 4.
    # 放不下、耗尽等容量描述须在资源名称之后；副模型全文只允许一个分歧字。
    for m in re.finditer(r"内存(?=(?:也|都|又|还)?(?:放不下|装不下|不够|不足|溢出|耗尽|用完|占用))", other):
        k = m.end()-1
        if (raw[k] not in "存核层部网侧置外" and raw[:k] == other[:k] and raw[k+1:] == other[k+1:]
                and min((g for r, g in choices[k].values() if r), default=0.) >= 2.):
            yield other, False, 2, 2.
    # 给某项操作的步骤加锁。步骤由副模型确认，锁的动作须双方声学支持。
    for m in re.finditer(r"(?:这|那|每|某)一(步).锁", other):
        k = m.start(1)
        if (raw[k-2:k] == other[k-2:k] and raw[k+1:k+3] == other[k+1:k+3]
                and raw[k] != "步" and raw[k+1] not in "加解开死上门关挂闭链排"
                and re.search(r"(?:给|对|为).{0,8}(?:入|出|读|写|改|更新|访问|执行|操作)的?$", raw[:k-2])
                and choices[k+1].get("加", (99,99))[0] <= 1
                and choices[k+1].get("加", (99,99))[1] <= 3.):
            yield raw[:k] + "步加" + raw[k+2:], False, 3, 5.5
    # 双模型同意名词的边界。只有技术语境才允许使用通用名称。
    for word, cue, needs_algorithm in (
        ("单片机", r"电机|电源|启动|重启|复位|引脚|固件|烧录", False),
        ("存储空间", r"空间", True),
    ):
        for match in re.finditer(word[-2:], raw):
            end = match.end()
            start = end - len(word)
            if (start < 0 or raw[start:end] == word or not re.search(cue, raw)
                    or raw[start:end] == other[start:end]
                    or re.search("双|多|内存|磁盘|额外|剩余|可用|地址|栈|堆|缓存|临时", raw[start:end])):
                continue
            scores = [choices[start+i].get(ch, (99, 99.)) for i,ch in enumerate(word)]
            if (max(r for r,_ in scores) < 15 and max(g for _,g in scores) <= 6.
                    and sum(g for _,g in scores) < 15.):
                yield raw[:start] + word + raw[end:], needs_algorithm, 5, 3.
    # 比较关系由副模型逐字给出，限定两个对象间的关系，保留数字和否定词。
    if re.search("相交|相等|比较|重复|相同|节点|链表|指针|元素", raw):
        for m in re.finditer(r"的(值|键|地址|内容)(一样|相同|相等|一致)", other):
            i, j = m.span()
            if (raw[i] == "的" and raw[i:j] != m[0]
                    and not re.match("的(?:值|键|地址|内容)(?:一样|相同|相等|一致)", raw[i:j])
                    and sum(a != b for a,b in zip(raw[i:j], m[0])) <= 2
                    and raw[j:j+1] == other[j:j+1]
                    and all(min((g for r,g in row.values() if r), default=0) >= 1.
                            for row in choices[i:j])):
                yield raw[:i] + m[0] + raw[j:], True, 9, 6.


def review_terms(result, pcm, score_frames):
    """按需复核终稿，只有两模型分别支持时才保留一个备选。不保存语音。"""
    if (not isinstance(result, Hypotheses) or not result.alternatives
            or not re.fullmatch("[一-鿿]+", result)):
        return result
    try:
        proposals = list(_term_proposals(str(result), result.best, result.alternatives))
        if len(proposals) != 1:
            return result
        proposed, algorithm, rank, gap = proposals[0]
        edits = [(i, b) for i, (a,b) in enumerate(zip(result, proposed)) if a != b]
        if not edits or any(_PROTECTED.search(result[i]+ch+result.best[i]) for i,ch in edits):
            return result
        scores, tokens = score_frames(pcm)
        ids = scores.argmax(axis=1)
        indices = np.flatnonzero((ids != 0) & np.r_[True, ids[1:] != ids[:-1]])
        spans = [(i, tokens[ids[i]].lstrip("▁")) for i in indices
                 if not tokens[ids[i]].startswith("<|") and tokens[ids[i]] != "▁"]
        if len(spans) != len(result) or any(spans[i][1] != result[i] for i,_ in edits):
            return result
        for i, ch in edits:
            row = scores[spans[i][0]]
            if not any(tokens[k].lstrip("▁") == ch and row.max()-row[k] <= gap
                       for k in np.argpartition(row, -rank-1)[-rank-1:]):
                return result
        result.term = proposed, algorithm
    except Exception:
        pass
    return result


def select(text, domain="", protected=(), recent=""):
    if not isinstance(text, Hypotheses):
        return text
    raw, other, choices = str(text), text.best, text.alternatives
    if getattr(text, "mixed", None):
        normalized = raw.replace(" ", "").lower()
        return raw if any(key.lower() in normalized for key in protected) else text.mixed
    # 离线 WAV 可回看同一文件附近的分类。只用于限制候选词表，不读取或补写邻句内容。
    if not recent:
        recent = getattr(text, "nearby_topic", "")
    if any(word in raw for word in protected):
        return raw
    if getattr(text, "term", None):
        proposed, algorithm = text.term
        if not algorithm or "数据结构" in recent or _ALGORITHM.search(raw):
            return proposed
    if len(other) != len(raw):
        # 只采纳有真实尾音、前文逐字相同、解码器首选且明显领先的末尾问词。
        if (other == raw + "吗" and not raw.endswith(("吗", "嘛", "呢", "么"))
                and min((gap for rank, gap in choices[-1].values() if rank), default=0.) >= .8):
            return other
        return raw
    if not recent and not topic(raw) and not _DOMAIN.search(domain):
        return _noun_in_context(raw, other, choices)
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
                if any(ch.isascii() for ch in heard) or _PROTECTED.search(heard + other[start:end]):
                    continue
                local = cue.search(raw[max(0, start - 16):end + 16]) or cue.search(recent)
                # 时间调节的方向不能靠词表猜，要求第二模型逐字给出，且不能反转原意。
                if word in {"高频", "低频", "低通滤波器", "高通滤波器", "带通滤波器"} and heard[0] != word[0]:
                    continue
                if word == "窗口" and not local:
                    continue
                if word == "端口" and (not local or other[start:end] != word or heard[-1] != "口"):
                    continue
                if word in ("调短", "调长") and (
                        not local or word != other[start:end] or heard[-1] != word[-1]):
                    continue
                if word == "频繁" and (not local or not re.search(
                        r"(?:读写|写入|更新|请求|访问|调用|插入|删除|切换|查询|操作)(?:非常|很|比较|太|过于|更|特别)?$", raw[:start])):
                    continue
                if word == "按键" and (not local or re.search("司法|法院|诉讼|警方|犯罪|刑事|审理|侦查|判决|立案", raw)):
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
                # 仅在有数据库/数据结构语境且有动词支配时重排索引。
                # 两个识别器一致时，须有相同首字和实际声学候选，不能从文字凭空补词。
                governed = (word == "索引" and local and heard[0] == word[0] and
                            re.search(r"(?:建|加|创建|添加|删|删除|用|维护|重建|增加)(?:了|上|过|个)?$", raw[:start]) and
                            max(ranks) <= 5 and max(gaps) < 9)
                if (max(gaps) > 11.5 or sum(gaps) > 15 or min(ranks) > limit
                        or (heard == other[start:end] and max(ranks) > 3 and not governed)):
                    continue
                # 同音候选竞争时，让本句已有的领域信息参与评分。
                cost = sum(gaps) / len(word) + (0. if local else 1.)
                possible.append((cost, start, end, word, max(ranks)))
    if not possible:
        return _noun_in_context(raw, other, choices)
    possible.sort()
    # 只在候选位置重叠时比较分差。同一句有多个独立的术语时，后续词要求
    # 通常每字都在前两位，最多三处，已修文字不能成为下一处依据。
    chosen = []
    for cost, start, end, word, rank in possible:
        # 对三字以上且只有一个错位的术语，允许最多一个低排名字。
        anchored = (len(word) >= 3 and rank <= 3
                    and sum(a != b for a, b in zip(word, raw[start:end])) == 1)
        if chosen and ((rank > 1 and not anchored) or len(chosen) >= 3):
            continue
        if any(a < end and b > start and (a, b, w) != (start, end, word) and c < cost + .5
               for c, a, b, w, _ in possible):
            continue
        chosen.append((start, end, word))
    for start, end, word in chosen:
        raw = raw[:start] + word + raw[end:]
    return raw
