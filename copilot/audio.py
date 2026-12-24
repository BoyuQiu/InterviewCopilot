"""Windows WASAPI 双路音频。所有采集数据只保留在有界内存队列。"""
from collections import deque
from difflib import SequenceMatcher
from queue import Empty, Full, Queue
import re
import threading
from time import perf_counter

import numpy as np
import soxr

from . import acoustic
from .asr import END_SILENCE, RATE, Segmenter, Terminology, ready, recognize, recognizer

_pa_lock = threading.Lock()


class SpeechTime(float):
    """起音保持兼容浮点秒数，同时传递估计语音终点，不含解码等待。"""
    def __new__(cls, started, ended):
        stamp = super().__new__(cls, started)
        stamp.ended = ended
        return stamp


def clock():
    """秒级高分辨率时钟，供音频起音与界面切题共用。

    Windows 的 time.monotonic() 基于 GetTickCount64（约 15.6 ms 一档），
    短时间内的两次切题可能得到相同时间戳。perf_counter 使用高分辨率计数器。
    """
    return perf_counter()


def _inputs(pa):
    import pyaudiowpatch as pyaudio

    api = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
    default_output = api["defaultOutputDevice"]
    default_mic = api["defaultInputDevice"]
    default_name = pa.get_device_info_by_index(default_output)["name"] if default_output >= 0 else ""
    items = [dev for dev in pa.get_device_info_generator()
             if dev["hostApi"] == api["index"] and dev["maxInputChannels"] > 0]
    items.sort(key=lambda dev: not (dev["index"] == default_mic or
                                    (dev["isLoopbackDevice"] and dev["name"].startswith(default_name))))
    result = {"mic": {}, "system": {}}
    for dev in items:
        key = "system" if dev["isLoopbackDevice"] else "mic"
        result[key][dev["index"]] = dev["name"].removesuffix(" [Loopback]")
    return result


def devices() -> dict[str, dict[int, str]]:
    """枚举设备，不开启录音。默认设备排在前面。"""
    try:
        import pyaudiowpatch as pyaudio
        with _pa_lock, pyaudio.PyAudio() as pa:
            return _inputs(pa)
    except (ImportError, OSError, ValueError):
        return {"mic": {}, "system": {}}


class EchoFilter:
    """抑制系统外放串入麦克风的近似重复句，优先保留系统问题。"""

    def __init__(self):
        self.recent = deque(maxlen=8)

    def accept(self, source, text, timestamp):
        key = re.sub(r"[\W_]", "", text.lower())
        if not key:
            return False
        for prev, other, when in self.recent:
            if source == "system" and prev == "mic":
                continue
            if abs(timestamp - when) > (1.5 if source == prev else 3.0):
                continue
            # 同一路连续追问可能只差一个型号或数字，不能按相似度吞掉第二题。
            # 两个音源之间仍容许少量识别差异，以抑制扬声器串入麦克风的回声。
            if key == other and source == prev:
                return False
            # 跨源只抑制足够长的近似重复；以免把“可以/好的”等真实短确认当作回声。
            if source != prev and len(key) >= 6 and (
                    key == other or SequenceMatcher(None, key, other).ratio() >= 0.86):
                return False
        self.recent.append((source, key, timestamp))
        return True


class Channel:
    """设备原生速率的有符号 16 位 PCM 转为单声道连续 16 kHz 音频。"""

    @staticmethod
    def block_frames(rate):
        """设备与离线回放使用相同增益窗口。"""
        return rate // 40

    def __init__(self, rate, channels, silence=END_SILENCE):
        self.channels = channels
        self.resampler = soxr.ResampleStream(rate, RATE, 1, quality="MQ")
        self.segmenter = Segmenter(silence)
        self.gap = silence + 0.06
        self.last_frame = 0
        self.last_level = 0
        self.padded = True
        self._dominant = None

    def _mono(self, pcm):
        samples = pcm.astype(np.float32) / 32768
        if self.channels == 1:
            return samples[:, 0]
        mixed = samples.mean(axis=1)
        power = (samples * samples).mean(axis=0)
        peak = int(np.argmax(power))
        # 反相双声道或只有一个有效音轨的多声道。用迟滞保持稳定的声道，
        # 不在两个等强、相位相反的通道之间按帧来回跳变。
        threshold = 0.55 if self._dominant is not None else 0.35
        if (mixed * mixed).mean() < threshold**2 * power[peak]:
            if self._dominant is None or power[self._dominant] < power[peak] * 0.25:
                self._dominant = peak
            return samples[:, self._dominant]
        self._dominant = None
        return mixed

    def process(self, raw, timestamp, *, auto_gain=True):
        self.last_frame = timestamp
        self.padded = False
        samples = np.frombuffer(raw, dtype="<i2").reshape(-1, self.channels)
        samples = self._mono(samples)
        level = min(1.0, float(np.sqrt(np.mean(samples * samples))) * 6)
        # 电平表仍显示输入。仅调节送往重采样器的帧，安静底噪和强信号不放大。
        peak = float(np.max(np.abs(samples), initial=0))
        # 在重采样前处理。回放和设备必须使用相同的分帧与增益，避免改变 VAD 断点。
        if auto_gain and 0.001 < peak < 0.58:
            samples *= min(5.0, 0.58 / peak)
        return level, self.segmenter.feed(self.resampler.resample_chunk(samples))

    def finish_gap(self, now):
        # 播放程序停播时，WASAPI 回环可能直接停止回调，补静音以完成最后一句。
        if not self.padded and now - self.last_frame >= self.gap:
            self.padded = True
            tail = self.resampler.resample_chunk(np.empty(0, dtype=np.float32), last=True)
            self.resampler.clear()
            yield from self.segmenter.finish(tail)


