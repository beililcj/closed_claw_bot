# Telegram <-> AI Coding CLI 中转器

目标：手机 Telegram 发一条文本，PC 端自动转发给 AI Coding CLI (如 OpenCode) 执行，并将回复回传。

## 架构

`Phone (Telegram)` -> `Telegram Server` -> `bridge.py` -> `AI Coding CLI (opencode/claude-code/etc.)`

## 当前功能

- 直接转发文本到 CLI (`--format json`)
- 解析 JSON 事件并提取文本回复
- 按 chat 维持 session（连续对话上下文）
- 同一 chat 串行处理，避免并发冲突
- 长回复自动分段发送
- 自动/手动代理探测，兼容代理环境

## 命令

- `/start`：显示中转器说明
- `/status`：查看 chat_id、session、workdir、cli 路径
- `/reset`：重置当前 chat 的会话
- 其他任意文本：直接转发给 CLI

## 快速开始

1. 安装依赖

```bash
python3 -m pip install -U "python-telegram-bot[socks]"
```

2. 启动方式

**推荐：直接通过参数启动**
```bash
# -to: token, -wd: workdir, -ci: chatid
python3 bridge.py -to "<your-token>" -wd "/path/to/project" -ci "123456"
```

**或者：通过环境变量启动**
```bash
export TELEGRAM_BOT_TOKEN="<your-token>"
python3 bridge.py
```

3. 手机测试

在 Telegram 搜索并进入你的 Bot，发送：
```text
/start
/status (获取你的 chat_id)
帮我写一个 python 的 hello world
```

## 命令行参数

使用 `python3 bridge.py --help` 查看详细说明：

- `-to`, `--token`: Telegram Bot Token
- `-cc`, `--codingcli`: AI CLI 命令 (默认: `opencode`)
- `-wd`, `--workdir`: 项目工作目录 (默认: 当前目录)
- `-ci`, `--chatid`: 允许访问的 Chat ID (建议设置)
- `-pr`, `--proxy`: 强制指定代理 (如 `socks5://127.0.0.1:7897`)

## 网络排查

如果连接超时，请检查代理：
```bash
# 强制指定代理启动
python3 bridge.py -pr "socks5://127.0.0.1:7897"
```
