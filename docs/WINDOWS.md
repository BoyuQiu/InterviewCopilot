# Interview Copilot · Windows 免安装版

Windows 10 / 11 x64  |  v0.1.0-beta.3

## 开始使用

1. 完整解压 ZIP 到普通文件夹，例如 D:\Apps。不要从压缩包预览窗口运行。
2. 双击 InterviewCopilotPractice.exe。请保留同级的 _internal 目录。无需安装 Python、pip、Qt 或其他 Python 依赖。
3. 首次启动可先进入首页。文字题和截图 OCR 不需要语音模型。生成回答前，在「模型管理」里选择以下任一方式。

- 使用 API。填写支持 Chat Completions 的 HTTPS 地址、服务商提供的模型名和自己的密钥。点「测试连接」，成功后保存。API 优先模式会向所选服务发送题目及回答需要的相关材料，可能产生费用。
- 使用本地模型。点「下载模型」，勾选轻量问答（约 640 MB）或本地问答（约 2.5 GB）。程序会一并下载所需推理运行库。安装完成后把「思考回复」切换到「本地免费」。若希望在 API 不可用时回退，可继续保留 API 优先模式。

## 语音和资料

- 需要语音时，在「下载模型」单独勾选「语音转写」。可再选「普通话终稿复核」。安装或更新后重启应用。只在已获授权的练习场景开启音源。
- 文档导入、截图文字识别和资料检索在本机进行。截图中紧邻的数字、符号和缩进需要核对。AI 的回答和代码未经人工验证，请自行复核。
- 免安装版仍将设置、模型、练习记录保存在当前用户的 %LOCALAPPDATA%\InterviewCopilot。旧版资料与设置会复用。请勿把该目录分享给他人。将程序文件夹移走不会自动清除这些数据。
- 此包不含服务账号、语音权重和本地问答权重。内置截图 OCR 所需的资源。联网下载模型前，请阅读 THIRD_PARTY_NOTICES.md 的来源及许可说明。

## 常见问题

若出现缺少 DLL 或模块的提示，请检查是否已完整解压，核对 ZIP 校验值，再检查安全软件提示。当前 Windows 构建未做代码签名，系统可能提示未知发布者。请仅从官方仓库获取，不要关闭系统安全防护。

## 源码与许可

本项目采用 GNU AGPL 第 3 版。随包附 LICENSE 及第三方许可。应用对应源代码、编译脚本和模型使用说明可从本次发布页获取。
https://github.com/BoyuQiu/InterviewCopilot/releases/tag/v0.1.0-beta.3

本版本动态使用 Qt 6.12.1、PySide6 和 Shiboken6（LGPLv3），可替换和调试。对应源码见同版 Qt-6.12.1-corresponding-source.zip，详见 notices/QT-NOTICES.md。
GEOS、Shapely 及 SoXR 对应源码见同版 Native-LGPL-Sources.zip。其他组件的许可和源码见 notices 及 THIRD_PARTY_NOTICES.md。
