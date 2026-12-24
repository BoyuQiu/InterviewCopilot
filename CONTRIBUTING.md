# 贡献指南

欢迎提交可复现的缺陷、测试和文档改进。请先阅读[隐私与安全](SECURITY.md)及[许可](LICENSE)。贡献内容需有权按本项目许可提供。

## 开发环境

使用 Windows x64 和 Python 3.12 x64。直接执行 `install.bat` 即可安装并自检。若需要分步验证或构建，可在允许执行本项目脚本的 PowerShell 中运行下列命令。在新解压目录或独立工作树中运行。已有同名应用的电脑建议用单独的 Windows 测试账户。

```powershell
.\setup.ps1
.\scripts\check.ps1
```

`check.ps1` 先执行单元测试，再用 Windows 原生 Qt 和临时数据目录切换页面、核对首次启动的默认设置。测试使用虚构文本和本机回环服务，无需 API 密钥、真实录音或模型。启动自检不代表真实设备及模型推理已验收。

## 代码地图

| 路径 | 职责 |
| --- | --- |
| `main.py`、`copilot/window.py`、`copilot/pages.py` | 入口、窗口生命周期、页面与设置 |
| `copilot/audio.py`、`copilot/asr.py`、`copilot/acoustic.py` | 双路音频、转写和可选终稿复核 |
| `copilot/engine.py`、`copilot/continuity.py`、`copilot/library.py` | 分题、上下文与本机检索 |
| `copilot/generation.py`、`copilot/api_provider.py`、`copilot/local.py` | 生成调度、兼容 API、本地模型 |
| `copilot/workspace_ui.py`、`copilot/ocr.py` | 编程练习、题面核对与本地识别 |
| `copilot/companion.py`、`copilot/phone_audio.py` | 伴读会话与手机收音 |
| `tests/` | 独立回归测试 |

Qt 控件只能在主线程修改。耗时工作放到后台，回传结果时核对会话及取消状态。新增问题识别规则时，同时增加一个应触发样例和一个不应触发的相似样例。新增文件需在 `.gitignore` 逐项列入允许列表，提交前核对 `git diff --cached`。

## 构建 Windows 程序

```powershell
.\build.ps1
$p = Start-Process -FilePath '.\dist\InterviewCopilotPractice\InterviewCopilotPractice.exe' -ArgumentList '--self-test' -Wait -PassThru -WindowStyle Hidden
if ($p.ExitCode -ne 0) { throw '成品启动自检失败' }
```

构建脚本拒绝覆盖同名成品。重复验证请换用新的解压目录。运行时保留整个 `dist\InterviewCopilotPractice` 文件夹。本机构建供本机使用，公开分发二进制前需另行核对[第三方许可](THIRD_PARTY_NOTICES.md)。

## 提交前

1. 使用虚构示例证明改动有效。区分本地单测、替身、合成样本和真实设备结果。
2. 检查变更中没有个人材料、录音、路径、账号、密钥、二维码、模型、缓存或构建产物。
3. 说明用户可见变化、回退方式及尚未验证的环节。调整数据流时同步更新安全说明。
