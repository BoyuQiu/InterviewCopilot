"""独立下载 llama.cpp、Qwen3 和语音模型。已验证的文件不会重复下载。"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
from http.client import HTTPException
from pathlib import Path
import shutil
import sys
import time
from urllib.request import Request

from copilot.https_client import open_asset, download_problem
from zipfile import ZipFile

from copilot.config import ROOT
from copilot.local import DEFAULT_MODEL, SMALL_MODEL
from copilot.llama_runtime import BUILD


RUNTIMES = {
    "vulkan": (31_112_158, "4c2326b435808cb7735df249c524d0ffd97653654bdd6f478c93d69dc18986c3"),
    "cpu": (27_730_936, "84ea40c234c8692b62bbb7d61db882b27820c6f43b32529416836f78645dbde8"),
}
MODELS = {
    DEFAULT_MODEL: (2_497_280_256, "7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5"),
    SMALL_MODEL: (639_446_688, "9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031"),
}
CHUNK = 8 * 1024 ** 2


class DownloadFailure(OSError):
    """不携带原始 URL 的下载失败原因。"""


def valid(path: Path, size: int, checksum: str):
    if not path.is_file() or path.stat().st_size != size:
        return False
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == checksum


def fetch(target, urls, size, checksum, progress_cb=None):
    """HTTP 分片下载，支持重试和跨进程重启后续传。校验通过才原子替换。"""
    if valid(target, size, checksum):
        print(f"{target.name} 已通过 SHA-256 校验。", flush=True)
        return
    cache = ROOT / "tmp" / (target.name + ".parts")
    cache.mkdir(parents=True, exist_ok=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    parts = [cache / str(i) for i in range(0, size, CHUNK)]

    def get_chunk(path):
        start = int(path.name)
        end = min(start + CHUNK, size) - 1
        length = end - start + 1
        if path.exists() and path.stat().st_size == length:
            return length
        for attempt in range(7):
            try:
                url = urls[attempt % len(urls)]
                req = Request(url, headers={"Range": f"bytes={start}-{end}"})
                with open_asset(req, timeout=65) as res:
                    expected = f"bytes {start}-{end}/{size}"
                    if res.status != 206 or res.headers.get("Content-Range", "").lower() != expected:
                        raise OSError("服务器分片范围错误")
                    data = res.read(length + 1)
                    if len(data) != length:
                        raise OSError("分片不完整")
                    path.write_bytes(data)
                return length
            except (OSError, HTTPException) as exc:
                if attempt == 6:
                    raise DownloadFailure(download_problem(exc)) from None
                time.sleep(1 + attempt)

    if progress_cb:
        progress_cb(f"正在下载或校验 {target.name}  0%")
    total, progress = 0, -1
    with ThreadPoolExecutor(5) as pool:
        pending = [pool.submit(get_chunk, p) for p in parts]
        try:
            for job in as_completed(pending):
                total += job.result()
                pct = total * 100 // size
                if pct != progress:
                    if progress_cb:
                        progress_cb(f"{target.name}  {pct}%")
                    else:
                        print(f"{target.name}  {pct}%", flush=True)
                    progress = pct
        finally:
            for job in pending:
                job.cancel()
    tmp = cache / "complete"
    with tmp.open("wb") as dest:
        for p in parts:
            with p.open("rb") as source:
                shutil.copyfileobj(source, dest)
    if not valid(tmp, size, checksum):
        tmp.unlink()
        for p in parts:
            p.unlink()
        raise DownloadFailure("校验失败，已拒绝安装")
    tmp.replace(target)
    for p in parts:
        p.unlink()
    cache.rmdir()
    print(f"{target.name} 已通过 SHA-256 校验。", flush=True)


def runtime(flavor, progress=None):
    name = f"llama-{BUILD}-bin-win-{flavor}-x64.zip"
    url = f"https://github.com/ggml-org/llama.cpp/releases/download/{BUILD}/{name}"
    archive = ROOT / "tmp" / name
    directory = ROOT / "runtime" / f"{BUILD}-{flavor}"
    fetch(archive, [url], *RUNTIMES[flavor], progress_cb=progress)
    directory.mkdir(parents=True, exist_ok=True)
    with ZipFile(archive) as package:
        for item in package.infolist():
            # 固定版本只需要平铺文件，不接受任何子路径。
            if Path(item.filename).name != item.filename or item.is_dir():
                raise OSError("运行库压缩包结构异常")
            path = directory / item.filename
            if path.is_file() and path.read_bytes() == package.read(item):
                continue
            tmp = path.with_suffix(path.suffix + ".part")
            with package.open(item) as src, tmp.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            tmp.replace(path)
    print(f"llama.cpp {BUILD} {flavor} 已就绪。", flush=True)


def install_llm(small=False, *, include_runtime=True, progress=None):
    name = SMALL_MODEL if small else DEFAULT_MODEL
    size, sha = MODELS[name]
    target = ROOT / "models" / name
    if include_runtime:
        print(f"{name} 约 {size/1e9:.2f} GB，另需运行库约 59 MB。"
              f"首次安装建议预留 {2 * size / 1e9 + 0.6:.1f} GB。", flush=True)
    else:
        print(f"{name} 约 {size/1e9:.2f} GB；复用已校验的运行库。", flush=True)
    ROOT.mkdir(parents=True, exist_ok=True)
    if not target.exists() and shutil.disk_usage(ROOT).free < 2*size + 350_000_000:
        raise DownloadFailure("剩余磁盘空间不足")
    if include_runtime:
        runtime("cpu", progress)
        try:
            runtime("vulkan", progress)
        except (OSError, HTTPException):
            # A missing optional GPU backend must not block a CPU-only machine.
            if progress:
                progress("显卡运行库暂时不可用，继续安装 CPU 版本。")
            else:
                print("显卡运行库暂时不可用，继续安装 CPU 版本。", flush=True)
    repo = "Qwen3-0.6B-GGUF" if small else "Qwen3-4B-GGUF"
    urls = [f"https://www.modelscope.cn/models/Qwen/{repo}/resolve/master/{name}",
            f"https://huggingface.co/Qwen/{repo}/resolve/main/{name}"]
    fetch(target, urls, size, sha, progress_cb=progress)
    print(f"本地模型目录为 {target.parent}", flush=True)


OPTIONS = {
    "asr": "语音转写 · SenseVoice 与 Silero VAD（167 MB）",
    "review": "普通话终稿复核 · Paraformer（227 MB，需转写模型）",
    "small": "轻量问答 · Qwen3-0.6B（640 MB）",
    "large": "本地问答 · Qwen3-4B（2.5 GB）",
}


def install_selected(selection, progress):
    """只下载勾选项。单个上游不可达时继续其余任务，界面不显示原始网络错误。"""
    selected = set(selection)
    if not selected or selected.difference(OPTIONS):
        raise ValueError("请先选择要下载的组件")
    from download_asr import main as install_asr
    from download_paraformer import install as install_review
    from copilot.asr import ready
    failed = []
    runtime_ok = False
    for key, title in OPTIONS.items():
        if key not in selected:
            continue
        name = title.split(" · ")[0]
        progress("正在下载或校验 " + title)
        try:
            if key == "asr":
                install_asr(progress=progress)
            elif key == "review":
                if not ready(verify=True):
                    failed.append(name + "（先安装转写）")
                    continue
                install_review()
            else:
                install_llm(key == "small", include_runtime=not runtime_ok, progress=progress)
                runtime_ok = True
        except (OSError, HTTPException, ValueError, RuntimeError) as exc:
            why = str(exc) if isinstance(exc, DownloadFailure) else download_problem(exc)
            failed.append(f"{name}（{why}）")
    if failed:
        raise RuntimeError("未完成 " + "、".join(failed) + "。重新选择失败项即可重试。")


def main(argv=None):
    parser = argparse.ArgumentParser(description="默认安装 Qwen3 4B、0.6B、llama.cpp 及语音模型")
    parser.add_argument("--llm", action="store_true", help="安装文本模型与运行库")
    parser.add_argument("--small", action="store_true", help="文本模型改为轻量版 Qwen3 0.6B")
    parser.add_argument("--asr", action="store_true", help="安装语音模型")
    args = parser.parse_args(argv)
    if args.small and not args.llm and not args.asr:
        args.llm = True
    if args.llm or not args.asr:
        install_llm(args.small)
        if not (args.llm or args.small or args.asr):
            install_llm(True, include_runtime=False)
    if args.asr or not args.llm:
        # 在 PyInstaller 的 GUI 进程中 sys.executable 是主程序自身。
        from download_asr import main as install_asr
        install_asr()


if __name__ == "__main__":
    try:
        main()
    except OSError as error:
        print(f"安装失败。{error}", file=sys.stderr)
        sys.exit(1)
