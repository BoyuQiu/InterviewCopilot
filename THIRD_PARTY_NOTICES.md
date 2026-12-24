# 第三方组件与模型

本项目的自有代码采用 [GNU AGPL v3.0，仅第 3 版](LICENSE)。各第三方组件、权重、字体和样本由各自权利人授权。本文列出主要来源与分发注意事项，实际使用请核对对应版本的原始条款。

- HTTPS 使用系统信任库和 [Certifi 2026.11.20](https://pypi.org/project/certifi/2026.11.20/#files) 随附的 Mozilla 公共根证书集合。Certifi 依据 MPL 2.0 分发，原始许可见 Windows 包内 `notices/licenses/certifi/LICENSE`。不向系统安装证书。

## Windows 免安装包

免安装包附带 Python、Qt、文档解析、语音与图像处理运行库，以及图片文字识别用的三份 RapidOCR 权重。用户可单独选择安装语音模型与问答模型。随包的 `notices/QT-NOTICES.md`、`notices/licenses/NOTICE.md` 和 `notices/PDF.md` 列有分发版本、版权、原始许可证、对应源码与替换说明。

在[同版发布页](https://github.com/BoyuQiu/InterviewCopilot/releases/tag/v0.1.0-beta.10)获取应用源码及构建脚本。`Qt-6.12.1-corresponding-source.zip` 对应 Qt、PySide6 和 Shiboken6，`Native-LGPL-Sources.zip` 对应 GEOS、Shapely 和 SoXR。你可在许可允许范围内修改、重建和调试这些组件。

PDF 提取使用 [PyMuPDF 2.3 源码](https://files.pythonhosted.org/packages/55/d5/4e1626771ae35ac35e5b26672fbd1e599b7aac6d57697136bc0336bbd61d/pymupdf-2.3.tar.gz) 及 [MuPDF 1.28.7 源码](https://github.com/ArtifexSoftware/mupdf-downloads/releases/download/1.28.7/mupdf-1.28.7-source.tar.gz)，适用 GNU AGPL 第 3 版。应用未使用表格及布局检测，其可选布局权重未打入免安装包。

## 下载边界

- 公开源码包提供应用代码和安装、下载、构建脚本，不含第三方运行库、模型权重或用户资料。
- 安装脚本根据 [requirements.txt](requirements.txt) 装入 Python 包。部分包自带字体、原生库、OCR 或文档分析模型。语音识别和问答模型另行下载。
- WAV 导入使用 Python 的 `wave` 模块、本机音频处理库和已有的语音转写模型，无需另装媒体解码器。导入前请确认你有权处理录音及其转写，若使用远程生成，还需确认有权向服务商发送相关文字。
- 同一 Windows 账户可能沿用旧版已有的环境、设置、资料和模型。升级前请单独备份本机资料，重新检查 API、自动回答和采集设置。不要将整个应用数据目录加入仓库。
- 第三方 API 的计费、数据处理和使用限制取决于服务提供者。开源许可不附带服务账户、密钥或额度。

## 主要依赖

| 用途 | 来源与许可说明 |
| --- | --- |
| PDF 读取 | [PyMuPDF 与 MuPDF](https://pymupdf.readthedocs.io/en/latest/about.html) 采用 AGPL 与商业双许可。本开源版本按 AGPLv3 使用，其他授权可向 [Artifex](https://artifex.com/licensing/) 咨询。 |
| Windows 界面 | [Qt for Python](https://doc.qt.io/qtforpython-6/) 提供 PySide6 与 Shiboken6。开源条款包括 LGPLv3、GPLv3，模块许可可能不同。按 LGPL 分发时请核对 [Qt 官方要求](https://www.qt.io/licensing/open-source-lgpl-obligations)，包括提供相关许可、对应源码和更换或重新链接库的条件。 |
| 界面图标 | [QtAwesome](https://github.com/spyder-ide/qtawesome) 与其中使用的 [Phosphor](https://github.com/phosphor-icons/web) 图标采用 MIT 许可。构建工具若收集整个字体目录，还需核对其他字体的授权和署名要求。 |
| 截图识别 | [RapidOCR](https://github.com/RapidAI/RapidOCR) 与 [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) 代码采用 Apache-2.0，[ONNX Runtime](https://github.com/microsoft/onnxruntime) 采用 MIT。安装的 [OCR 包](https://pypi.org/project/rapidocr-onnxruntime/1.4.4/) 带检测、方向分类和识别模型。再分发时需检查这些文件及 [OpenCV](https://github.com/opencv/opencv-python) 所附第三方库。 |
| 音频采集与转换 | [PyAudioWPatch](https://github.com/s0d3s/PyAudioWPatch) 涉及 PyAudio 与 PortAudio。[python-soxr](https://github.com/dofuuz/python-soxr) 按 LGPL-2.1-or-later 提供，分发时还要核对 libsoxr 等随附组件的许可。 |
| 本地构建 | [PyInstaller](https://pyinstaller.org/en/stable/license.html) 对生成程序有分发例外。该例外不免除打包进程序的其他依赖所附义务。 |

## 可选本地模型与推理程序

| 组件 | 上游与条款 |
| --- | --- |
| 文本生成 | Qwen 团队的 [Qwen3-4B-GGUF](https://huggingface.co/Qwen/Qwen3-4B-GGUF) 与 [Qwen3-0.6B-GGUF](https://huggingface.co/Qwen/Qwen3-0.6B-GGUF) 模型卡标注 Apache-2.0。运行程序来自 [llama.cpp](https://github.com/ggml-org/llama.cpp) 的 Windows 发布包，项目采用 MIT 许可。 |
| 语音转写 | 阿里巴巴集团 FunAudioLLM 团队的 [SenseVoiceSmall](https://huggingface.co/FunAudioLLM/SenseVoiceSmall) 权重适用 [FunASR 模型协议](https://github.com/modelscope/FunASR/blob/main/MODEL_LICENSE)。请保留模型名称、来源和作者信息，注意协议中的参考、学习用途及风险条款。语音推理框架 [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) 的 Apache-2.0 许可不能替代模型协议。 |
| 语音活动检测 | [Silero VAD](https://github.com/snakers4/silero-vad) 项目标注 MIT。下载脚本从 [sherpa-onnx 模型发布页](https://github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models) 获取检测模型和转写资源，后者包含自检用的语音样本。 |
| 普通话终稿复核 | 可选的 [Paraformer 中文模型](https://modelscope.cn/models/iic/speech_paraformer-large_asr_nat-zh-cn-16k-common-vocab8358-tensorflow1) 使用 [csukuangfj 转换的 ONNX 版本](https://huggingface.co/csukuangfj/sherpa-onnx-paraformer-zh-2024-03-09)。使用或转发前请核对上游权重及转换版本的授权。 |

## 再分发检查

1. 发布修改后的代码时保留版权、许可与变更说明，按 [AGPLv3](LICENSE) 提供相应源码。若通过网络向用户提供修改版的交互服务，注意第 13 条关于向这些用户提供相应源码的要求。
2. 本机构建后如需分发可执行程序，逐项核对实际包含的 Python 运行时、DLL、字体、模型、样本和模板，随包提供适用的许可证、版权声明、NOTICE 与所需源码或获取方式。仅链接本页不足以履行这些义务。
3. 未确认权利的文件请从发布物中移除。再次构建时以最终归档内容为准，不能只检查顶层 Python 依赖。
