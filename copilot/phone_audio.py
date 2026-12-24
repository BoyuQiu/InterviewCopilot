"""配对手机只上传单声道 PCM。识别线程串行处理，不写入原始音频。"""
from collections import deque
from hashlib import sha256
import secrets
import threading

from . import audio


class PhoneInput:
    LIMIT = 256

    def __init__(self, role, hotwords, silence, on_text, on_error):
        self.role = role
        self.ticket = secrets.token_urlsafe(16)
        self.on_text = on_text
        self.on_error = on_error
        self.hotwords = hotwords
        self.silence = silence
        self.closed = threading.Event()
        self._condition = threading.Condition()
        self._items = deque()
        self._source = None
        self._next = 0
        self._last = 0
        self._generation = 0
        self._last_accepted = None
        self.active = False
        self.dropped = 0

    @property
    def pending(self):
        with self._condition:
            return len(self._items)

    def push(self, ticket, source, seq, rate, pcm, end):
        if ticket != self.ticket or not 8000 <= rate <= 96000 or not source or len(source) > 48:
            return False
        if len(pcm) % 2 or len(pcm) > rate * 2 or not (pcm or end):
            return False
        signature = (source, seq, rate, sha256(pcm).digest(), bool(end))
        now = audio.clock()
        with self._condition:
            if self.closed.is_set():
                return False
            # 服务端已接收但 202 响应丢失时，同一帧的重发按幂等成功返回，不重复送入识别器。
            if self._last_accepted == signature:
                return True
            if seq == 0 and (self._source is None or self._source[0] != source):
                self._generation += 1
                generation = self._generation
                self._source = (source, rate)
                self._next = 1
                self._last = now
                # 新采集代次开始时明确取消旧流尚未处理的帧；在途旧结果由 generation 丢弃。
                self._items.clear()
            elif self._source is None:
                return False
            elif self._source != (source, rate) or seq != self._next:
                return False
            else:
                generation = self._generation
            if len(self._items) >= self.LIMIT:
                # 永不丢弃 seq=0 初始化帧和 end 终止帧；只牺牲最旧的普通音频分片。
                victim = next(
                    (index for index, item in enumerate(self._items)
                     if item[1] != 0 and not item[4]),
                    None,
                )
                if victim is None:
                    return False
                del self._items[victim]
                self.dropped += 1
            self._items.append((generation, seq, rate, pcm, bool(end), now))
            self._last_accepted = signature
            self._source = None if end else (source, rate)
            self._next = seq + 1
            self._last = now
            self._condition.notify()
            return True

    def close(self):
        with self._condition:
            self.closed.set()
            self.active = False
            self._items.clear()
            self._condition.notify_all()

    def run(self):
        channel = None
        channel_generation = None
        onset = None
        terms = audio.Terminology(self.hotwords)
        try:
            while not self.closed.is_set():
                with self._condition:
                    if not self._items and not self.closed.is_set():
                        self._condition.wait(timeout=.2)
                    if self.closed.is_set():
                        return
                    if not self._items:
                        if channel and audio.clock() - self._last > 5:
                            channel = None
                            channel_generation = None
                            onset = None
                            self.active = False
                        continue
                    generation, seq, rate, pcm, end, now = self._items.popleft()
                if generation != self._generation:
                    continue
                if seq == 0:
                    channel = audio.Channel(rate, 1, self.silence)
                    channel_generation = generation
                    onset = None
                if channel is None or channel_generation != generation:
                    continue
                self.active = True
                pieces = []
                if pcm:
                    _, frames = channel.process(pcm, now)
                    pieces.extend(frames)
                if end:
                    pieces.extend(channel.finish_gap(now + channel.gap + .05))
                    channel = None
                    channel_generation = None
                for samples, final in pieces:
                    if self.closed.is_set() or generation != self._generation:
                        break
                    if not final and self._items:
                        continue
                    if onset is None:
                        onset = now - len(samples) / audio.RATE
                    text = terms.fix(audio.recognize(samples), final)
                    if (not self.closed.is_set() and generation == self._generation
                            and (text or final)):
                        self.on_text(self.role, text, final, (audio.clock() - now) * 1000, onset)
                    if final:
                        onset = None
                if end and generation == self._generation:
                    self.active = False
        except Exception:
            if not self.closed.is_set():
                self.on_error("手机语音识别失败，请检查本地语音模型并重新开启。")
        finally:
            self.close()