class AudioEngine:
    def __init__(self, on_text, on_level, on_error, hotwords="", domain=""):
        self.on_text = on_text
        self.silence = END_SILENCE
        self.on_timed_text = None
        self._mic_start = None
        self._system_start = None
        self._dual = False
        self._waiting_mic = deque()
        self.cancelled=lambda:False
        self.on_level = on_level
        self.on_error = on_error
        self.terms = Terminology(hotwords, domain)
        self._control = threading.RLock()
        self._threads = []
        self._stop = threading.Event()

    def start(self, mic: int | None, system: int | None):
        """从 UI 工作线程调用。设备成功打开才返回，失败抛出 RuntimeError。"""
        with self._control:
            self.stop()
            selected = {src: idx for src, idx in (("system", system), ("mic", mic)) if idx is not None}
            if not selected or self.cancelled():
                return
            self._stop = threading.Event()
            self._startup = Queue(1)
            self._frames = Queue(150)
            self._mic_start = None
            self._system_start = None
            self._dual = len(selected) == 2
            self._waiting_mic.clear()
            self._tasks = Queue(16)
            self._threads = [
                threading.Thread(target=self._capture, args=(selected,), name="WASAPI", daemon=True),
                threading.Thread(target=self._decode, name="SenseVoice", daemon=True),
            ]
            for thread in self._threads:
                thread.start()
            # 初始化模型和枚举设备都可能耗时。收到撤销后尽快归还控制锁，
            # 由调用方的停机任务在后台等待线程真正退出。
            deadline = clock() + 30
            while True:
                if self.cancelled():
                    self.request_stop()
                    return
                try:
                    error = self._startup.get(timeout=0.05)
                    break
                except Empty:
                    if clock() >= deadline:
                        error = "音频初始化超时，请检查设备和本地语音模型。"
                        break
            if error:
                self.stop()
                raise RuntimeError(error)

    def request_stop(self):
        """只发停止信号，不等待正在加载的识别器或驱动。"""
        self._stop.set()

    def stop(self):
        with self._control:
            self.request_stop()
            for thread in self._threads:
                if thread is not threading.current_thread():
                    thread.join(timeout=5)
                    if thread.is_alive():
                        raise RuntimeError("音频线程仍在退出，请稍后重试。")
            self._threads.clear()
            self._waiting_mic.clear()
            for name in ("_frames", "_tasks"):
                if hasattr(self, name):
                    delattr(self, name)

    def _callback(self, source):
        import pyaudiowpatch as pa

        def receive(data, count, info, flags):
            if self._stop.is_set() or self.cancelled():
                return None, pa.paComplete
            try:
                if data:
                    self._frames.put_nowait((source, data, clock()))
            except Full:
                self._overflow.set()
                return None, pa.paAbort
            return None, pa.paContinue

        return receive

    def _capture(self, selected):
        running = False
        pa = None
        self._overflow = threading.Event()
        try:
            import pyaudiowpatch as audio
            recognizer()
            if not self._stop.is_set() and not self.cancelled():
                acoustic.decoder()  # 采集前预热，避免首问承担可选模型初始化延迟。
            if self._stop.is_set() or self.cancelled():
                self._startup.put("")
                return
            channels, streams = {}, []
            with _pa_lock:
                if self._stop.is_set() or self.cancelled():
                    self._startup.put("")
                    return
                pa = audio.PyAudio()
                available = _inputs(pa)
                for source, index in selected.items():
                    if index not in available[source]:
                        raise RuntimeError("所选音频设备已变更，请刷新后重新选择。")
                    desc = pa.get_device_info_by_index(index)
                    rate, width = int(desc["defaultSampleRate"]), desc["maxInputChannels"]
                    channels[source] = Channel(rate, width, self.silence)
                    if self._stop.is_set() or self.cancelled():
                        self._startup.put("")
                        return
                    streams.append(pa.open(input=True, input_device_index=index, channels=width,
                                           rate=rate, format=audio.paInt16, frames_per_buffer=Channel.block_frames(rate),
                                           stream_callback=self._callback(source), start=False))
                for stream in streams:
                    if self._stop.is_set() or self.cancelled():
                        self._startup.put("")
                        return
                    stream.start_stream()
            self._startup.put("")
            running = True
            next_check = 0
            while not self._stop.is_set() and not self.cancelled():
                try:
                    source, raw, timestamp = self._frames.get(timeout=0.04)
                except Empty:
                    pass
                else:
                    # 采集线程积压时回调仍持续入队。按已消费的采集时间检查
                    # 两路停播，不能拿墙钟把队列里还没处理的语音截断。
                    for other, active in channels.items():
                        if not active.padded and timestamp-active.last_frame >= active.gap:
                            self.on_level(other, 0.0)
                            self._schedule(other, active.finish_gap(timestamp), timestamp,
                                           stopped_at=active.last_frame)
                    channel = channels[source]
                    level, pieces = channel.process(raw, timestamp)
                    if timestamp - channel.last_level > 0.085:
                        self.on_level(source, level)
                        channel.last_level = timestamp
                    self._schedule(source, pieces, timestamp)
                    if self._waiting_mic:
                        self._release_mic(timestamp)
                now = clock()
                if now > next_check:
                    next_check = now + 0.08
                    if self._overflow.is_set():
                        raise RuntimeError("音频处理积压，请关闭其他高负载程序后重试。")
                    if not all(stream.is_active() for stream in streams):
                        raise RuntimeError("音频设备已断开，请重新选择。")
                    if self._frames.empty():
                        for source, channel in channels.items():
                            if not channel.padded and now - channel.last_frame >= channel.gap:
                                self.on_level(source, 0.0)
                                self._schedule(source, channel.finish_gap(now), now,
                                               stopped_at=channel.last_frame)
                if self._waiting_mic and self._frames.empty():
                    self._release_mic(now)
        except Exception as exc:
            self._stop.set()
            message = f"音频采集失败。{exc}"
            if running:
                self.on_error(message)
            else:
                self._startup.put(message)
        finally:
            if pa is not None:
                with _pa_lock:
                    pa.terminate()

    def _put_task(self, task):
        try:
            self._tasks.put_nowait(task)
        except Full:
            raise RuntimeError("语音识别队列已满，请降低系统负载后重试。")

    def _release_mic(self, now, before=None):
        # 回环停播靠定时检查排空，比持续送静音的麦克风最多晚约两个检查周期。
        # 仅双路时短暂等待；较早结束的本人发言仍应先于后面的问题提交。
        while self._waiting_mic:
            task = self._waiting_mic[0]
            if before is not None:
                if task[-1].ended >= before:
                    break
            elif now - task[3] < 0.20:
                break
            self._put_task(self._waiting_mic.popleft())

    def _schedule(self, source, pieces, timestamp, *, stopped_at=None):
        for samples, final in pieces:
            onset = self._mic_start if source == "mic" else self._system_start
            duration = len(samples) / RATE
            # 时间戳取自采集回调。短句没有暂定片段，须扣掉断句等待。
            end = timestamp if stopped_at is None else stopped_at
            if final and stopped_at is None:
                if onset is None:
                    end -= self.silence
                else:
                    end = min(end, onset + duration)
            if onset is None:
                onset = end - duration
            started = SpeechTime(onset, max(end,onset))
            if source == "mic":
                self._mic_start = None if final else onset
            else:
                self._system_start = None if final else onset
            if final and self._dual:
                if source == "mic":
                    self._release_mic(timestamp)
                    self._waiting_mic.append((source, samples, final, timestamp, started))
                    continue
                self._release_mic(timestamp, before=started.ended)
            # 暂定句可以跳帧，已断句的结果不能静默丢失。
            if final or self._tasks.qsize() < 2:
                self._put_task((source, samples, final, timestamp, started))

    def _decode(self):
        echoes = EchoFilter()
        self.terms.recent.clear()
        try:
            while not self._stop.is_set() and not self.cancelled():
                try:
                    source, samples, final, timestamp, started = self._tasks.get(timeout=0.08)
                except Empty:
                    continue
                if not final and clock() - timestamp > 0.5:
                    continue
                if final and (self._tasks.qsize() > 1 or clock() - timestamp > .65):
                    # 积压时去掉复核标记，只送主模型，保留所有已断句的终稿。
                    samples = np.asarray(samples)
                text = self.terms.fix(recognize(samples), final, source=source, timestamp=timestamp)
                if self._stop.is_set() or self.cancelled():
                    break
                if final and not echoes.accept(source, text, getattr(started,"ended",timestamp)):
                    text = ""
                if text or final:
                    ms = (clock() - timestamp) * 1000
                    if self.on_timed_text is not None:
                        self.on_timed_text(source, text, final, ms, started)
                    else:
                        self.on_text(source, text, final, ms)
        except Exception as exc:
            self._stop.set()
            self.on_error(f"语音识别失败。{exc}")
