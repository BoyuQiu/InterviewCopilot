"""本地语音识别。Silero 判定语音边界，SenseVoice 在说话过程中重复解码暂定片段。"""
import hashlib
import os
import re
from collections import deque
from functools import lru_cache
from threading import Lock
from time import perf_counter

import numpy as np

from . import acoustic
from .config import ROOT
from .live_quality import repair_domain_text

DIRECTORY = ROOT / "models" / "asr"
FILES = {
    "silero_vad.onnx": (643854, "9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6"),
    "model.int8.onnx": (237115547, "12ca1a2ae7ecf3e0019ef2822307ee0b5cadc9196569e379b4c4026f8205276d"),
    "tokens.txt": (315894, "f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc"),
}
RATE = 16_000
BLOCK = 512
END_SILENCE = 0.60


def ready(verify=False):
    try:
        for name, (length, sha) in FILES.items():
            path = DIRECTORY / name
            if path.stat().st_size != length:
                return False
            if verify:
                with path.open("rb") as fp:
                    if hashlib.file_digest(fp, "sha256").hexdigest() != sha:
                        return False
        return True
    except OSError:
        return False


@lru_cache(maxsize=1)
def recognizer():
    import sherpa_onnx as so

    if not ready(verify=True):
        raise RuntimeError("语音模型缺失或损坏，请在「模型管理 → 下载模型」中选择语音转写。")
    return so.OfflineRecognizer.from_sense_voice(
        model=str(DIRECTORY / "model.int8.onnx"),
        tokens=str(DIRECTORY / "tokens.txt"),
        # 先保留口述原文，避免逆文本规范化改写中英文型号及数词。
        language="zh", use_itn=False, num_threads=min(3, os.cpu_count() or 1),
    )


_decode_lock = Lock()


_TOPIC_LINE = re.compile(r"(?:说|回到|看|聊|谈|换到|介绍).{1,16}(?:项目|设计|系统|课题|论文|平台)$")
_TOPIC_NOUN = re.compile(r"毕业设计|课程设计|毕业论文|单片机|传感器|控制器|处理器|嵌入式|计算机|数据库|操作系统")


def _read_stream(model, samples):
    stream = model.create_stream()
    stream.accept_waveform(RATE, samples)
    model.decode_stream(stream)
    return stream.result.text.strip()


def _same_topic(first, alt):
    """仅接受短主题名中的一次增补或近字差异，不重写数字、否定或其他提问。"""
    if not _TOPIC_LINE.search(alt) or not _TOPIC_NOUN.search(alt):
        return False
    if re.findall(r"[a-zA-Z0-9零一二三四五六七八九十不没非无]",first) != re.findall(
            r"[a-zA-Z0-9零一二三四五六七八九十不没非无]",alt):
        return False
    i = next((i for i,(a,b) in enumerate(zip(first,alt)) if a!=b),len(first))
    if not any(m.start()<=i<m.end() for m in _TOPIC_NOUN.finditer(alt)):
        return False
    return (len(alt)==len(first) and alt[i+1:]==first[i+1:]
            or len(alt)==len(first)+1 and alt[i+1:]==first[i:])


class DecodedText(str):
    """已在 SenseVoice 帧分数上重排。只在终稿热词优先时需要原始结果。"""


@lru_cache(maxsize=1)
def _sense_scores():
    """Sherpa 的文本接口没有逐帧候选。仅在有歧义的终稿加载同一份已校验权重。"""
    if not ready(verify=True):
        return None
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = min(3, os.cpu_count() or 1)
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    session = ort.InferenceSession(str(DIRECTORY / "model.int8.onnx"),
                                   sess_options=options, providers=["CPUExecutionProvider"])
    meta = session.get_modelmeta().custom_metadata_map
    params = [np.fromstring(meta[key], sep=",", dtype=np.float32)
              for key in ("neg_mean", "inv_stddev")]
    tokens = tuple(line.rsplit(" ", 1)[0] for line in
                   (DIRECTORY / "tokens.txt").read_text("utf-8").splitlines())
    controls = {"language": np.array([int(meta["lang_zh"])], np.int32),
                "text_norm": np.array([int(meta["without_itn"])], np.int32)}
    return session, params, tokens, controls


