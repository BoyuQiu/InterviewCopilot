# Interview Copilot · 面试练习助手

**在 Windows 上练习中文面试，沿着自己的项目继续追问，或从一张题面截图开始练习编程。**

[快速开始](#快速开始) · [使用指南](docs/GUIDE.md) · [隐私与安全](SECURITY.md) · [开发与测试](CONTRIBUTING.md) · [更新记录](CHANGELOG.md)

Windows 10 / 11 x64  ·  Python 3.12 x64  ·  PySide6  ·  AGPL-3.0-only  ·  Beta

![首次启动的首页，可选择实时面试、编程笔试或模拟面试](docs/home.png)

## 选一个练习入口

| 想做什么 | 从哪里开始 | 用到的材料 |
| --- | --- | --- |
| 和同学练问答，查看刚才的追问 | **实时面试** → 进入实时辅助 | 键盘输入或经授权的本机转写，可检索当前简历和项目资料 |
| 让助手当面试官，练习项目深挖 | **模拟面试** → 开始模拟面试 | 岗位、练习类型和当前资料 |
| 练算法题，核对输入输出和边界 | **编程笔试** → 输入文字或导入图片 | 当前题面和语言要求，独立于简历、知识库及面试对话 |

语音转写、截图 OCR 和资料检索在本机完成。**生成回答默认优先使用配置的 API**，可能发送问题、对话和相关资料片段。要让回答留在本机，请安装本地模型，选择「本地免费」并关闭联网功能。详见[数据流说明](SECURITY.md)。

## 快速开始

从 [GitHub Releases](https://github.com/BoyuQiu/InterviewCopilot/releases) 获取源码，或在仓库首页选择 **Code → Download ZIP**。解压到可写目录，安装 [Python 3.12 x64](https://www.python.org/downloads/windows/)，在含 `main.py` 的目录打开 PowerShell。

```powershell
.\setup.ps1
$python = Join-Path $env:LOCALAPPDATA 'InterviewCopilot\venv\Scripts\python.exe'
& $python -B .\main.py --self-test
if ($LASTEXITCODE -ne 0) { throw '启动自检失败' }
& $python -B .\main.py
```

安装脚本从 PyPI 获取[固定版本依赖](requirements.txt)。安装完成后可双击 `start.bat`。如果这台电脑已有旧版，先备份本机资料并检查原有设置。脚本和应用会复用当前 Windows 账户下的 `%LOCALAPPDATA%\InterviewCopilot`。

### 跑通第一道题

1. 打开「模型管理」，配置自己的兼容 API 并测试连接，或按[本地模型指南](docs/GUIDE.md#本地生成)安装模型。首次练习可以跳过简历导入和语音安装。
2. 打开「编程笔试」，选 Python，输入下面的练习题，点「生成解法」。
3. 核对结果是否保持输入顺序，再试空行、负数和重复数字。请在自己控制的环境中检查代码。软件不会执行生成的程序。

> 给定一行以空格分隔的整数，每个数只保留第一次出现的位置，按原顺序输出。输入 `4 2 4 3 2`，预期输出 `4 2 3`。

![编程笔试工作区，左侧是示例输入，右侧用于查看参考解法](docs/coding.png)

## 用自己的项目练追问

在「简历管理」选择本次使用的版本，向「个人知识库」导入你有权使用的资料。逐条核对事实后再确认。可以从“为什么选择这个方案”开始，接着问“如果输入量翻倍，最先遇到的瓶颈是什么”。换到新项目时，先明确项目名称。

语音模型可能误听同音词，也可能把连续问题合在一起。提交前先核对题目。模型给出的设计思路和假设需要本人核实，不能作为已实现的项目结果。

## 使用与分发

- 仅用于自主练习和已获授权的场景。采集声音、截取屏幕、分享材料或启用手机伴读前，确认相关人员同意并遵守场合规则。
- 此版本按源码分发，含 Windows 启动和[本地构建脚本](CONTRIBUTING.md#构建-windows-程序)。不附带用户资料、API 密钥、第三方运行库或模型权重。
- 自有代码按 [GNU AGPL v3.0](LICENSE) 授权，仅限第 3 版。安装或再分发前请阅读[第三方组件与模型说明](THIRD_PARTY_NOTICES.md)。
