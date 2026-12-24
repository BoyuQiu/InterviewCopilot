"""Windows 本机语音播报。使用系统自带 SAPI 合成到内存 WAV，经默认输出设备播放。"""
import base64
from functools import lru_cache
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid
import threading
import io
import wave
_play_lock=threading.RLock()
_play_epoch=0
_play_path=None

from .config import ROOT

IS_WINDOWS = sys.platform == "win32"
POWERSHELL = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
_playing = b""


def available():
    return IS_WINDOWS and POWERSHELL.is_file()


def _powershell(script, timeout=25):
    if not available():
        raise RuntimeError("语音播报仅支持 Windows 本机 SAPI。")
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    completed = subprocess.run(
        [str(POWERSHELL), "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
        capture_output=True, timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return completed


def _header():
    return ("$ErrorActionPreference='Stop'\n"
            "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8\n")


@lru_cache(maxsize=1)
def voices():
    """返回系统 SAPI 语音的 (名称, 标识)。第一次调用会短暂启动 PowerShell。"""
    if not available():
        return ()
    script = _header() + (
        "$v=New-Object -ComObject SAPI.SpVoice\n"
        "$vs=$v.GetVoices()\n"
        "for($i=0;$i -lt $vs.Count;$i++){ $x=$vs.Item($i); "
        "Write-Output (\"$i`t\"+$x.GetDescription()+\"`t\"+$x.Id) }\n"
    )
    try:
        done = _powershell(script, 15)
    except (OSError, subprocess.SubprocessError):
        return ()
    if done.returncode != 0:
        return ()
    result = []
    for line in done.stdout.decode("utf-8-sig", "replace").splitlines():
        parts = line.strip().split("\t")
        if len(parts) >= 2 and parts[0].isdigit() and parts[1]:
            result.append((parts[1], parts[2] if len(parts) > 2 else parts[0]))
    return tuple(result)


def refresh_voices():
    voices.cache_clear()
    return voices()


def _b64(text):
    return base64.b64encode(str(text).encode("utf-8")).decode("ascii")


def speech_text(text, keyword_line=False, limit=1600):
    """生成适合朗读的纯文本：去掉关键词首行、Markdown 标记与代码围栏，限制长度。"""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.splitlines()
    if keyword_line:
        first = next((line.strip() for line in lines if line.strip()), "")
        if first and len(first) < 80 and any(sep in first for sep in ("·", "、", "|")):
            removed = False
            kept = []
            for line in lines:
                if not removed and line.strip() == first:
                    removed = True
                    continue
                kept.append(line)
            lines = kept
    cleaned = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            continue
        if stripped in ("—— 补充 ——", "— 补充 —"):
            continue
        stripped = re.sub(r"^#{1,6}\s*", "", stripped)
        stripped = re.sub(r"^\s*(?:[-*•]|\d+[.)、])\s+", "", stripped)
        stripped = stripped.replace("**", "").replace("__", "").replace("`", "")
        stripped = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", stripped)
        stripped = re.sub(r"[ \t]{2,}", " ", stripped).strip()
        if stripped and stripped not in ("---", "***", "___"):
            cleaned.append(stripped)
    result = "\n".join(cleaned)
    result = re.sub(r"\n{2,}", "\n", result).strip()
    if len(result) > limit:
        head = result[:limit]
        cut = max(head.rfind(mark) for mark in "。！？.!?\n；;")
        if cut >= limit // 2:
            head = head[:cut + 1]
        result = head.rstrip("，,、：:；; ") + "。"
    return result


def synthesize(text, voice=-1, rate=0, volume=100, directory=None, limit=1600):
    """在本机合成 WAV 字节，不播放、不把文本写入持久文件。"""
    text = speech_text(text, limit=limit)
    if not text:
        return b""
    folder = Path(directory) if directory else (ROOT / "tmp" / "tts")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / ("tts-" + uuid.uuid4().hex + ".wav")
    try:
        volume = max(0, min(100, int(volume)))
        rate = max(-10, min(10, int(rate)))
        voice = int(voice)
    except (TypeError, ValueError):
        voice, rate, volume = -1, 0, 100
    script = _header() + (
        "$text=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('" + _b64(text) + "'))\n"
        "$path=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('" + _b64(path) + "'))\n"
        "$v=New-Object -ComObject SAPI.SpVoice\n"
        "$vs=$v.GetVoices()\n"
        f"$wanted={voice}\n"
        "$candidates=@()\n"
        "if($wanted -ge 0 -and $wanted -lt $vs.Count){ $candidates+=$wanted }\n"
        "for($i=0;$i -lt $vs.Count;$i++){ if($candidates -notcontains $i){ $candidates+=$i } }\n"
        f"$v.Rate={rate}\n$v.Volume={volume}\n"
        "$format=New-Object -ComObject SAPI.SpAudioFormat\n$format.Type=22\n"
        "$done=$false\n$last=''\n"
        "foreach($i in $candidates){\n"
        "  $stream=$null\n"
        "  try {\n"
        "    $v.Voice=$vs.Item($i)\n"
        "    $stream=New-Object -ComObject SAPI.SpFileStream\n"
        "    $stream.Format=$format\n"
        "    $stream.Open($path,3,$false)\n"
        "    $v.AudioOutputStream=$stream\n"
        "    [void]$v.Speak($text)\n"
        "    $stream.Close(); $done=$true; break\n"
        "  } catch { $last=$_.Exception.Message; if($stream){ try{$stream.Close()}catch{} } }\n"
        "}\n"
        "if(-not $done){ [Console]::Error.WriteLine($last); exit 1 }\n"
    )
    try:
        done = _powershell(script, 40)
        data = path.read_bytes() if path.is_file() else b""
        if done.returncode != 0 or len(data) < 100 or not data.startswith(b"RIFF"):
            raise RuntimeError("语音合成失败，请检查 Windows 语音组件与默认输出设备。")
        return data
    finally:
        try:
            path.unlink()
        except OSError:
            pass


def play(data):
    """异步播放临时 WAV，结束或停止时删除，仅短暂保留合成音频。"""
    global _playing, _play_epoch, _play_path
    if not IS_WINDOWS:
        raise RuntimeError("语音播报仅支持 Windows 本机。")
    if not data or not data.startswith(b"RIFF"):
        raise ValueError("语音数据无效")
    import winsound
    with wave.open(io.BytesIO(data)) as wav:
        duration=wav.getnframes()/wav.getframerate()
    with _play_lock:
        stop()
        path=ROOT/"tmp"/"tts"/("tts-"+uuid.uuid4().hex+".wav")
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(data)
        _play_path=path
        try:
            winsound.PlaySound(str(path),winsound.SND_FILENAME|winsound.SND_ASYNC|winsound.SND_NODEFAULT)
        except Exception:
            stop()
            raise
        epoch=_play_epoch
    def finish():
        with _play_lock:
            if epoch==_play_epoch:
                stop()
    timer=threading.Timer(duration+.3,finish)
    timer.daemon=True
    timer.start()


def stop():
    global _playing, _play_epoch, _play_path
    if not IS_WINDOWS:
        return
    with _play_lock:
        _play_epoch+=1
        try:
            import winsound
            winsound.PlaySound(None, 0)
        except RuntimeError:
            pass
        if _play_path:
            try:
                _play_path.unlink(missing_ok=True)
            except OSError:
                pass
            _play_path=None
        _playing = b""


def purge_temp(directory=None):
    """清理异常退出可能遗留的合成临时文件；正常路径在合成后立即删除。"""
    folder = Path(directory) if directory else (ROOT / "tmp" / "tts")
    try:
        for path in folder.glob("tts-*.wav"):
            try:
                path.unlink()
            except OSError:
                pass
    except OSError:
        pass