def _ctc_choice(slot, scores, tokens):
    """CTC 折叠后按字符定位，候选必须与字母来自同一个发射帧，且其余文字完全对齐。"""
    head, letter, tail, word = slot
    ids = scores.argmax(axis=1)
    frames = np.flatnonzero((ids != 0) & np.r_[True, ids[1:] != ids[:-1]])
    spans = [(i, tokens[ids[i]].lstrip("▁")) for i in frames
             if not tokens[ids[i]].startswith("<|") and tokens[ids[i]] != "▁"]
    target = head + letter + tail
    emitted = "".join(t for _, t in spans).lower()
    # 两种前端的舍入可能使汉字直接成为第一候选。仍要求原字母在同帧且分差小。
    if len(spans) != len(target) or emitted not in (target, head + word[-1] + tail):
        return None
    frame = spans[len(head)][0]
    row = scores[frame]
    # 不跨帧找近音，不让领域词越过高置信度字母。空白符、未知字也参与排名。
    close = {tokens[idx].lstrip("▁").lower() for idx in np.argpartition(row, -3)[-3:]
             if row[ids[frame]] - row[idx] <= 2.5}
    if word[-1] in close and letter in close:
        return head + word[-1] + tail
    return None


def _score_frames(pcm):
    decoder = _sense_scores()
    if decoder is None:
        return None
    session, params, tokens, controls = decoder
    x = acoustic.features(np.asarray(pcm, dtype=np.float32), *params)
    scores = session.run(["logits"], dict(controls, x=x[None],
                         x_length=np.array([len(x)], np.int32)))[0][0]
    return scores, tokens


def _rescore_letter(first, pcm):
    if not isinstance(pcm, acoustic.FinalPCM) or not 3 <= len(first) <= 90:
        return None
    slot = acoustic._mixed_slot(first)
    if slot is None:
        return None
    try:
        frames = _score_frames(pcm)
        if frames is None:
            return None
        selected = _ctc_choice(slot, *frames)
        if selected:
            result = DecodedText(selected)
            result.initial = first
            return result
    except Exception:
        # 额外会话内存不足、模型输出变化时仍可用原识别器和可选副模型。
        return None
    return None


def _rescore_subject(result, pcm):
    probe = acoustic.topic_probe(result)
    if not probe:
        return result
    try:
        start, end, terms = probe
        scores, tokens = _score_frames(pcm)
        ids = scores.argmax(axis=1)
        indices = np.flatnonzero((ids != 0) & np.r_[True, ids[1:] != ids[:-1]])
        spans = [(i, tokens[ids[i]].lstrip("▁")) for i in indices
                 if not tokens[ids[i]].startswith("<|") and tokens[ids[i]] != "▁"]
        if len(spans) != len(result) or "".join(t for _, t in spans[start:end]) != result[start:end]:
            return result
        rows = []
        for i, _ in spans[start:end]:
            row = scores[i]
            top = np.argpartition(row, -12)[-12:]
            rows.append({tokens[j].lstrip("▁"): float(row.max()-row[j]) for j in top})
        accepted = []
        for word in terms:
            gaps = [row.get(ch, 99.) for row, ch in zip(rows, word)]
            # 短词需更强逐帧支持，长词须有主模型原字作锚。绝不补齐候选集之外的字。
            if len(word) == 2:
                ok = max(gaps) <= 3. and sum(gaps) <= 4.5
            else:
                ok = min(gaps) == 0. and max(gaps) <= 6. and sum(gaps) <= 10.
            if ok:
                accepted.append(word)
        if len(accepted) == 1:
            result.mixed = result[:start] + accepted[0] + result[end:]
    except Exception:
        pass
    return result


def _review_constraint(result, pcm):
    """只对候选明确的残损条件问句，变速 5% 再核对发射帧与停顿。"""
    try:
        candidate = acoustic._conditional_candidate(result)
        if candidate is None:
            return result
        proposed, start, who, ask = candidate
        import soxr
        changed = soxr.resample(np.asarray(pcm, dtype=np.float32), RATE, RATE * 1.05, quality="MQ")
        scores, tokens = _score_frames(changed)
        ids = scores.argmax(axis=1)
        indices = np.flatnonzero((ids != 0) & np.r_[True, ids[1:] != ids[:-1]])
        spans = [(i, tokens[ids[i]].lstrip("▁")) for i in indices
                 if not tokens[ids[i]].startswith("<|") and tokens[ids[i]] != "▁"]
        if (len(spans) != len(result) or "".join(ch for _,ch in spans) != result
                or spans[who][0] - spans[who-1][0] < 6):
            return result
        for j, ch in enumerate(proposed):
            if ch == result[j]:
                continue
            frame, _ = spans[j]
            row = scores[frame]
            limit, gap = (4, 6.) if start <= j < who else (2, 4.5 if j == ask else 3.)
            if not any(tokens[k].lstrip("▁") == ch and row.max() - row[k] <= gap
                       for k in np.argpartition(row, -limit)[-limit:]):
                return result
        result.constraint = proposed, start
    except Exception:
        # 可选复核失败时，仍由原有链路决定是否需人工核对。
        pass
    return result


