"""导入单个已授权的问题音频。仅解码 WAV，不启用设备或外部解码器。"""
import os
from pathlib import Path
import wave

from . import acoustic, audio


MAX_SECONDS = 120
MAX_BYTES = 64 * 1024 * 1024
FORMAT_HINT = "请选择 16 位 PCM WAV，单声道或双声道，8–96 kHz，最长 2 分钟。"


def _finish(rows, terms, echo, stopped):
    tags = [acoustic.topic(text) for text, _, _ in rows]
    switches = [any(key in text for key in ('换个话题', '接下来', '另一个话题', '再聊聊', '转到')) for text, _, _ in rows]
    results = []
    for i, (text, ms, at) in enumerate(rows):
        if stopped():
            return []
        if (isinstance(text, acoustic.Hypotheses) and not tags[i]
                and not switches[i]):
            # 只借用临近原始段落的粗分类，不保留词、音频或文件名。相邻主题冲突时不借用。
            nearby = {tags[j] for j in range(max(0, i - 3), min(len(rows), i + 4))
                      if tags[j] in ("并发", "数据库", "数据结构") and abs(rows[j][2] - at) < 12
                      and not any(switches[min(i, j):max(i, j) + 1])}
            if len(nearby) == 1:
                text.nearby_topic = next(iter(nearby))
        fixed = terms.fix(text, True, source="system", timestamp=at)
        if fixed and echo.accept("system", fixed, at):
            results.append((fixed, ms, at))
    return results


def decode_wav(filename, hotwords, domain, silence, stopped):
    """共享设备声道处理与终稿解码。按音频时间保留停顿，整段成功后才交给界面。"""
    if stopped():
        return []
    try:
        with Path(filename).open("rb") as raw:
            if os.fstat(raw.fileno()).st_size > MAX_BYTES:
                raise ValueError(FORMAT_HINT)
            with wave.open(raw, "rb") as wav:
                frames, rate = wav.getnframes(), wav.getframerate()
                channels = wav.getnchannels()
                if (wav.getcomptype() != "NONE" or wav.getsampwidth() != 2
                        or channels not in (1, 2) or not 8000 <= rate <= 96000
                        or not 0 < frames <= MAX_SECONDS * rate):
                    raise ValueError(FORMAT_HINT)
                if not audio.ready(verify=True):
                    raise ValueError("请先在模型管理中安装或修复语音转写模型。")
                if stopped():
                    return []
                channel = audio.Channel(rate, channels, silence)
                terms = audio.Terminology(hotwords, domain)
                echo = audio.EchoFilter()
                results = []
                offset = 0
                while not stopped():
                    size = min(rate // 32, frames - offset)
                    if size:
                        data = wav.readframes(size)
                        if len(data) != size * channels * 2:
                            raise ValueError("WAV 音频不完整，请重新导出文件。")
                        offset += size
                        _, pieces = channel.process(data, offset / rate, auto_gain=False)
                    else:
                        # 文件末尾可能没有静音，须冲出重采样器与 VAD 中的最后一句。
                        pieces = channel.finish_gap(offset / rate + channel.gap + 1)
                    at = max(0, offset / rate - (silence if size else 0))
                    for samples, final in pieces:
                        if stopped():
                            return []
                        if not final:
                            continue
                        start = audio.clock()
                        text = audio.recognize(samples)
                        if text:
                            results.append((text, (audio.clock() - start) * 1000, at))
                    if not size:
                        return _finish(results, terms, echo, stopped)
                return []
    except (wave.Error, EOFError, OSError, OverflowError) as exc:
        raise ValueError("无法读取音频。" + FORMAT_HINT) from exc
