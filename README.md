# Telegram <-> OpenCode 最简中转器

目标：手机 Telegram 发一条文本，PC 端自动转发给 OpenCode 执行，并把 OpenCode 回复原样回传到手机。

## 架构

`Phone (Telegram)` -> `Telegram Server` -> `test.py` -> `opencode run`

这不是一个新 Agent 系统，只是消息桥接器。

## 当前功能

- 直接转发手机文本到 `opencode run --format json`
- 解析 OpenCode JSON 事件并提取文本回复
- 按 chat 维持 session（连续对话上下文）
- 同一 chat 串行处理，避免并发冲突
- 长回复自动分段发送
- 可选白名单（`ALLOWED_CHAT_ID` / `ALLOWED_CHAT_IDS`）
- 兼容代理环境（自动选代理，禁用环境变量污染）

## 命令

- `/start`：显示中转器说明
- `/status`：查看 chat_id、session、workdir、opencode 路径
- `/reset`：重置当前 chat 的 OpenCode 会话
- 其他任意文本：直接转发给 OpenCode

## 环境变量

- `TELEGRAM_BOT_TOKEN`：必填，BotFather token
- `OPENCODE_BIN`：可选，默认 `opencode`
- `OPENCODE_WORKDIR`：可选，默认当前目录
- `OPENCODE_TIMEOUT_SEC`：可选，默认 `900`
- `TG_PROXY`：可选，手工指定代理地址
- `ALLOWED_CHAT_ID`：可选，单个允许的 chat_id
- `ALLOWED_CHAT_IDS`：可选，逗号分隔多个 chat_id

## 快速开始

1. 安装依赖

```bash
python3 -m pip install -U "python-telegram-bot[socks]"
```

2. 设置必要变量

```bash
export TELEGRAM_BOT_TOKEN="<your-bot-token>"
export OPENCODE_WORKDIR="/home/lcj/closed_claw_bot"
```

3. 可选：限制只有你能用

```bash
export ALLOWED_CHAT_ID="<your_chat_id>"
```

4. 启动

```bash
python3 test.py
```

5. 手机测试

```text
/start
帮我检查这个目录下的 python 文件
```

## 网络排查（超时时）

如果出现 `telegram.error.TimedOut`，通常是当前代理协议/节点不可用。

建议按顺序执行：

```bash
# 1) 看当前代理变量
env | grep -i proxy

# 2) 强制指定 SOCKS5 跑一次（优先）
TG_PROXY="socks5://127.0.0.1:7897" python3 test.py

# 3) 如果 SOCKS5 不行，再试 HTTP
TG_PROXY="http://127.0.0.1:7897" python3 test.py
```

脚本会自动探测代理并打印来源，例如：

- `env:ALL_PROXY`
- `env:HTTPS_PROXY`
- `auto:socks5:127.0.0.1:7897`

如果两种协议都超时，通常是代理节点本身不可达或 VM 网络问题，不是脚本逻辑问题。

## 说明

- 如果你配置了 `ALL_PROXY=socks://...`，脚本会自动兼容成 `socks5://...`
- 若 OpenCode 命令失败，会返回退出码和关键错误尾部信息
