# WorkBuddy GPT Bridge

Windows x64 本地兼容服务，使用你自己的 OpenAI API 账户。支持 WorkBuddy 自定义模型。非官方项目。

[下载最新便携版](https://github.com/2001016/workbuddy-gpt-bridge/releases/latest) · [下载 v1.0.0 Windows x64 ZIP](https://github.com/2001016/workbuddy-gpt-bridge/releases/download/v1.0.0/WorkBuddy-GPT-Portable-1.0-Windows-x64.zip)

## 在新电脑上让 AI 安装

把下面这段话发给可以操作本机文件的 AI。密钥只在本机 WorkBuddy 窗口中填写。

> 请从 https://github.com/2001016/workbuddy-gpt-bridge/releases/latest 下载 Assets 中的 Windows x64 便携 ZIP，核对该版本的 SHA-256，验证失败就停止。完整解压到当前用户的独立目录，先运行 WorkBuddyGPT.exe --self-test。检查 WorkBuddy 已配置下方的 OpenAI 直连模型，不要输出、复制或上传任何密钥。缺少密钥时请让我在本机 WorkBuddy 输入。等我保存工作后退出 WorkBuddy，运行 WorkBuddyGPT.exe，确认添加四款本地模型。保持服务窗口运行，检查健康页，重新打开 WorkBuddy，新建任务选择目标模型并用模拟数据测试。不要设置开机启动，不要覆盖已有同名模型。

## 手动安装

1. 在 Windows x64 上安装并登录支持自定义模型的 WorkBuddy。本项目在 WorkBuddy 5.13.2 上验证。目标 OpenAI 项目需要相应模型权限和可用 API 额度。
2. 在设置 → 模型中添加或确认自定义模型 `gpt-4.1-mini`，地址必须是 `https://api.openai.com/v1/chat/completions`。只在这个直连配置中填写自己的 [OpenAI API Key](https://platform.openai.com/api-keys)，开启工具调用和图片输入，保存。不要在聊天中发送密钥。
3. 完全退出 WorkBuddy。解压便携包。个人编译的 EXE 无商业签名，请核对校验值。无需额外安装 Python。
4. 双击 `WorkBuddyGPT.exe`，阅读提示后输入 Y 回车。它在当前用户的 `.workbuddy/models.json` 中追加缺少的四个模型，遇到同名冲突会停止。
5. 最小化服务窗口，再打开 WorkBuddy。新建任务，从右下角选择模型。尝试让它在空白测试目录写入 174 × 29 的计算结果，应得到 5046。

每次重启后手动双击 EXE。关闭窗口即停止。无开机启动项。移除时关闭服务，并在 WorkBuddy 中删除四款本地模型，保留原直连配置。

## 为什么 API 地址和密钥栏看起来不同

| WorkBuddy 模型 | 客户端请求地址 | 服务实际请求的 OpenAI 接口 |
| --- | --- | --- |
| gpt-4.1-mini | https://api.openai.com/v1/chat/completions | 直接调用 Chat Completions |
| gpt-5.4、gpt-5.4-mini | http://127.0.0.1:18374/v1/chat/completions | Chat Completions，转换旧参数 |
| gpt-6.2-sol、gpt-6.3-astra | http://127.0.0.1:18374/v1/chat/completions | https://api.openai.com/v1/responses |

在测试账户中，两个 GPT-6 模型普通对话可用，但 Chat Completions 的函数工具与推理参数组合被拒绝。服务将工具、调用结果与流式输出转换为兼容格式。GPT-6 使用 low 推理强度。部分采样参数会被忽略，服务输出限制为 32000 tokens。

四个本地条目的密钥栏是各自随机生成的本地令牌。请勿替换为官方密钥。服务运行时从同机 gpt-4.1-mini 配置读取 OpenAI 密钥，所以请保留此配置。只有协议转换在本地进行，提示词、附件内容和工具结果可能发往 OpenAI，按 API 用量计费。请勿分享 models.json、私人配置、日志或含密钥的截图。

## 排查和验证

- [健康检查](http://127.0.0.1:18374/health) 的 ready 仅表示本地服务已启动。端口冲突时先核对进程。
- 便携版状态日志位于 `%LOCALAPPDATA%\WorkBuddyGPT-Portable\status.log`。使用 returned 字段核对上游模型。401 检查凭据，403/404 检查模型名称及权限，429 检查限额。
- 源码运行需 Python 3.11 和 requests。自检使用临时模拟配置，不访问你的真实密钥。打包环境为 Python 3.11.9 x64。

```powershell
python -m pip install -r requirements.txt
python WorkBuddyGPT.py --self-test
python -m PyInstaller --onefile --console WorkBuddyGPT.py
```

## v1.0.0 校验

`WorkBuddy-GPT-Portable-1.0-Windows-x64.zip`

SHA-256 `96035d1d1cf3a485bcd6025fe8390dd28215ba9422129005f218170ff9ffa4b4`

只下载 Releases 下的便携包。GitHub 自动生成的 Source code 压缩包不含 EXE。