def recognize(samples):
    with _decode_lock:
        model = recognizer()
        pcm = np.asarray(samples, dtype=np.float32)
        first = _read_stream(model, pcm)
        # 短的项目切换语一处误听会影响后续多轮。仅对缺少明确主题的引导语
        # 重解码原 PCM，补边不增加实际等待，不把文档或参考问题喂进声学模型。
        if len(pcm)<=4*RATE and _TOPIC_LINE.search(first) and not _TOPIC_NOUN.search(first):
            for pad in (10*BLOCK, 5*BLOCK):
                second = _read_stream(model, np.pad(pcm, pad))
                if _same_topic(first, second):
                    first = second
                    break
        result = _rescore_letter(first, samples) or _rescore_subject(acoustic.review(first, samples), samples)
        return _review_constraint(acoustic.review_terms(result, samples, _score_frames), samples)


class Terminology:
    """处理常见英文缩写的拆读和别名。热词为识别后修正，不存储语音。"""

    terms = ("FPGA Verilog VHDL STM32 MCU PCB RTOS FreeRTOS μC/OS UART USART SPI I2C "
             "ADC DAC DMA PWM MOSFET FIFO CDC RTL SRAM DDR JTAG GPIO ARM RISC-V "
             "Linux C++ Python SQL TCP UDP TCP/IP USB MQTT RTC ISR CPOL CPHA DSP "
             "HTTP HTTPS API CPU GPU PCBA RS-485 RS-232 Vivado Zynq MATLAB LabVIEW "
             "NETD NUC FPA ROIC MTF SNR ISP FFT DFT FIR IIR Wi-Fi BLE "
             "数字电路 模拟电路 信号与系统 嵌入式系统").split()
    aliases = {
        "艾弗皮基诶": "FPGA", "C加加": "C++", "C plus plus": "C++",
        "STM三十二": "STM32", "STM三二": "STM32", "I方C": "I2C", "I平方C": "I2C",
        "I²C": "I2C", "I二C": "I2C", "IIC总线": "I2C总线", "TCPIP": "TCP/IP",
        "uC/OS": "μC/OS", "uCOS": "μC/OS", "CAN总线": "CAN总线", "CAN协议": "CAN协议",
        "CAN通信": "CAN通信", "嵌入式系桶": "嵌入式系统",
        "艾二西": "I2C", "I squared C": "I2C", "艾方西": "I2C", "I square C": "I2C",
        "迪艾姆诶": "DMA", "优艾阿提": "UART", "优艾尔踢": "UART",
        "艾斯皮艾": "SPI", "诶斯皮艾": "SPI", "艾弗皮吉诶": "FPGA",
        "RISC V": "RISC-V", "I two C": "I2C", "优艾尔提": "UART",
        "RS485": "RS-485", "RS232": "RS-232", "R S 四八五": "RS-485",
        "艾斯皮埃": "SPI", "艾二C": "I2C",
    }
    # 合成语音中 DMA、SPI 可能被拆读成 DNAA、SP PI。只在硬件语境纠正，
    # 避免把其他领域的 DnaA 等专有名词替换成通信术语。
    hardware = re.compile(
        r"传输|传送|搬运|存储器|内存|总线|串口|中断|串行|通信|通讯|协议|外设|"
        r"寄存器|控制器|波特率|时钟|嵌入式|引脚|接口|模式|优先级|看门狗|任务|调度|"
        r"内核|信号量|队列|采样|起始条件|应答位|上拉|下拉|实时|"
        r"(?<![A-Za-z])(?:CPU|UART|USART|STM32|FPGA|SPI|I2C|DMA|ADC|DAC|PWM|TCP|UDP)(?![A-Za-z])",
        re.I)
    biological = re.compile(r"蛋白|细胞|基因|染色体|复制起点|protein|gene|replication|chromosom", re.I)
    misheard = re.compile(r"(?<![A-Za-z0-9])(?:(D\s*N\s*A(?:\s*A)?)|S\s*P\s*P\s*I)(?![A-Za-z0-9])", re.I)

    def __init__(self, hotwords="", domain=""):
        self.domain = domain or ""
        self.recent = {}
        canon = {t: t for t in self.terms}
        canon.update(self.aliases)
        self.user_keys = set()
        for part in re.split(r"[，,、;\n；]", hotwords[:4096]):
            src, sep, dest = part.strip().partition("=")
            src = src.strip()
            dest = dest.strip() if sep else src
            if 1 <= len(src) <= 50 and 1 <= len(dest) <= 50:
                canon[src] = dest
                self.user_keys.add(self.key(src))
        # 仅把字符当字面量，用户热词不解释为正则表达式。
        self.table = {self.key(k): v for k, v in canon.items()}
        keys = sorted(self.table, key=len, reverse=True)
        variants = []
        for key in keys:
            expr = r"\s*".join(map(re.escape, key))
            if key[0].isascii():
                expr = r"(?<![A-Za-z0-9])" + expr
            if key[-1].isascii():
                expr += r"(?![A-Za-z0-9])"
            variants.append(expr)
        self.matcher = re.compile("|".join(variants), re.I)

    @staticmethod
    def key(word):
        return "".join(word.lower().split())

    def fix(self, text, final=True, *, source="", timestamp=None):
        if final:
            if isinstance(text, DecodedText) and any(key in self.key(text.initial) for key in self.user_keys):
                text = text.initial
            now = perf_counter() if timestamp is None else timestamp
            turns = self.recent.setdefault(source, deque(maxlen=2))
            # 不跨设备、长停顿或明确换话题传递语境。只记主模型原文的分类，
            # 复核改动不会成为下一轮的证据。
            if re.search(r"换个话题|另一个话题|说回|再聊聊|转到|接下来聊", text):
                turns.clear()
            recent = " ".join(tag for when, tag in turns if tag and 0 <= now - when < 12)
            topic = acoustic.topic(text)
            selected = acoustic.select(text, self.domain, self.user_keys, recent)
            text = acoustic._confirmed_constraint(text, selected, recent, self.user_keys)
            turns.append((now, topic))
        text = re.sub(r"<\|[^|]*\|>", "", text).strip()
        protected = []

        def replace(match):
            mapped = self.table.get(self.key(match[0]), match[0])
            if self.key(match[0]) in self.user_keys:
                # 用户热词的输出是最终结果，不能被后续硬件误听纠正再次改写。
                placeholder = f"\ue000{len(protected)}\ue001"
                protected.append(mapped)
                return placeholder
            return mapped

        text = self.matcher.sub(replace, text)
        standalone_misheard = re.search(r"(?<![A-Za-z0-9])(?:DNAA|SPPI)(?![A-Za-z0-9])", text)
        if (not self.biological.search(text)
                and (self.hardware.search(text) or standalone_misheard)):
            text = self.misheard.sub(lambda m: "DMA" if m[1] else "SPI", text)
            # 仅在并列串行协议时补回漏读的 P，保留 SI 单位、信号完整性和自定义热词。
            text = re.sub(r"(?<![A-Za-z0-9])((?:UART|USART|I2C)\s*(?:和|与|、|跟)\s*)SI(?=\s*(?:通信|通讯)?协议)",
                          r"\g<1>SPI", text, flags=re.I)
        text = self._contextual_repair(text)
        text = repair_domain_text(text, self.domain)
        for index, value in enumerate(protected):
            text = text.replace(f"\ue000{index}\ue001", value)
        if not final or not text:
            return text
        zh = re.search(r"[\u4e00-\u9fff]", text)
        closing = "”’」』）)]】》\"'"
        core = text.rstrip(closing)
        tail = core[-1] if core else ""
        if tail in "。？！…!?.":
            if tail in "。.":
                body = core[:-1].rstrip()
                question = bool(
                    re.search(r"(?:是什么|为什么|为何|怎么(?:样|办|做|配置|实现|验证|排查)?|如何|怎样|"
                              r"能否|可否|能不能|是否|有哪些|哪些|什么|吗|呢|么)$", body, re.I)
                    or (not zh and re.match(r"(?:what|why|how|when|where|who|which|can you|could you)\b",
                                            body, re.I)))
                if question:
                    suffix = text[len(core):]
                    text = body + ("？" if zh else "?") + suffix
            return text
        if tail in "，,：:；;":
            return text
        question = (re.search(r"怎么|如何|为什么|什么|能否|哪些|几根|[吗呢么]$", core) if zh else
                    re.match(r"(?:what|why|how|when|where|who|which|can you|could you)\b", core, re.I))
        text += ("？" if zh else "?") if question else ("。" if zh else ".")
        return text

    def _contextual_repair(self, text):
        """修正常见的技术词漏字、拆字和近音误识；每条规则都限定在对应语境。"""
        hardware = bool(self.hardware.search(text))
        if hardware:
            # SenseVoice 对 I2C 常输出“I R T”“I 二 T”；只在硬件语境合并。
            text = re.sub(r"(?<![A-Za-z0-9])I\s*(?:R|二|2|两)\s*(?:T|C|西)(?![A-Za-z0-9])",
                          "I2C", text, flags=re.I)
            # “US 和 UART”只出现在串口比较里，恢复为 USART，普通英文 US 不动。
            text = re.sub(r"(?<![A-Za-z0-9])U\s*S(?=\s*(?:和|与|、)\s*UART(?![A-Za-z0-9]))",
                          "USART", text, flags=re.I)
            # “看总线”是 CAN 总线在并列协议里的近音误识；“看总线空闲状态”是正常动宾短语。
            text = re.sub(r"看\s*总线(?=\s*(?:和|与|、|跟)\s*(?:UART|USART|SPI|I2C|LIN|SI(?![A-Za-z]))\b)",
                          "CAN总线", text, flags=re.I)
            # 并列 CAN/UART/USART/I2C 时，漏读的 S-P-I 常被识别成 SI。
            text = re.sub(
                r"(?<![A-Za-z0-9])((?:CAN(?:总线)?|UART|USART|I2C)\s*(?:和|与|、|跟)\s*)"
                r"SI(?=\s*(?:有什么|的区别|区别|的差异|和|与|、|$))",
                r"\g<1>SPI", text, flags=re.I)
            # 只有句子里已明确出现中断主题时才把“中段优先级”视为漏字；DMA 传输的“中段”是正常中文。
            if re.search(r"中断(?:服务|嵌套|向量|响应|处理|优先级|上下文|函数|标志|触发)|STM32|单片机|MCU|NVIC|Cortex", text, re.I):
                text = re.sub(r"中段(?=优先级|响应|处理|服务|向量|嵌套|屏蔽|标志|触发)", "中断", text)
            # DMA 的 D 被吞掉时只剩 DA；有搬运/通道语义且无数模转换语义才修复。
            if (re.search(r"搬运|存储器|内存|外设|通道|直接访问|数据传输", text)
                    and not re.search(r"转换|模拟|输出|电压|音频|解码|DAC|放大器|运放|数模|传感器", text, re.I)):
                text = re.sub(
                    r"(?<![A-Za-z0-9])D\s*A(?=\s*(?:是|在|怎么|如何|搬运|传输|通道|控制器|请求|寄存器))",
                    "DMA", text, flags=re.I)
            # 合成语音会把 μC/OS 读成“P O S”；要求同时出现 Linux 与 RTOS 语义。
            if (re.search(r"Linux", text, re.I)
                    and (re.search(r"任务|实时|内核|调度|信号量|嵌入式", text)
                         or re.search(r"P\s*O\s*S\s*(?:和|与|、)\s*Linux", text, re.I))
                    and not re.search(r"POS\s*(?:机|终端)|收银|零售|销售点", text, re.I)):
                text = re.sub(r"(?<![A-Za-z])P\s+O\s+S(?![A-Za-z])", "μC/OS", text)
            # 波特率上下文中的“与 A R D”是 UART 漏字，不改普通英文单词。
            text = re.sub(r"与\s*A\s*R\s*D(?=\s*的?\s*波特率)", "UART", text, flags=re.I)
        if re.search(r"RTOS|任务|调度|实时|内核|信号量|队列|嵌入式", text, re.I):
            # FreeRTOS 的 O 被吞掉时可能变成 FREE R T S；普通 RTS 串口流控不替换。
            text = re.sub(r"(?<![A-Za-z])FREE\s+R\s+T\s+S(?![A-Za-z])",
                          "FreeRTOS", text, flags=re.I)
        if re.search(r"TCP|UDP|传输层|网络|协议|连接", text, re.I):
            text = re.sub(r"(?<![A-Za-z])U\s*P(?=\s*(?:的?\s*(?:区别|协议|连接|端口)|和\s*TCP))",
                          "UDP", text, flags=re.I)
        if re.search(r"SPI|CPOL", text, re.I):
            # SPI 时钟极性/相位成对出现时，CPHA 的 H 被吞会变成 C P A A。
            text = re.sub(r"(?<![A-Za-z])C\s*P\s*A\s*A(?![A-Za-z])",
                          "CPHA", text, flags=re.I)
        if re.search(r"引用|const|模板|指针|命名空间|STL|编译|C\+\+", text, re.I):
            # 只修 C++ 术语附近的两个已复现误识，不改普通“一家家”或英文 CO。
            text = re.sub(r"一家家(?=\s*里的\s*(?:CO|const)\b)", "C++", text)
            text = re.sub(r"(?<![A-Za-z])CO(?=\s*(?:和|与|、)?\s*引用)", "const", text)
        return text


