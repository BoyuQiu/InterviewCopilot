"""手动安装普通话终稿复核模型。无需凭据，程序运行期间不会自行下载。

来源 https://huggingface.co/csukuangfj/sherpa-onnx-paraformer-zh-2024-03-09
上游 https://modelscope.cn/models/iic/speech_paraformer-large_asr_nat-zh-cn-16k-common-vocab8358-tensorflow1
版本 v1.1.9，Apache License 2.0。仅取 ONNX 权重和词表，不运行外部脚本。
"""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from copilot.https_client import open_asset

from copilot.acoustic import DIRECTORY, FILES, verified

BASE = ("https://huggingface.co/csukuangfj/sherpa-onnx-paraformer-zh-2024-03-09/"
        "resolve/906992d326ebf0c5171cde675aa0902be9e5bc6c/")


def install(source=None):
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=DIRECTORY) as tmp:
        pending = []
        for name, (size, digest) in FILES.items():
            dest = DIRECTORY / name
            if verified(dest, size, digest):
                continue
            print(f"正在安装 {name}，共 {size:,} 字节。", flush=True)
            stage = Path(tmp) / name
            src = (source / name).open("rb") if source else open_asset(BASE + name, timeout=90)
            with src, stage.open("xb") as dst:
                while block := src.read(1024 * 1024):
                    if dst.tell() + len(block) > size:
                        raise OSError("文件大小超过预期")
                    dst.write(block)
            if not verified(stage, size, digest):
                raise OSError(f"{name} 的大小或 SHA-256 校验失败。")
            pending.append((stage, dest))
        for stage, dest in pending:
            stage.replace(dest)
    print("普通话 Paraformer 校验通过，重启面试助手后生效。设置 INTERVIEW_ASR_SECOND_PASS=0 可停用。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-dir", type=Path, help="从离线目录导入，仍须通过固定哈希校验。")
    install(parser.parse_args().from_dir)
