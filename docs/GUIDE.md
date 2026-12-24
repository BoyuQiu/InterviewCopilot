# 使用指南

[返回首页](../README.md) · [隐私与安全](../SECURITY.md) · [开发与测试](../CONTRIBUTING.md)

## Windows 免安装版

[下载 Windows x64 免安装包](https://github.com/BoyuQiu/InterviewCopilot/releases/download/v0.1.0-beta.3/InterviewCopilot-0.1.0-beta.3-windows-x64.zip)，完整解压后双击 `InterviewCopilotPractice.exe`。只需下载文件名以 `windows-x64.zip` 结尾的包。对应源码、许可附件和校验值可在[发布页](https://github.com/BoyuQiu/InterviewCopilot/releases/tag/v0.1.0-beta.3)查看。无需运行下文的源码安装命令。

打开「模型管理 → 下载模型」可分别选择语音转写、普通话复核、轻量问答及 4B 问答。只用 API 时无需下载问答模型。文件在后台下载和校验，请等待页面提示完成。语音复核依赖基础转写。问答模型共用 CPU 和可选的 Vulkan 推理运行库。下载失败时可重新勾选，完整文件会先校验。

本机记录保存在当前 Windows 用户目录。升级时先关闭程序，再解压到新文件夹，避免覆盖旧目录留下混合版本。更多说明见[免安装版指南](WINDOWS.md)。

## 源码版安装与校验

下载带版本号的源码 ZIP 和同名 `.sha256` 文件。在下载目录运行 `Get-FileHash .\InterviewCopilot-0.1.0-beta.3-source.zip -Algorithm SHA256`，核对结果与校验文件中的第一项一致，再完整解压。GitHub 自带的 Source code 归档和仓库首页的 ZIP 会重新打包，哈希值不同。

推荐在装有 Python 3.12 x64 的 Windows 电脑上双击 `install.bat`。如需保留控制台输出，在解压目录的终端运行以下命令。

```powershell
.\install.bat
if ($LASTEXITCODE -ne 0) { throw '安装或自检失败，请查看上方输出' }
.\start.bat
```

安装仅配置应用及依赖。已有模型和资料可能被复用。若设备禁止执行下载的程序，请按组织管理要求操作。

## 先选回答方式

「模型管理」里配置服务和模型，在「思考回复」中核对回答模式。安装脚本只负责 Python 依赖，生成回答还需要可用的 API 或本地模型。本页所有 Python 命令仅供源码版在解压目录中运行。免安装版请直接使用界面。

```powershell
$python = Join-Path $env:LOCALAPPDATA 'InterviewCopilot\venv\Scripts\python.exe'
```

### 兼容 API

1. 确认服务商支持 OpenAI 兼容的 Chat Completions 接口。填写 HTTPS 基础地址、服务商实际开放的模型名和自己的密钥。仅本机回环地址允许 HTTP。
2. 如服务商文档指定 `https://example.org/v1/chat/completions`，基础地址可填 `https://example.org/v1`。此处仅演示路径，切勿向示例域名发送密钥。
3. 点「测试连接」后保存。连接测试会访问你填写的地址。远端处理可能产生费用，额度和数据保存期限由服务商决定。
4. 默认「API 优先 · 双本地备用」会优先调用所配置的服务，失败时按 Qwen3-4B、Qwen3-0.6B 顺序尝试已安装的备用模型。要使用备用模型需先下载。自动回答和语音题自动外发需要单独开启。

界面保存的密钥优先于 `INTERVIEW_API_KEY` 环境变量。更换服务前请同时核对地址与密钥来源。不要将密钥写入代码、截图、脚本或 Issue。

### 本地生成

先阅读[模型及运行程序条款](../THIRD_PARTY_NOTICES.md)，按需要下载。下载需要联网，模型和运行库会保存在本机用户目录。

```powershell
# 常用的 4B 版本
& $python .\download_models.py --llm

# 可选的较小版本
& $python .\download_models.py --llm --small
```

重启后在「模型管理」核实已安装模型，在「思考回复」选择「本地免费」。用不含个人信息的简单题验证运行状态。如果要求离线，避免调用网络查询、远程服务、下载功能或局域网伴读。

## 语音与追问

```powershell
# SenseVoiceSmall 和语音活动检测
& $python .\download_models.py --asr

# 可选的普通话终稿复核
& $python .\download_paraformer.py
```

- **同学在提问**时选「实时面试」。确认谁使用麦克风、谁通过系统播放设备发声。不要把同一音源同时当成两个人。授权后再启动采集，结束时停止。
- **需要助手提问**时选「模拟面试」。先选择面试类型和岗位，再开始练习。
- **先练按需回答**。选择识别出的题目，点「生成简答」。尤其留意数字、单位、缩写、否定词和相邻两题的边界。确认稳定后再考虑自动回答。
- **练习追问**时，先口述或输入自己的具体回答，再问“为什么没选另一个方案”。若题目本身有歧义，重新补齐对象。不要把上一条模型建议当成本人的项目事实。

复核模型会增加处理开销，不保证每次修正都正确。排查延迟时，可在当前 PowerShell 中设置 `$env:INTERVIEW_ASR_SECOND_PASS = '0'` 后从该窗口启动，再与默认设置对比。

## 从图片练编程

进入「编程笔试」，选择粘贴截图、框选截图或导入图片。使用你获准处理的练习题。用「对照原图」核对缩进、负号、下标、比较符、空行和样例。选择语言再点「生成解法」。开始下一道独立的题前点「新题」。

切换面试与编程工作区会结束上一场的采集并中止未完成的生成。两个工作区的记录分别保存。编程题使用远程生成时会提交核对后的题面文字及语言要求。

## 手机伴读

默认不开启。只在可信网络使用，避免将服务暴露到互联网。需要远程控制或手机收音时，在 `%LOCALAPPDATA%\InterviewCopilot\companion-tls\` 准备匹配的 `cert.pem` 和 `key.pem`，确保证书适用于访问的主机且设备信任该证书，再开启 HTTPS 伴读并核对会话权限。不要忽略浏览器证书告警。

明文局域网连接需要单独确认且只读，内容仍可被同一网络中的第三方看到。不要共享配对地址、二维码和私钥。练习结束后关闭服务。更多限制见[安全说明](../SECURITY.md)。

## 常见问题

| 现象 | 建议操作 |
| --- | --- |
| 找不到 Python 或版本不匹配 | 执行 `py -0p`，确认已安装 64 位 CPython 3.12。在源码目录重新运行 `.\install.bat`。 |
| PowerShell 不允许运行脚本 | 使用 `install.bat` 安装并自检。该入口只调用 Python，无需运行 PowerShell 脚本。 |
| 可以打开界面却没有回答 | 先测试 API 地址、密钥与模型名，或检查是否已下载本地模型。启动自检只覆盖界面和安全默认值。 |
| 没有识别出同伴的问题 | 核对实时面试模式、设备角色、授权和语音模型，检查转写是否完整。先用键盘输入确认生成通路。 |
| 资料没被引用 | 核对当前简历、确认状态、资料解析文本和问题中的项目名称。扫描版文件可能缺少可提取的文字。 |
| 修改源码后界面不变 | `start.bat` 优先打开当前目录中的成品。调试时用 `& $python -B .\main.py` 直接启动。 |

如需反馈，请用虚构的最小示例复现，参见[贡献指南](../CONTRIBUTING.md)。
