"""独立下载中文语音模型，支持断点续传、校验与离线复用。"""
import hashlib
import shutil
import tarfile
import time
from pathlib import Path
from urllib.request import Request

from copilot.https_client import open_asset

from copilot.asr import DIRECTORY, FILES, ready

URL = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
ARCHIVE = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09.tar.bz2"
DOWNLOADS = {
    ARCHIVE: (165783878, "7305f7905bfcf77fa0b39388a313f3da35c68d971661a65475b56fb2162c8e63"),
    "silero_vad.onnx": (643854, "9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6"),
}


def verified(path: Path, length: int, sha: str) -> bool:
    if not path.is_file() or path.stat().st_size != length:
        return False
    with path.open("rb") as fp:
        return hashlib.file_digest(fp, "sha256").hexdigest() == sha


def fetch(name: str, progress=None) -> Path:
    length, sha = DOWNLOADS[name]
    target = DIRECTORY / name
    if verified(target, length, sha):
        return target
    part = DIRECTORY / (name + ".part")
    for attempt in range(4):
        try:
            offset = part.stat().st_size if part.exists() else 0
            if offset >= length:
                offset = 0
            req = Request(URL + name, headers={"Range": f"bytes={offset}-"} if offset else {})
            with open_asset(req, timeout=60) as response:
                if response.status == 206:
                    if not response.headers.get("Content-Range", "").startswith(f"bytes {offset}-"):
                        raise OSError("服务器返回的起始偏移不符")
                else:
                    offset = 0
                with part.open("ab" if offset else "wb") as fp:
                    displayed = -1
                    while chunk := response.read(256 * 1024):
                        if fp.tell() + len(chunk) > length:
                            raise OSError("下载大小超过预期")
                        fp.write(chunk)
                        pct = fp.tell() * 100 // length
                        if pct != displayed:
                            if progress:
                                progress(f"语音转写 · {name}  {pct}%")
                            else:
                                print(f"{name}  {pct}%", flush=True)
                            displayed = pct
            if not verified(part, length, sha):
                raise OSError("语音模型大小或 SHA-256 校验失败")
            part.replace(target)
            return target
        except OSError:
            if attempt == 3:
                raise
            print("下载中断，正在重试…", flush=True)
            time.sleep(2 ** attempt)


def main(progress=None):
    if ready(verify=True) and (DIRECTORY / "zh.wav").is_file():
        print("SenseVoice 与 Silero VAD 已安装并通过校验。")
        return
    DIRECTORY.mkdir(exist_ok=True, parents=True)
    print("下载 SenseVoice int8 与 Silero VAD 约 167 MB，解压后约 239 MB，建议预留 1 GB。", flush=True)
    if shutil.disk_usage(DIRECTORY).free < 440_000_000:
        raise OSError("空间不足，请至少预留 440 MB。")
    fetch("silero_vad.onnx", progress)
    archive = fetch(ARCHIVE, progress)
    if progress:
        progress("正在解压并校验语音转写模型…")
    print("正在提取模型与公开测试语音…", flush=True)
    wanted = {"model.int8.onnx", "tokens.txt", "zh.wav", "en.wav"}
    with tarfile.open(archive, "r|bz2") as tf:
        for member in tf:
            name = Path(member.name).name
            if name not in wanted or not member.isfile():
                continue
            if member.size != FILES.get(name, (member.size,))[0] or member.size > 250_000_000:
                raise OSError(f"{name} 大小异常")
            tmp = DIRECTORY / (name + ".part")
            with tf.extractfile(member) as src, tmp.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            tmp.replace(DIRECTORY / name)
            wanted.remove(name)
    if wanted or not ready(verify=True):
        raise OSError("语音模型不完整，请重试。")
    archive.unlink()
    print(f"中文语音模型已就绪。目录为 {DIRECTORY}")


if __name__ == "__main__":
    main()