class Segmenter:
    """每路独立降噪、VAD 和分段。输入任意长度 16 kHz 浮点单声道。"""

    def __init__(self, silence=END_SILENCE):
        import sherpa_onnx as so

        cfg = so.VadModelConfig()
        cfg.silero_vad.model = str(DIRECTORY / "silero_vad.onnx")
        cfg.silero_vad.min_speech_duration = 0.128
        cfg.silero_vad.min_silence_duration = silence
        cfg.silero_vad.max_speech_duration = 10.0
        cfg.silero_vad.threshold = 0.45
        self.vad = so.VoiceActivityDetector(cfg, buffer_size_in_seconds=30)
        self.buffer = np.empty(0, dtype=np.float32)
        self.count = 0
        self.floor = 0.0005
        self.recent = deque(maxlen=68)
        self.accepted = 0
        self.prefix = np.empty(0, dtype=np.float32)

    def feed(self, samples):
        data = np.concatenate((self.buffer, samples))
        end = len(data) // BLOCK * BLOCK
        self.buffer = data[end:].copy()
        for i in range(0, end, BLOCK):
            frame = data[i:i + BLOCK]
            frame -= frame.mean()
            # 安静片段更新噪声底，轻度衰减低能量背景，保留语音起音。
            rms = float(np.sqrt(np.mean(frame * frame)))
            if not self.vad.is_speech_detected() and rms < 0.012:
                self.floor = 0.97 * self.floor + 0.03 * rms
            if rms < self.floor * 2:
                frame *= max(0.18, rms / (2 * self.floor + 1e-8))
            self.recent.append(frame.copy())
            self.vad.accept_waveform(frame)
            self.accepted += len(frame)
            yield from self.drain()
            if self.vad.is_speech_detected():
                if self.count == 0 and self.recent:
                    # 额外保留起音前最多 64 ms，降低截掉爆破音或首字的风险。
                    n = (len(self.vad.current_segment.samples) + BLOCK - 1) // BLOCK
                    prefix = list(self.recent)[-16:][:-n][-2:]
                    if prefix:
                        self.prefix = np.concatenate(prefix)
                self.count += 1
                if self.count == 5 or (self.count > 5 and (self.count - 5) % 11 == 0):
                    part = np.asarray(self.vad.current_segment.samples, dtype=np.float32)
                    yield np.concatenate((self.prefix, part)), False

    def drain(self):
        while not self.vad.empty():
            speech = self.vad.front
            tail = np.asarray(speech.samples, dtype=np.float32)
            trailing = self.accepted - (speech.start + len(tail))
            yield acoustic.with_tail(np.concatenate((self.prefix, tail)), self.recent, trailing), True
            self.vad.pop()
            self.count = 0
            self.recent.clear()
            self.prefix = np.empty(0, dtype=np.float32)

    def finish(self, samples):
        yield from self.feed(np.pad(samples, (0, BLOCK)))
        self.vad.flush()
        yield from self.drain()
        self.vad.reset()
        self.accepted = 0
        self.recent.clear()
        self.count = 0
        self.buffer = np.empty(0, dtype=np.float32)
        self.prefix = np.empty(0, dtype=np.float32)
